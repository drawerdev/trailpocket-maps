#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""
TrailPocket Prefecture-Split Offline Map Builder
-----------------------------------------------
Builds buffered prefecture-level Mapsforge (.map) files from one Geofabrik extract of Japan
and the OSM land polygons. Sub-commands:

  prepare   download the sources once and cut the land polygons to Japan
  build     build one prefecture, check it and write <slug>.map and <slug>.json
  verify    check the header of a .map file
  collect   check that all maps are there and write manifest.json and SHA256SUMS.txt
  app-list  write the list of maps the app shows

The maps carry a boundary overlap buffer (default 4 km) with complete ways, so that routes work
across borders when neighboring maps are installed, and the data date and the
OpenStreetMap attribution in their headers. Standard library only.
"""

import argparse
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

import land_osm

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(SCRIPT_DIR, "prefectures.json")
APP_LIST_PATH = os.path.join(SCRIPT_DIR, "..", "..", "app", "src", "main", "assets", "maps",
                             "prefectures.tsv")
DEFAULT_SOURCE_URL = "https://download.geofabrik.de/asia/japan-latest.osm.pbf"
DEFAULT_LAND_URL = "https://osmdata.openstreetmap.de/download/land-polygons-split-4326.zip"
DEFAULT_USER_AGENT = "TrailPocket-PrefectureBuilder/1.0 (+https://github.com/drawerdev/trailpocket; offline-map-builder)"
KM_PER_DEGREE_LAT = 111.32
PBF_NAME = "japan-latest.osm.pbf"
LAND_ZIP_NAME = "land-polygons-split-4326.zip"
LAND_GPKG_NAME = "land-japan.gpkg"
SOURCE_JSON_NAME = "source.json"
ATTRIBUTION = "\u00a9 OpenStreetMap contributors (ODbL 1.0)"
MAP_MAGIC = b"mapsforge binary OSM"
MIN_MAP_BYTES = 3_000_000
BBOX_TOLERANCE = 0.001
REGIONS = ("hokkaido", "tohoku", "kanto", "chubu", "kansai", "chugoku", "shikoku", "kyushu")


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def select_prefectures(config, codes):
    """All prefectures, or those named by code or slug; an unknown name is an error."""
    all_prefs = config["prefectures"]
    wanted = [c.strip() for c in codes.split(",") if c.strip()] if codes else []
    if not wanted:
        return list(all_prefs)
    known = {p["code"] for p in all_prefs} | {p["slug"] for p in all_prefs}
    unknown = [c for c in wanted if c not in known]
    if unknown:
        raise ValueError("Unknown prefecture: " + ", ".join(unknown))
    return [p for p in all_prefs if p["code"] in wanted or p["slug"] in wanted]


def buffer_km_of(args, config):
    if args.buffer_km is not None:
        return args.buffer_km
    return float(config.get("buffer_km_default", 4.0))


def expand_bbox_with_buffer(bbox, buffer_km):
    """Expand [min_lon, min_lat, max_lon, max_lat] outward by buffer_km."""
    min_lon, min_lat, max_lon, max_lat = bbox
    mid_lat = 0.5 * (min_lat + max_lat)
    cos_lat = max(0.2, math.cos(math.radians(mid_lat)))
    d_lat = buffer_km / KM_PER_DEGREE_LAT
    d_lon = buffer_km / (KM_PER_DEGREE_LAT * cos_lat)
    return [
        round(max(-180.0, min_lon - d_lon), 6),
        round(max(-85.0, min_lat - d_lat), 6),
        round(min(180.0, max_lon + d_lon), 6),
        round(min(85.0, max_lat + d_lat), 6),
    ]


def write_poly_file(slug, buffered_bbox, poly_path):
    """Write an Osmosis/Osmium .poly polygon covering the buffered bounding box."""
    min_lon, min_lat, max_lon, max_lat = buffered_bbox
    lines = [
        slug,
        "1",
        f"   {min_lon:.6f}   {min_lat:.6f}",
        f"   {max_lon:.6f}   {min_lat:.6f}",
        f"   {max_lon:.6f}   {max_lat:.6f}",
        f"   {min_lon:.6f}   {max_lat:.6f}",
        f"   {min_lon:.6f}   {min_lat:.6f}",
        "END",
        "END",
        "",
    ]
    with open(poly_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def write_json(path, value):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(value, fh, ensure_ascii=False, indent=2)


def read_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def humble_fetch(url, cache_dir, filename, min_cache_hours=24, offline=False):
    """
    Download humbly using conditional HTTP headers (ETag / If-Modified-Since), an explicit
    User-Agent, redirect following and a local cache TTL. Never downloads in parallel.
    """
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, filename)
    meta_path = path + ".meta.json"

    meta = {}
    if os.path.exists(meta_path):
        try:
            meta = read_json(meta_path)
        except Exception:
            meta = {}

    if os.path.exists(path) and os.path.getsize(path) > 0:
        if offline:
            print(f"[cache] --offline enabled; using cached {path}")
            return path, meta
        age_hours = (time.time() - meta.get("fetched_epoch", 0)) / 3600.0
        if age_hours < min_cache_hours:
            print(f"[cache] {filename} is {age_hours:.1f}h old (< {min_cache_hours}h); skipping network fetch")
            return path, meta

    if offline:
        raise RuntimeError(f"--offline specified but cached file not found at {path}")

    headers = {"User-Agent": DEFAULT_USER_AGENT}
    if os.path.exists(path):
        if meta.get("etag"):
            headers["If-None-Match"] = meta["etag"]
        if meta.get("last_modified"):
            headers["If-Modified-Since"] = meta["last_modified"]

    print(f"[fetch] Conditional GET {url}")
    req = urllib.request.Request(url, headers=headers)
    tmp_path = path + ".part"
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            with open(tmp_path, "wb") as out:
                shutil.copyfileobj(resp, out, length=1024 * 1024)
            os.replace(tmp_path, path)
            meta = {
                "source_url": resp.geturl(),
                "etag": resp.headers.get("ETag", ""),
                "last_modified": resp.headers.get("Last-Modified", ""),
                "fetched_epoch": time.time(),
                "fetched_utc": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            write_json(meta_path, meta)
    except urllib.error.HTTPError as err:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        if err.code == 304 and os.path.exists(path):
            print("[fetch] 304 Not Modified; reusing the cached file")
            meta["fetched_epoch"] = time.time()
            write_json(meta_path, meta)
        else:
            raise
    return path, meta


def read_snapshot_date(pbf_path, meta):
    """Determine data snapshot date (YYYY-MM-DD) from osmium fileinfo, HTTP Last-Modified, or UTC today."""
    osmium_bin = shutil.which("osmium")
    if osmium_bin and os.path.exists(pbf_path):
        try:
            out = subprocess.check_output(
                [osmium_bin, "fileinfo", "-g", "header.option.osmosis_replication_timestamp", pbf_path],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
            if len(out) >= 10 and out[4] == "-":
                return out[:10]
        except Exception:
            pass
    last_mod = meta.get("last_modified", "")
    if last_mod:
        try:
            dt = datetime.datetime.strptime(last_mod, "%a, %d %b %Y %H:%M:%S %Z")
            return dt.strftime("%Y-%m-%d")
        except Exception:
            pass
    return utc_now().strftime("%Y-%m-%d")


def require_tools(*tools):
    for tool in tools:
        if not shutil.which(tool):
            raise RuntimeError(f"Required CLI tool '{tool}' not found in PATH.")


def union_bbox(prefectures, buffer_km):
    boxes = [expand_bbox_with_buffer(p["bbox"], buffer_km) for p in prefectures]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def run_prepare(args):
    config = load_config()
    require_tools("osmium", "ogr2ogr")
    os.makedirs(args.source_dir, exist_ok=True)
    pbf, pbf_meta = humble_fetch(args.source_url, args.cache_dir, PBF_NAME,
                                 args.cache_hours, args.offline)
    land_zip, land_meta = humble_fetch(args.land_url, args.cache_dir, LAND_ZIP_NAME,
                                       args.cache_hours, args.offline)

    target = os.path.join(args.source_dir, PBF_NAME)
    if os.path.abspath(target) != os.path.abspath(pbf):
        if os.path.exists(target):
            os.remove(target)
        try:
            os.link(pbf, target)
        except OSError:
            shutil.copyfile(pbf, target)

    with zipfile.ZipFile(land_zip) as archive:
        shapefiles = [n for n in archive.namelist() if n.endswith(".shp")]
    if len(shapefiles) != 1:
        raise RuntimeError(f"Expected one shapefile in {land_zip}, found {shapefiles}")
    bbox = union_bbox(config["prefectures"], buffer_km_of(args, config))
    gpkg = os.path.join(args.source_dir, LAND_GPKG_NAME)
    if os.path.exists(gpkg):
        os.remove(gpkg)
    subprocess.check_call([
        "ogr2ogr", "-f", "GPKG", gpkg,
        "/vsizip/" + os.path.abspath(land_zip).replace(os.sep, "/") + "/" + shapefiles[0],
        "-nln", "land", "-nlt", "PROMOTE_TO_MULTI",
        "-clipsrc", *[f"{v:.6f}" for v in bbox],
    ])
    write_json(os.path.join(args.source_dir, SOURCE_JSON_NAME), {
        "data_date": args.date or read_snapshot_date(pbf, pbf_meta),
        "land_date": read_snapshot_date(land_zip, land_meta),
        "land_bbox": bbox,
        "source_url": args.source_url,
        "land_url": args.land_url,
    })
    print(f"[done] Sources are in {args.source_dir}")


def build_commands(pref, buffered_bbox, snapshot_date, buffer_km, source_dir, work_dir):
    slug = pref["slug"]
    pbf = os.path.join(source_dir, PBF_NAME)
    gpkg = os.path.join(source_dir, LAND_GPKG_NAME)
    paths = {
        "poly": os.path.join(work_dir, f"{slug}.poly"),
        "extract": os.path.join(work_dir, f"{slug}.osm.pbf"),
        "geojson": os.path.join(work_dir, f"{slug}-land.geojsonl"),
        "land": os.path.join(work_dir, f"{slug}-land.osm"),
        "merged": os.path.join(work_dir, f"{slug}-merged.osm.pbf"),
        "map": os.path.join(work_dir, f"{slug}.map"),
    }
    comment = f"Data date: {snapshot_date} | {ATTRIBUTION} | Buffer: {buffer_km:.1f}km"
    # mapfile-writer expects minLat,minLon,maxLat,maxLon.
    writer_bbox = (f"{buffered_bbox[1]:.6f},{buffered_bbox[0]:.6f},"
                   f"{buffered_bbox[3]:.6f},{buffered_bbox[2]:.6f}")
    commands = {
        "extract": ["osmium", "extract", "--strategy=complete_ways", "-p", paths["poly"],
                    pbf, "-o", paths["extract"], "--overwrite"],
        "clip": ["ogr2ogr", "-f", "GeoJSONSeq", paths["geojson"], gpkg,
                 "-clipsrc", *[f"{v:.6f}" for v in buffered_bbox]],
        "merge": ["osmium", "merge", paths["extract"], paths["land"],
                  "-o", paths["merged"], "--overwrite"],
        "writer": ["osmosis",
                   "--read-pbf", f"file={paths['merged']}",
                   "--mapfile-writer",
                   f"file={paths['map']}",
                   f"bbox={writer_bbox}",
                   "type=hd",
                   f"comment={comment}",
                   "preferred-languages=ja,en",
                   f"map-start-position={pref['start'][0]:.6f},{pref['start'][1]:.6f}",
                   "map-start-zoom=12",
                   f"tag-conf-file={os.path.join(SCRIPT_DIR, 'tag-mapping.xml')}"],
    }
    return paths, commands


def run_build(args):
    config = load_config()
    prefs = select_prefectures(config, args.code)
    if len(prefs) != 1:
        raise ValueError("build makes exactly one prefecture")
    pref = prefs[0]
    slug = pref["slug"]
    buffer_km = buffer_km_of(args, config)
    buffered_bbox = expand_bbox_with_buffer(pref["bbox"], buffer_km)

    source_json = os.path.join(args.source_dir, SOURCE_JSON_NAME)
    if args.date:
        snapshot_date = args.date
    elif os.path.exists(source_json):
        snapshot_date = read_json(source_json)["data_date"]
    elif args.dry_run:
        snapshot_date = utc_now().strftime("%Y-%m-%d")
    else:
        raise RuntimeError(f"{source_json} not found; run prepare first")

    paths, commands = build_commands(pref, buffered_bbox, snapshot_date, buffer_km,
                                     args.source_dir, args.work_dir)
    if args.dry_run:
        print(f"[dry-run] {slug}: bbox={buffered_bbox}")
        for command in commands.values():
            print("  " + " ".join(command))
        return

    require_tools("osmium", "ogr2ogr", "osmosis")
    os.makedirs(args.work_dir, exist_ok=True)
    os.makedirs(args.out_dir, exist_ok=True)
    for name in ("geojson", "map"):
        if os.path.exists(paths[name]):
            os.remove(paths[name])
    write_poly_file(slug, buffered_bbox, paths["poly"])
    print(f"[extract] {slug} (buffer {buffer_km:.1f} km)...")
    subprocess.check_call(commands["extract"])
    print(f"[land] {slug}...")
    subprocess.check_call(commands["clip"])
    land_osm.convert(paths["geojson"], buffered_bbox, paths["land"])
    subprocess.check_call(commands["merge"])
    print(f"[mapfile-writer] {slug}")
    subprocess.check_call(commands["writer"])

    problems = verify_map(paths["map"], buffered_bbox)
    if problems:
        raise RuntimeError(f"{slug}.map failed the check: " + "; ".join(problems))
    out_map = os.path.join(args.out_dir, f"{slug}.map")
    shutil.move(paths["map"], out_map)
    write_json(os.path.join(args.out_dir, f"{slug}.json"), {
        "code": pref["code"],
        "slug": slug,
        "name_ja": pref["name_ja"],
        "name_en": pref["name_en"],
        "filename": f"{slug}.map",
        "buffered_bbox": buffered_bbox,
        "buffer_km": buffer_km,
        "data_date": snapshot_date,
        "license": "ODbL 1.0 (\u00a9 OpenStreetMap contributors)",
        "sha256": sha256_file(out_map),
        "size_bytes": os.path.getsize(out_map),
    })
    print(f"[done] {out_map}")


class _Header:
    """Cursor over the header of a mapsforge file."""

    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, count):
        if count < 0 or self.pos + count > len(self.data):
            raise ValueError("the header is cut short")
        chunk = self.data[self.pos:self.pos + count]
        self.pos += count
        return chunk

    def unpack(self, fmt):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def string(self):
        # Length as a variable byte encoded unsigned integer, then UTF-8.
        length = 0
        shift = 0
        while True:
            byte = self.unpack(">B")
            length |= (byte & 0x7F) << shift
            if not byte & 0x80:
                break
            shift += 7
        return self.take(length).decode("utf-8")


def read_map_header(path):
    """Returns the fields of a .map header; raises ValueError if it is not one."""
    with open(path, "rb") as fh:
        if fh.read(len(MAP_MAGIC)) != MAP_MAGIC:
            raise ValueError("not a mapsforge map (magic bytes)")
        size = fh.read(4)
        if len(size) != 4:
            raise ValueError("the header is cut short")
        length = struct.unpack(">i", size)[0]
        if not 0 < length <= 1_000_000:
            raise ValueError(f"impossible header size {length}")
        header = _Header(fh.read(length))
    version = header.unpack(">i")
    file_size = header.unpack(">q")
    header.unpack(">q")  # creation time
    min_lat, min_lon, max_lat, max_lon = (header.unpack(">i") / 1e6 for _ in range(4))
    header.unpack(">h")  # tile size
    header.string()  # projection
    flags = header.unpack(">B")
    start = None
    start_zoom = None
    comment = ""
    if flags & 0x40:
        start = (header.unpack(">i") / 1e6, header.unpack(">i") / 1e6)
    if flags & 0x20:
        start_zoom = header.unpack(">B")
    if flags & 0x10:
        header.string()  # languages
    if flags & 0x08:
        comment = header.string()
    if flags & 0x04:
        header.string()  # created by
    poi_tags = [header.string() for _ in range(header.unpack(">h"))]
    way_tags = [header.string() for _ in range(header.unpack(">h"))]
    return {
        "version": version,
        "file_size": file_size,
        "bbox": [min_lon, min_lat, max_lon, max_lat],
        "start": start,
        "start_zoom": start_zoom,
        "comment": comment,
        "poi_tags": poi_tags,
        "way_tags": way_tags,
    }


def verify_map(path, expected_bbox):
    """Returns what is wrong with a map; an empty list when it is fine."""
    try:
        header = read_map_header(path)
    except (OSError, ValueError, struct.error) as err:
        return [str(err)]
    problems = []
    actual_size = os.path.getsize(path)
    if header["file_size"] != actual_size:
        problems.append(f"file size in header {header['file_size']} != actual {actual_size}")
    if actual_size < MIN_MAP_BYTES:
        problems.append(f"file is only {actual_size} bytes")
    if any(abs(a - b) > BBOX_TOLERANCE for a, b in zip(header["bbox"], expected_bbox)):
        problems.append(f"bbox {header['bbox']} != expected {expected_bbox}")
    if not re.search(r"Data date: \d{4}-\d{2}-\d{2}", header["comment"]):
        problems.append("no data date in the comment")
    for tag in ("natural=sea", "natural=nosea"):
        if tag not in header["way_tags"]:
            problems.append(f"no {tag} way")
    return problems


def run_verify(args):
    if args.bbox:
        expected = [float(v) for v in args.bbox.split(",")]
        if len(expected) != 4:
            raise ValueError("--bbox takes min_lon,min_lat,max_lon,max_lat")
    else:
        config = load_config()
        code = args.code or os.path.splitext(os.path.basename(args.map))[0]
        expected = expand_bbox_with_buffer(select_prefectures(config, code)[0]["bbox"],
                                           buffer_km_of(args, config))
    problems = verify_map(args.map, expected)
    for problem in problems:
        print(f"[verify] {args.map}: {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"[verify] {args.map}: OK")
    return 0


def collect(directory, prefectures, out_dir):
    """Checks every map against its .json, then writes manifest.json and SHA256SUMS.txt."""
    entries = []
    problems = []
    for pref in prefectures:
        slug = pref["slug"]
        map_path = os.path.join(directory, f"{slug}.map")
        json_path = os.path.join(directory, f"{slug}.json")
        if not os.path.isfile(map_path) or not os.path.isfile(json_path):
            problems.append(f"{slug}: .map or .json is missing")
            continue
        entry = read_json(json_path)
        if entry.get("slug") != slug:
            problems.append(f"{slug}: the .json is of {entry.get('slug')}")
        elif entry.get("size_bytes") != os.path.getsize(map_path):
            problems.append(f"{slug}: size differs from the .json")
        elif entry.get("sha256") != sha256_file(map_path):
            problems.append(f"{slug}: SHA-256 differs from the .json")
        else:
            entries.append(entry)
    for key in ("data_date", "buffer_km"):
        if len({e[key] for e in entries}) > 1:
            problems.append(f"the maps differ in {key}")
    if problems:
        raise RuntimeError("collect failed: " + "; ".join(problems))

    os.makedirs(out_dir, exist_ok=True)
    write_json(os.path.join(out_dir, "manifest.json"), {
        "schema_version": 1,
        "generated_utc": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_date": entries[0]["data_date"],
        "update_policy": "irregular (\u4e0d\u5b9a\u671f\u66f4\u65b0)",
        "buffer_km": entries[0]["buffer_km"],
        "attribution": ATTRIBUTION,
        "prefectures": entries,
    })
    with open(os.path.join(out_dir, "SHA256SUMS.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.writelines(f"{e['sha256']}  {e['filename']}\n" for e in entries)
    return entries


def run_collect(args):
    prefs = select_prefectures(load_config(), args.codes)
    entries = collect(args.dir, prefs, args.out_dir or args.dir)
    print(f"[done] manifest of {len(entries)} maps")


def app_list_lines(prefectures, manifest):
    """slug, MB, region, Japanese name, English name; MB is 0 when unknown."""
    sizes = {e["slug"]: e.get("size_bytes") or 0 for e in (manifest or {}).get("prefectures", [])}
    # Regions north to south; within a region the order of the codes.
    ordered = sorted(prefectures, key=lambda p: REGIONS.index(p["region"]))
    return ["\t".join([p["slug"], str(round(sizes.get(p["slug"], 0) / 1e6)), p["region"],
                       p["name_ja"], p["name_en"]]) for p in ordered]


def run_app_list(args):
    manifest = None
    if args.manifest and os.path.exists(args.manifest):
        manifest = read_json(args.manifest)
    lines = app_list_lines(load_config()["prefectures"], manifest)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"[done] {len(lines)} lines in {args.out}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build TrailPocket prefecture Mapsforge .map files.")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name, handler):
        sub = commands.add_parser(name)
        sub.set_defaults(handler=handler)
        return sub

    prepare = add("prepare", run_prepare)
    prepare.add_argument("--source-url", default=DEFAULT_SOURCE_URL)
    prepare.add_argument("--land-url", default=DEFAULT_LAND_URL)
    prepare.add_argument("--cache-dir", default="./cache", help="Downloads and HTTP metadata")
    prepare.add_argument("--cache-hours", type=float, default=24.0,
                         help="Skip the network check if the cache is newer than N hours")
    prepare.add_argument("--offline", action="store_true", help="Use cached downloads only")

    build = add("build", run_build)
    build.add_argument("--code", required=True, help="Prefecture code or slug")
    build.add_argument("--work-dir", default="./work")
    build.add_argument("--out-dir", default="./dist")
    build.add_argument("--dry-run", action="store_true",
                       help="Print the range and the commands without running any tool")

    for sub in (prepare, build):
        sub.add_argument("--source-dir", default="./source", help="What prepare makes")
        sub.add_argument("--date", default=None, help="Override data date YYYY-MM-DD")

    verify = add("verify", run_verify)
    verify.add_argument("map")
    verify.add_argument("--code", default=None, help="Default: from the file name")
    verify.add_argument("--bbox", default=None, help="Expected min_lon,min_lat,max_lon,max_lat")

    for sub in (prepare, build, verify):
        sub.add_argument("--buffer-km", type=float, default=None,
                         help="Boundary overlap buffer in km (default 4.0)")

    collect_parser = add("collect", run_collect)
    collect_parser.add_argument("dir")
    collect_parser.add_argument("--codes", default=None, help="Comma-separated (default: all)")
    collect_parser.add_argument("--out-dir", default=None, help="Default: the same directory")

    app_list = add("app-list", run_app_list)
    app_list.add_argument("manifest", nargs="?", default=None)
    app_list.add_argument("--out", default=APP_LIST_PATH)

    args = parser.parse_args(argv)
    return args.handler(args) or 0


if __name__ == "__main__":
    sys.exit(main())
