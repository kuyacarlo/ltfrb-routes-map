#!/usr/bin/env python3
"""Ingest unique Metro Manila LTFRB_PUB bus routes from a sakayph/gtfs checkout.

The LTFRB consolidated-entity PDFs only cover PUJ (jeepney) and UVX (UV Express).
This script appends the unique LTFRB_PUB bus routes from the official DOTC/DOTr
GTFS mirror (https://github.com/sakayph/gtfs) into web/routes.json, web/geo.json,
and web/geometry.json (using real GTFS stop sequences as geometry).

Idempotent: re-running replaces any previously ingested PUB rows from
SOURCE_LABEL without duplicating them or altering PUJ/UVX route IDs.

Usage:
    uv run python scripts/ingest_pub_gtfs.py --gtfs-dir /path/to/sakayph/gtfs
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from route_geometry import simplify  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
SOURCE_LABEL = "sakayph/gtfs routes.txt (LTFRB_PUB)"
PUB_REGION = "ncr"
PUB_REGION_LABEL = "NCR (National Capital Region)"
PUB_STATUS = "gtfs_pub_bus"
PUB_STATUS_LABEL = "DOTC/DOTr GTFS (PUB)"


def load_pub_routes(gtfs_dir: Path) -> list[dict]:
    """Return deduplicated LTFRB_PUB records with origin, destination, and stop-path geometry."""
    with (gtfs_dir / "stops.txt").open(encoding="utf-8") as f:
        stops = {
            r["stop_id"]: {
                "lat": float(r["stop_lat"]),
                "lon": float(r["stop_lon"]),
                "name": (r.get("stop_name") or "").strip(),
            }
            for r in csv.DictReader(f)
            if r.get("stop_lat") and r.get("stop_lon")
        }

    with (gtfs_dir / "routes.txt").open(encoding="utf-8") as f:
        pub_raw = [
            r for r in csv.DictReader(f)
            if r.get("agency_id") == "LTFRB" and (r.get("route_id") or "").startswith("LTFRB_PUB")
        ]
    pub_ids = {r["route_id"] for r in pub_raw}

    trips_by_route: dict[str, list[str]] = defaultdict(list)
    with (gtfs_dir / "trips.txt").open(encoding="utf-8") as f:
        for t in csv.DictReader(f):
            if t["route_id"] in pub_ids:
                trips_by_route[t["route_id"]].append(t["trip_id"])
    wanted_trips = {tid for tids in trips_by_route.values() for tid in tids}

    stop_times_by_trip: dict[str, list[tuple[int, str]]] = defaultdict(list)
    with (gtfs_dir / "stop_times.txt").open(encoding="utf-8") as f:
        for st in csv.DictReader(f):
            if st["trip_id"] in wanted_trips:
                stop_times_by_trip[st["trip_id"]].append((int(st["stop_sequence"]), st["stop_id"]))

    # Deduplicate outbound/inbound pairs by uppercased route_long_name,
    # keeping the trip with the most resolved stops.
    best_by_name: dict[str, dict] = {}
    for r in pub_raw:
        name = " ".join((r.get("route_long_name") or r.get("route_short_name") or "").split())
        if not name:
            continue
        best_stops: list[dict] = []
        for tid in trips_by_route.get(r["route_id"], []):
            seq = sorted(stop_times_by_trip.get(tid, []), key=lambda x: x[0])
            resolved = [stops[sid] for _, sid in seq if sid in stops]
            if len(resolved) > len(best_stops):
                best_stops = resolved
        if len(best_stops) < 2:
            continue
        key = name.upper()
        if key not in best_by_name or len(best_stops) > len(best_by_name[key]["stops"]):
            best_by_name[key] = {
                "route_id": r["route_id"],
                "route_name": name,
                "stops": best_stops,
            }

    out = []
    for key in sorted(best_by_name):
        rec = best_by_name[key]
        st = rec["stops"]
        raw_line = [[round(s["lon"], 6), round(s["lat"], 6)] for s in st]
        geom = simplify(raw_line, eps=0.0005)
        out.append({
            "gtfs_route_id": rec["route_id"],
            "route_name": rec["route_name"],
            "origin": st[0],
            "destination": st[-1],
            "geometry": geom,
        })
    return out


def merge_into_web(gtfs_dir: Path, web_dir: Path = WEB) -> dict:
    """Append deduplicated LTFRB_PUB routes into web/{routes,geo,geometry}.json."""
    routes_path = web_dir / "routes.json"
    geo_path = web_dir / "geo.json"
    geom_path = web_dir / "geometry.json"

    routes = json.loads(routes_path.read_text(encoding="utf-8"))
    geo = json.loads(geo_path.read_text(encoding="utf-8"))
    geom = json.loads(geom_path.read_text(encoding="utf-8"))

    # Strip any prior PUB GTFS rows so re-runs are idempotent.
    kept_ids = {r["id"] for r in routes if r.get("source_file") != SOURCE_LABEL}
    routes = [r for r in routes if r["id"] in kept_ids]
    geo = [g for g in geo if g["id"] in kept_ids]
    geom = {k: v for k, v in geom.items() if int(k) in kept_ids}

    next_id = max((r["id"] for r in routes), default=-1) + 1
    pub_records = load_pub_routes(gtfs_dir)

    for rec in pub_records:
        rid = next_id
        next_id += 1
        routes.append({
            "id": rid,
            "region": PUB_REGION,
            "region_label": PUB_REGION_LABEL,
            "transpo_type": "PUB",
            "route_name": rec["route_name"],
            "origin": rec["origin"]["name"],
            "destination": rec["destination"]["name"],
            "via": None,
            "route_status": PUB_STATUS,
            "route_status_label": PUB_STATUS_LABEL,
            "is_consolidated": False,
            "above_60pct": False,
            "source_file": SOURCE_LABEL,
        })
        geo.append({
            "id": rid,
            "origin": {
                "lat": rec["origin"]["lat"],
                "lon": rec["origin"]["lon"],
                "name": rec["origin"]["name"],
                "osm": f"gtfs/{rec['gtfs_route_id']}",
                "confidence": "high",
            },
            "origin_status": "geocoded",
            "destination": {
                "lat": rec["destination"]["lat"],
                "lon": rec["destination"]["lon"],
                "name": rec["destination"]["name"],
                "osm": f"gtfs/{rec['gtfs_route_id']}",
                "confidence": "high",
            },
            "destination_status": "geocoded",
        })
        if len(rec["geometry"]) > 1:
            geom[str(rid)] = rec["geometry"]

    routes_path.write_text(json.dumps(routes, ensure_ascii=False), encoding="utf-8")
    geo_path.write_text(json.dumps(geo, ensure_ascii=False), encoding="utf-8")
    geom_path.write_text(json.dumps(geom), encoding="utf-8")
    return {"added_pub": len(pub_records), "total_routes": len(routes), "total_geom": len(geom)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gtfs-dir", type=Path, required=True, help="path to sakayph/gtfs checkout")
    ap.add_argument("--web-dir", type=Path, default=WEB)
    args = ap.parse_args()
    stats = merge_into_web(args.gtfs_dir, args.web_dir)
    print(f"ingested {stats['added_pub']} unique LTFRB_PUB bus routes -> total={stats['total_routes']}, geom={stats['total_geom']}")


if __name__ == "__main__":
    main()
