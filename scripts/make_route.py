#!/usr/bin/env python3
"""
Place a shape on the map near the user and turn it into a GPX route.

  python make_route.py shape.json --address "Dolores Park, San Francisco" --size-km 2 --activity run
  python make_route.py shape.json --center 37.7596,-122.4269 --size-km 3 --rotate 15 --snap osrm
  python make_route.py shape.json --center 37.7596,-122.4269 --size-km 2 --search   # try sizes/angles

--snap none   straight lines between points (works offline; the person follows it by eye)
--snap osrm   follow real streets/paths with the free OSM routing servers (foot or bike)
--snap ors    follow streets with OpenRouteService (needs ORS_API_KEY env var, free key)

Writes <out>.gpx, <out>_preview.html (map with the ideal shape vs the route),
and prints a JSON summary: distance, how closely the route matches the shape.
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from xml.sax.saxutils import escape

UA = "strava-gps-art-skill/1.0 (personal route planner)"
R_EARTH = 6371000.0


# ---------------------------------------------------------------- geo helpers
def haversine(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(h))


def route_length_m(pts):
    return sum(haversine(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def http_json(url, data=None, headers=None):
    h = {"User-Agent": UA, **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def geocode(address):
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
        {"q": address, "format": "json", "limit": 1})
    res = http_json(url)
    if not res:
        sys.exit(f"could not find address: {address}")
    return float(res[0]["lat"]), float(res[0]["lon"]), res[0].get("display_name", address)


# ---------------------------------------------------------------- placement
def place(points, center, size_m, rotate_deg):
    """Shape points (0..1, y down) -> lat/lon. size_m = width of the longest side."""
    lat0, lon0 = center
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points)
    th = math.radians(rotate_deg)
    m_per_deg_lat = 111320.0
    m_per_deg_lon = 111320.0 * math.cos(math.radians(lat0))
    out = []
    for x, y in points:
        dx, dy = (x - cx) * size_m, -(y - cy) * size_m        # y up = north
        ex = dx * math.cos(th) - dy * math.sin(th)
        ny = dx * math.sin(th) + dy * math.cos(th)
        out.append((lat0 + ny / m_per_deg_lat, lon0 + ex / m_per_deg_lon))
    return out


def densify(pts, step_m):
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        n = max(1, int(haversine(a, b) // step_m))
        for k in range(1, n + 1):
            out.append((a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n))
    return out


def waypoints_for_routing(pts, max_n, min_gap_m):
    """Keep corners, drop points closer than min_gap_m, cap the count."""
    keep = [pts[0]]
    for p in pts[1:]:
        if haversine(keep[-1], p) >= min_gap_m:
            keep.append(p)
    if keep[-1] != pts[-1]:
        keep.append(pts[-1])
    if len(keep) > max_n:
        step = (len(keep) - 1) / (max_n - 1)
        keep = [keep[round(i * step)] for i in range(max_n)]
    return keep


# ---------------------------------------------------------------- routing
def snap_osrm(wps, activity):
    host = {"run": "routed-foot", "walk": "routed-foot", "ride": "routed-bike"}[activity]
    prof = "foot" if host == "routed-foot" else "bike"
    coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in wps)
    url = (f"https://routing.openstreetmap.de/{host}/route/v1/{prof}/{coords}"
           "?overview=full&geometries=geojson&continue_straight=true")
    res = http_json(url)
    if res.get("code") != "Ok":
        raise RuntimeError(f"OSRM: {res.get('code')} {res.get('message', '')}")
    return [(lat, lon) for lon, lat in res["routes"][0]["geometry"]["coordinates"]]


def snap_ors(wps, activity):
    key = os.environ.get("ORS_API_KEY")
    if not key:
        sys.exit("set ORS_API_KEY (free key from openrouteservice.org) or use --snap osrm")
    prof = {"run": "foot-walking", "walk": "foot-walking", "ride": "cycling-regular"}[activity]
    out = []
    for i in range(0, len(wps) - 1, 49):           # ORS allows 50 waypoints per call
        chunk = wps[i:i + 50]
        body = json.dumps({"coordinates": [[lon, lat] for lat, lon in chunk]}).encode()
        res = http_json(f"https://api.openrouteservice.org/v2/directions/{prof}/geojson", data=body,
                        headers={"Authorization": key, "Content-Type": "application/json"})
        seg = [(lat, lon) for lon, lat in res["features"][0]["geometry"]["coordinates"]]
        out += seg if not out else seg[1:]
    return out


def fidelity(ideal, route):
    """Average gap (m) between the ideal shape and the route, both directions."""
    a = densify(ideal, 15)
    b = densify(route, 15)
    # sub-sample for speed
    a = a[::max(1, len(a) // 300)]
    b = b[::max(1, len(b) // 300)]

    def mean_min(p, q):
        return sum(min(haversine(x, y) for y in q) for x in p) / len(p)
    return (mean_min(a, b) + mean_min(b, a)) / 2


# ---------------------------------------------------------------- outputs
def write_gpx(path, name, pts):
    seg = "\n".join(f'      <trkpt lat="{la:.6f}" lon="{lo:.6f}"/>' for la, lo in pts)
    with open(path, "w") as f:
        f.write(f"""<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="strava-gps-art-skill" xmlns="http://www.topografix.com/GPX/1/1">
  <metadata><name>{escape(name)}</name></metadata>
  <trk>
    <name>{escape(name)}</name>
    <trkseg>
{seg}
    </trkseg>
  </trk>
</gpx>
""")


def write_html(path, name, ideal, route, summary):
    s = json.dumps
    with open(path, "w") as f:
        f.write(f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(name)} - GPS art route</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css">
<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#m{{height:100%;margin:0;font-family:system-ui}}
#info{{position:absolute;z-index:999;top:10px;left:50px;background:#fff;padding:8px 12px;
border-radius:8px;box-shadow:0 1px 4px #0004;font-size:14px}}</style></head><body>
<div id="info"><b>{escape(name)}</b><br>{summary["distance_km"]} km &middot; {summary["activity"]}
<br><span style="color:#999">- - ideal shape</span> &nbsp; <span style="color:#fc4c02">&#9473; route</span></div>
<div id="m"></div><script>
const m=L.map('m');L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',
{{maxZoom:19,attribution:'&copy; OpenStreetMap'}}).addTo(m);
const ideal=L.polyline({s(ideal)},{{color:'#777',dashArray:'6 6',weight:3}}).addTo(m);
const r=L.polyline({s(route)},{{color:'#fc4c02',weight:5}}).addTo(m);
L.circleMarker({s(route[0])},{{radius:8,color:'green',fillOpacity:1}}).addTo(m).bindTooltip('Start');
m.fitBounds(r.getBounds().pad(0.15));
</script></body></html>""")


# ---------------------------------------------------------------- main
def build(points, center, size_m, rot, args):
    ideal = place(points, center, size_m, rot)
    if args.snap == "none":
        return ideal, ideal
    gap = max(40.0, size_m / 40)
    wps = waypoints_for_routing(densify(ideal, gap), args.max_waypoints, gap)
    route = snap_osrm(wps, args.activity) if args.snap == "osrm" else snap_ors(wps, args.activity)
    return ideal, route


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shape")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--center", help="lat,lon of the middle of the drawing")
    g.add_argument("--address", help="place name or address to centre on (geocoded via OpenStreetMap)")
    ap.add_argument("--size-km", type=float, default=2.0, help="width of the drawing's longest side")
    ap.add_argument("--rotate", type=float, default=0.0, help="degrees, counter-clockwise")
    ap.add_argument("--activity", choices=["run", "walk", "ride"], default="run")
    ap.add_argument("--snap", choices=["none", "osrm", "ors"], default="osrm")
    ap.add_argument("--max-waypoints", type=int, default=60)
    ap.add_argument("--search", action="store_true",
                    help="try a few sizes and angles, keep the one that matches the shape best")
    ap.add_argument("--out", default="gps_art")
    a = ap.parse_args()

    with open(a.shape) as f:
        shape = json.load(f)
    points = shape["points"]
    name = shape.get("name", "GPS art")

    if a.address:
        lat, lon, label = geocode(a.address)
    else:
        lat, lon = map(float, a.center.split(","))
        label = a.center
    center = (lat, lon)

    size_m = a.size_km * 1000
    candidates = [(size_m, a.rotate)]
    if a.search and a.snap != "none":
        candidates = [(size_m * s, a.rotate + r) for s in (0.8, 1.0, 1.25) for r in (-15, 0, 15)]

    best = None
    for sz, rot in candidates:
        try:
            ideal, route = build(points, center, sz, rot, a)
        except Exception as e:                     # keep going on a failed attempt
            print(f"attempt size={sz:.0f}m rot={rot} failed: {e}", file=sys.stderr)
            continue
        gap = fidelity(ideal, route) if a.snap != "none" else 0.0
        score = gap / sz                           # relative error, so sizes compare fairly
        if best is None or score < best[0]:
            best = (score, gap, sz, rot, ideal, route)
        if len(candidates) > 1:
            time.sleep(1)                          # be polite to the free servers
    if best is None:
        sys.exit("routing failed every time. Try --snap none, a different centre, or a bigger size.")

    score, gap, sz, rot, ideal, route = best
    dist = route_length_m(route)
    summary = {
        "name": name, "center": label, "activity": a.activity, "snap": a.snap,
        "size_km": round(sz / 1000, 2), "rotate_deg": rot,
        "distance_km": round(dist / 1000, 2), "distance_mi": round(dist / 1609.34, 2),
        "ideal_shape_km": round(route_length_m(ideal) / 1000, 2),
        "avg_gap_from_shape_m": round(gap, 1),
        "match": ("n/a (straight lines)" if a.snap == "none" else
                  "great" if score < 0.02 else "good" if score < 0.04 else
                  "rough" if score < 0.07 else "poor"),
        "gpx": a.out + ".gpx", "preview_html": a.out + "_preview.html",
    }
    write_gpx(a.out + ".gpx", name, route)
    write_html(a.out + "_preview.html", name, ideal, route, summary)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
