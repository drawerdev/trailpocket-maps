#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Turns land polygons (GeoJSONSeq) into the OSM XML that mapsforge-map-writer reads.

The box of the map becomes natural=sea and every outer ring of land becomes natural=nosea,
both at layer=-5 so that the other features are drawn above them.
"""

import json
import os
import shutil
import sys

# Well above any real OSM id (node ids are already past 2^33).
FIRST_ID = 10 ** 12

_TIMESTAMP = 'version="1" timestamp="2000-01-01T00:00:00Z"'


def _polygons(geometry):
    """Yields the rings of every polygon; lines and points left by clipping are ignored."""
    if not geometry:
        return
    kind = geometry.get("type")
    if kind == "Polygon":
        yield geometry["coordinates"]
    elif kind == "MultiPolygon":
        yield from geometry["coordinates"]
    elif kind == "GeometryCollection":
        for part in geometry["geometries"]:
            yield from _polygons(part)


class _Writer:
    def __init__(self, nodes, ways):
        self.nodes = nodes
        self.ways = ways
        self.next_node = FIRST_ID
        self.next_way = FIRST_ID

    def closed_way(self, ring, natural):
        """Writes one ring; returns False for a ring that encloses nothing."""
        points = [(p[0], p[1]) for p in ring]
        if len(points) > 1 and points[0] == points[-1]:
            points.pop()
        if len(points) < 3:
            return False
        first = self.next_node
        for lon, lat in points:
            self.nodes.write('  <node id="%d" lat="%.7f" lon="%.7f" %s/>\n'
                             % (self.next_node, lat, lon, _TIMESTAMP))
            self.next_node += 1
        self.ways.write('  <way id="%d" %s>\n' % (self.next_way, _TIMESTAMP))
        for ref in range(first, self.next_node):
            self.ways.write('    <nd ref="%d"/>\n' % ref)
        self.ways.write('    <nd ref="%d"/>\n' % first)
        self.ways.write('    <tag k="natural" v="%s"/>\n    <tag k="layer" v="-5"/>\n  </way>\n' % natural)
        self.next_way += 1
        return True


def convert(geojsonseq_path, bbox, out_path):
    """bbox is [min_lon, min_lat, max_lon, max_lat]. Returns (land rings, holes)."""
    min_lon, min_lat, max_lon, max_lat = bbox
    ways_path = out_path + ".ways"
    land = 0
    holes = 0
    try:
        with open(out_path, "w", encoding="utf-8", newline="\n") as nodes, \
                open(ways_path, "w+", encoding="utf-8", newline="\n") as ways:
            nodes.write('<?xml version="1.0" encoding="UTF-8"?>\n<osm version="0.6">\n')
            writer = _Writer(nodes, ways)
            writer.closed_way([(min_lon, min_lat), (max_lon, min_lat),
                               (max_lon, max_lat), (min_lon, max_lat)], "sea")
            with open(geojsonseq_path, "r", encoding="utf-8") as source:
                for line in source:
                    # RFC 8142 sequences start each record with RS.
                    line = line.strip("\x1e \r\n\t")
                    if not line:
                        continue
                    for rings in _polygons(json.loads(line).get("geometry")):
                        if rings and writer.closed_way(rings[0], "nosea"):
                            land += 1
                            holes += len(rings) - 1
            ways.seek(0)
            shutil.copyfileobj(ways, nodes)
            nodes.write("</osm>\n")
    finally:
        if os.path.exists(ways_path):
            os.remove(ways_path)
    if land == 0:
        os.remove(out_path)
        raise ValueError("No land polygon inside %s" % (bbox,))
    if holes:
        print("[warning] %d hole(s) in the land polygons were ignored" % holes, file=sys.stderr)
    return land, holes
