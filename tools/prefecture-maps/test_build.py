#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests that need no external tool: python -X utf8 test_build.py"""

import json
import os
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import build_prefectures as build  # noqa: E402
import land_osm  # noqa: E402

BBOX = [139.0, 35.0, 140.0, 36.0]


def square(lon, lat, size=0.1):
    return [[lon, lat], [lon + size, lat], [lon + size, lat + size], [lon, lat + size], [lon, lat]]


def feature(kind, coordinates):
    return json.dumps({"type": "Feature", "geometry": {"type": kind, "coordinates": coordinates}})


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name

    def path(self, name):
        return os.path.join(self.dir, name)


class LandOsmTest(TempDirTest):
    def convert(self, *lines):
        with open(self.path("land.geojsonl"), "w", encoding="utf-8") as fh:
            fh.write("".join("\x1e" + line + "\n" for line in lines))
        counts = land_osm.convert(self.path("land.geojsonl"), BBOX, self.path("land.osm"))
        return counts, ElementTree.parse(self.path("land.osm")).getroot()

    def test_box_is_sea_and_polygons_are_land(self):
        counts, root = self.convert(feature("Polygon", [square(139.2, 35.2)]))
        self.assertEqual((1, 0), counts)
        ways = root.findall("way")
        tags = [{t.get("k"): t.get("v") for t in w.findall("tag")} for w in ways]
        self.assertEqual([{"natural": "sea", "layer": "-5"}, {"natural": "nosea", "layer": "-5"}], tags)
        nodes = {n.get("id"): (float(n.get("lon")), float(n.get("lat"))) for n in root.findall("node")}
        sea = [nodes[nd.get("ref")] for nd in ways[0].findall("nd")]
        self.assertEqual({(139.0, 35.0), (140.0, 35.0), (140.0, 36.0), (139.0, 36.0)}, set(sea))

    def test_ways_are_closed_on_the_first_node_and_ids_ascend(self):
        _, root = self.convert(feature("Polygon", [square(139.2, 35.2)]))
        for way in root.findall("way"):
            refs = [nd.get("ref") for nd in way.findall("nd")]
            self.assertEqual(refs[0], refs[-1])
            self.assertEqual(4, len(set(refs)))
            self.assertEqual(5, len(refs))
        for kind in ("node", "way"):
            ids = [int(e.get("id")) for e in root.findall(kind)]
            self.assertEqual(sorted(set(ids)), ids)
            self.assertEqual(10 ** 12, ids[0])
        self.assertEqual(8, len(root.findall("node")))
        self.assertEqual(["node"] * 8 + ["way"] * 2, [e.tag for e in root])

    def test_multipolygon_and_holes(self):
        counts, root = self.convert(feature("MultiPolygon", [
            [square(139.1, 35.1), square(139.12, 35.12, 0.02)],
            [square(139.5, 35.5)]]))
        self.assertEqual((2, 1), counts)
        self.assertEqual(3, len(root.findall("way")))

    def test_no_land_fails(self):
        with self.assertRaises(ValueError):
            self.convert(feature("LineString", [[139.1, 35.1], [139.2, 35.2]]))
        self.assertFalse(os.path.exists(self.path("land.osm")))


def vbe(text):
    data = text.encode("utf-8")
    length, out = len(data), bytearray()
    while length > 127:
        out.append((length & 0x7F) | 0x80)
        length >>= 7
    out.append(length)
    return bytes(out) + data


def fake_map(path, bbox=BBOX, way_tags=("natural=sea", "natural=nosea"), size_error=0,
             comment="Data date: 2026-01-02 | " + "x" * 200, total=3_000_100):
    min_lon, min_lat, max_lon, max_lat = bbox
    body = struct.pack(">iqq", 5, total + size_error, 0)
    body += struct.pack(">4i", *(round(v * 1e6) for v in (min_lat, min_lon, max_lat, max_lon)))
    body += struct.pack(">h", 256) + vbe("Mercator")
    body += struct.pack(">BiiB", 0x40 | 0x20 | 0x10 | 0x08 | 0x04, 35500000, 139500000, 12)
    body += vbe("ja,en") + vbe(comment) + vbe("test")
    body += struct.pack(">h", 1) + vbe("amenity=cafe")
    body += struct.pack(">h", len(way_tags)) + b"".join(vbe(t) for t in way_tags)
    data = build.MAP_MAGIC + struct.pack(">i", len(body)) + body
    with open(path, "wb") as fh:
        fh.write(data + b"\0" * (total - len(data)))


class VerifyTest(TempDirTest):
    def problems(self, **kwargs):
        fake_map(self.path("a.map"), **kwargs)
        return build.verify_map(self.path("a.map"), BBOX)

    def test_good_map(self):
        self.assertEqual([], self.problems())
        header = build.read_map_header(self.path("a.map"))
        self.assertEqual((35.5, 139.5), header["start"])
        self.assertEqual(12, header["start_zoom"])

    def test_wrong_size(self):
        self.assertIn("file size", self.problems(size_error=1)[0])

    def test_wrong_bbox(self):
        self.assertIn("bbox", self.problems(bbox=[139.0, 35.0, 140.002, 36.0])[0])
        self.assertEqual([], self.problems(bbox=[139.0, 35.0, 140.0005, 36.0]))

    def test_no_sea(self):
        self.assertEqual(["no natural=sea way"], self.problems(way_tags=("natural=nosea",)))

    def test_no_date_and_too_small(self):
        self.assertEqual(["no data date in the comment"], self.problems(comment="hello"))
        self.assertIn("only", self.problems(total=2000)[0])

    def test_not_a_map(self):
        with open(self.path("b.map"), "wb") as fh:
            fh.write(b"PK\x03\x04")
        self.assertIn("magic", build.verify_map(self.path("b.map"), BBOX)[0])

    def test_command_exit_code(self):
        fake_map(self.path("a.map"))
        self.assertEqual(0, build.main(["verify", self.path("a.map"), "--bbox", "139,35,140,36"]))
        self.assertEqual(1, build.main(["verify", self.path("a.map"), "--bbox", "138,35,140,36"]))


class CollectTest(TempDirTest):
    PREFS = [{"slug": "01_a"}, {"slug": "02_b"}]

    def make(self, slug):
        with open(self.path(slug + ".map"), "wb") as fh:
            fh.write(slug.encode())
        build.write_json(self.path(slug + ".json"), {
            "slug": slug, "filename": slug + ".map", "data_date": "2026-01-02", "buffer_km": 4.0,
            "size_bytes": len(slug), "sha256": build.sha256_file(self.path(slug + ".map"))})

    def test_complete(self):
        self.make("01_a")
        self.make("02_b")
        self.assertEqual(2, len(build.collect(self.dir, self.PREFS, self.dir)))
        self.assertEqual(2, len(build.read_json(self.path("manifest.json"))["prefectures"]))
        with open(self.path("SHA256SUMS.txt"), encoding="utf-8") as fh:
            self.assertEqual(2, len(fh.readlines()))

    def test_missing(self):
        self.make("01_a")
        with self.assertRaisesRegex(RuntimeError, "02_b"):
            build.collect(self.dir, self.PREFS, self.dir)
        self.assertFalse(os.path.exists(self.path("manifest.json")))

    def test_sha_differs(self):
        self.make("01_a")
        with open(self.path("01_a.map"), "wb") as fh:
            fh.write(b"xxxx")
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            build.collect(self.dir, self.PREFS[:1], self.dir)


class PrefecturesTest(TempDirTest):
    def test_list(self):
        prefs = build.load_config()["prefectures"]
        self.assertEqual(48, len(prefs))
        self.assertEqual(48, len({p["code"] for p in prefs}))
        self.assertEqual(48, len({p["slug"] for p in prefs}))
        self.assertEqual(set(build.REGIONS), {p["region"] for p in prefs})
        for p in prefs:
            min_lon, min_lat, max_lon, max_lat = p["bbox"]
            lat, lon = p["start"]
            self.assertTrue(min_lat <= lat <= max_lat and min_lon <= lon <= max_lon, p["slug"])

    def test_app_list(self):
        manifest = {"prefectures": [{"slug": "13_tokyo", "size_bytes": 207052030}]}
        build.write_json(self.path("manifest.json"), manifest)
        build.main(["app-list", self.path("manifest.json"), "--out", self.path("list.tsv")])
        with open(self.path("list.tsv"), encoding="utf-8") as fh:
            rows = [line.rstrip("\n").split("\t") for line in fh]
        self.assertEqual(48, len(rows))
        self.assertIn(["13_tokyo", "207", "kanto", "東京都", "Tokyo"], rows)
        self.assertEqual("0", rows[0][1])


if __name__ == "__main__":
    unittest.main()
