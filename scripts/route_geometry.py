#!/usr/bin/env python3
"""Fetch road geometry for routes via the public OSRM demo server.

For each route with both endpoints resolved in web/geo.json, request a
driving route from origin to destination and store the geometry (list of
[lon, lat] pairs) in web/geometry.json, keyed by route id.

The OSRM demo server (router.project-osrm.org) is a shared public service —
keep the default request rate low. Results are cached in geometry.json so
re-runs resume where they left off; entries for endpoints that changed are
simply overwritten.

Usage:
    uv run python scripts/route_geometry.py                 # all missing routes
    uv run python scripts/route_geometry.py --limit 50      # smoke test
    uv run python scripts/route_geometry.py --ids 1350,2025,2137  # refetch specific routes
    uv run python scripts/route_geometry.py --delay 0.5     # faster (rude) rate
    OSRM_BASE=https://router.project-osrm.org uv run python scripts/route_geometry.py
"""
import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEO = ROOT / "web" / "geo.json"
OUT = ROOT / "web" / "geometry.json"
DEFAULT_BASE = "https://router.project-osrm.org"


def load_json(path: Path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def osrm_route(base: str, o: dict, d: dict, timeout: int = 15) -> list | None:
    """Return [[lon,lat],...] driving geometry, or None on any failure."""
    coords = f"{o['lon']},{o['lat']};{d['lon']},{d['lat']}"
    url = f"{base}/route/v1/driving/{coords}?overview=full&geometries=geojson"
    req = urllib.request.Request(url, headers={"User-Agent": "ltfrb-routes-map/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    routes = data.get("routes") or []
    if not routes:
        return None
    geom = routes[0].get("geometry", {}).get("coordinates")
    return geom or None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="max new requests (0 = all)")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds between requests")
    ap.add_argument("--base", default=DEFAULT_BASE, help="OSRM base URL")
    ap.add_argument("--timeout", type=int, default=15)
    ap.add_argument("--simplify", action="store_true",
                    help="simplify existing geometries in place (no fetching)")
    ap.add_argument("--ids", default="",
                    help="comma-separated route ids to force-refetch/refresh")
    args = ap.parse_args()
    only_ids = {int(x) for x in args.ids.split(",") if x.strip()}

    if args.simplify:
        simplify_all()
        return

    geo = load_json(GEO, [])
    geom = load_json(OUT, {})

    # Both endpoints must resolve to coordinates (any status — city_estimate
    # still gives a plausible road path between the two points).
    todo = []
    for g in geo:
        rid = g["id"]
        if only_ids:
            if rid not in only_ids:
                continue
        elif rid in geom:
            continue
        o, d = g.get("origin"), g.get("destination")
        if o and d:
            todo.append((rid, o, d))
    if args.limit:
        todo = todo[: args.limit]

    print(f"{len(geom)} cached, {len(todo)} to fetch")
    ok = fail = 0
    for i, (rid, o, d) in enumerate(todo):
        coords = osrm_route(args.base, o, d, timeout=args.timeout)
        if coords:
            geom[str(rid)] = coords
            ok += 1
        else:
            # negative-cache with empty list so we don't retry forever
            geom[str(rid)] = []
            fail += 1
        if (i + 1) % 50 == 0:
            OUT.write_text(json.dumps(geom), encoding="utf-8")
            print(f"[{i+1}/{len(todo)}] ok={ok} fail={fail} — checkpoint saved")
        if args.delay:
            time.sleep(args.delay)
    OUT.write_text(json.dumps(geom), encoding="utf-8")
    print(f"done: {ok} geometries, {fail} failed → {OUT}")


def simplify(points: list, eps: float = 0.001) -> list:
    """Douglas-Peucker simplification on [lon,lat] pairs.

    eps ~0.001° (~100 m) keeps the road shape at map zoom while cutting
    vertex counts ~10x. Endpoints are always preserved.
    """
    if len(points) <= 2:
        return points

    def perp_dist(p, a, b):
        # distance from p to segment ab in degrees (equirectangular approx)
        import math
        lat = math.radians((a[1] + b[1]) / 2)
        px, py = (p[0] - a[0]) * math.cos(lat), p[1] - a[1]
        ax, ay = (b[0] - a[0]) * math.cos(lat), b[1] - a[1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        if dx == 0 and dy == 0:
            return math.hypot(px, py)
        t = max(0, min(1, (px * ax + py * ay) / (ax * ax + ay * ay)))
        return math.hypot(px - t * ax, py - t * ay)

    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        i0, i1 = stack.pop()
        if i1 <= i0 + 1:
            continue
        a, b = points[i0], points[i1]
        dmax, imax = -1.0, -1
        for i in range(i0 + 1, i1):
            d = perp_dist(points[i], a, b)
            if d > dmax:
                dmax, imax = d, i
        if dmax > eps:
            keep[imax] = True
            stack.append((i0, imax))
            stack.append((imax, i1))
    return [p for p, k in zip(points, keep) if k]


def simplify_all(eps: float = 0.001) -> None:
    """Rewrite geometry.json with simplified geometries (in place)."""
    data = load_json(OUT, {})
    total_pts = sum(len(v) for v in data.values())
    for k, v in data.items():
        if isinstance(v, list) and len(v) > 2:
            data[k] = simplify(v, eps)
    OUT.write_text(json.dumps(data), encoding="utf-8")
    new_pts = sum(len(v) for v in data.values())
    print(f"simplified: {total_pts} -> {new_pts} points ({total_pts/max(new_pts,1):.1f}x)")

if __name__ == "__main__":
    sys.exit(main())
