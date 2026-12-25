#!/usr/bin/env python3
"""Export the committed map snapshot as a public GeoJSON + Parquet dataset.

Reads the materialized web snapshot:
  web/routes.json, web/geo.json, web/geometry.json, web/data-meta.json

Writes, under dist/hf/data/:
  routes.geojson     one feature per route; LineString where OSRM geometry
                     exists, null geometry otherwise (never a fabricated line)
  endpoints.geojson  one Point per resolved origin/destination, with status,
                     confidence, OSM id, and override/alias provenance
  routes.parquet     one row per route for analysis and the HF dataset viewer

Usage:
    uv run python scripts/export_hf_dataset.py
    uv run python scripts/export_hf_dataset.py --out dist/hf
"""
import argparse
import json
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DEFAULT_OUT = ROOT / "dist" / "hf" / "data"

# Broad Philippines bounding box; a coordinate outside this is a data error,
# not something to publish.
PH_BBOX = (116.0, 4.0, 127.0, 21.5)

PARQUET_SCHEMA = pa.schema([
    ("route_id", pa.int64()),
    ("route_name", pa.string()),
    ("region", pa.string()),
    ("region_label", pa.string()),
    ("transpo_type", pa.string()),
    ("route_status", pa.string()),
    ("route_status_label", pa.string()),
    ("is_consolidated", pa.bool_()),
    ("above_60pct", pa.bool_()),
    ("origin", pa.string()),
    ("destination", pa.string()),
    ("via", pa.string()),
    ("source_file", pa.string()),
    ("origin_status", pa.string()),
    ("destination_status", pa.string()),
    ("origin_resolved_name", pa.string()),
    ("origin_lat", pa.float64()),
    ("origin_lon", pa.float64()),
    ("destination_resolved_name", pa.string()),
    ("destination_lat", pa.float64()),
    ("destination_lon", pa.float64()),
    ("has_geometry", pa.bool_()),
    ("geometry_source", pa.string()),
])


def _in_ph_bbox(lon: float, lat: float) -> bool:
    min_lon, min_lat, max_lon, max_lat = PH_BBOX
    return min_lon <= lon <= max_lon and min_lat <= lat <= max_lat


def _check_coord(lon, lat, context: str) -> None:
    if not isinstance(lon, (int, float)) or not isinstance(lat, (int, float)):
        raise ValueError(f"{context}: non-numeric coordinate {lon!r}, {lat!r}")
    if not _in_ph_bbox(float(lon), float(lat)):
        raise ValueError(f"{context}: coordinate outside PH bbox {lon!r}, {lat!r}")


def _route_properties(route: dict, geo: dict | None) -> dict:
    props = {
        "route_id": route["id"],
        "route_name": route.get("route_name"),
        "region": route.get("region"),
        "region_label": route.get("region_label"),
        "transpo_type": route.get("transpo_type"),
        "route_status": route.get("route_status"),
        "route_status_label": route.get("route_status_label"),
        "is_consolidated": route.get("is_consolidated"),
        "above_60pct": route.get("above_60pct"),
        "origin": route.get("origin"),
        "destination": route.get("destination"),
        "via": route.get("via"),
        "source_file": route.get("source_file"),
        "origin_status": (geo or {}).get("origin_status"),
        "destination_status": (geo or {}).get("destination_status"),
    }
    return props


def _endpoint_feature(route: dict, geo: dict, endpoint: str) -> dict | None:
    point = geo.get(endpoint)
    if not point:
        return None
    lon, lat = point["lon"], point["lat"]
    _check_coord(lon, lat, f"route {route['id']} {endpoint}")
    props = {
        "route_id": route["id"],
        "endpoint": endpoint,
        "query_text": route.get(endpoint),
        "endpoint_name": point.get("name"),
        "status": geo.get(f"{endpoint}_status"),
        "confidence": point.get("confidence"),
        "osm": point.get("osm"),
        "manual": bool(point.get("manual", False)),
        "region": route.get("region"),
        "region_label": route.get("region_label"),
        "route_name": route.get("route_name"),
        "transpo_type": route.get("transpo_type"),
    }
    override = point.get("override")
    if override:
        props.update({
            "override_source": override.get("source"),
            "override_key": override.get("key"),
            "override_kind": override.get("kind"),
            "override_why": override.get("why"),
            "override_authoritative": override.get("authoritative"),
        })
    alias = point.get("alias")
    if alias:
        props.update({
            "alias_source": alias.get("source"),
            "alias_from": alias.get("from"),
            "alias_to": alias.get("to"),
        })
    return {
        "type": "Feature",
        "id": f"{route['id']}:{endpoint}",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": props,
    }


def _route_feature(route: dict, geo: dict | None, line_coords: list | None) -> dict:
    if line_coords is not None:
        for i, pair in enumerate(line_coords):
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise ValueError(f"route {route['id']} geometry point {i} is not [lon, lat]")
            _check_coord(pair[0], pair[1], f"route {route['id']} geometry point {i}")
        geometry = {"type": "LineString", "coordinates": line_coords}
        geometry_source = "osrm"
    else:
        geometry = None
        geometry_source = None
    props = _route_properties(route, geo)
    props["has_geometry"] = line_coords is not None
    props["geometry_source"] = geometry_source
    return {
        "type": "Feature",
        "id": route["id"],
        "geometry": geometry,
        "properties": props,
    }


def build_artifacts(routes: list, geo: list, geometry: dict, meta: dict) -> dict:
    """Build all three dataset artifacts from in-memory snapshot data."""
    geo_by_id = {g["id"]: g for g in geo}
    route_ids = [r["id"] for r in routes]
    if len(route_ids) != len(set(route_ids)):
        raise ValueError("duplicate route ids in routes.json")
    missing_geo = sorted(set(route_ids) - set(geo_by_id))
    if missing_geo:
        raise ValueError(f"geo.json missing route ids: {missing_geo[:5]}")
    extra_geo = sorted(set(geo_by_id) - set(route_ids))
    if extra_geo:
        raise ValueError(f"geo.json has unknown route ids: {extra_geo[:5]}")

    geom_by_id = {}
    for key, coords in geometry.items():
        try:
            rid = int(key)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"geometry key is not a route id: {key!r}") from exc
        if rid not in geo_by_id:
            raise ValueError(f"geometry has unknown route id: {rid}")
        if coords is None or coords == []:
            # geometry.json negative-caches failed OSRM lookups as [].
            geom_by_id[rid] = None
            continue
        if not isinstance(coords, list) or len(coords) < 2:
            raise ValueError(f"route {rid} geometry needs at least two points")
        geom_by_id[rid] = coords

    route_features = []
    endpoint_features = []
    parquet_rows = []
    status_counts = {"geocoded": 0, "city_estimate": 0, "unknown": 0}
    both_endpoints = 0
    for route in routes:
        rid = route["id"]
        g = geo_by_id[rid]
        line = geom_by_id.get(rid)
        route_features.append(_route_feature(route, g, line))
        for endpoint in ("origin", "destination"):
            feature = _endpoint_feature(route, g, endpoint)
            if feature is not None:
                endpoint_features.append(feature)
        for endpoint in ("origin", "destination"):
            status = g.get(f"{endpoint}_status")
            if status in status_counts:
                status_counts[status] += 1
        o = g.get("origin")
        d = g.get("destination")
        if o and d:
            both_endpoints += 1
        parquet_rows.append({
            "route_id": rid,
            "route_name": route.get("route_name"),
            "region": route.get("region"),
            "region_label": route.get("region_label"),
            "transpo_type": route.get("transpo_type"),
            "route_status": route.get("route_status"),
            "route_status_label": route.get("route_status_label"),
            "is_consolidated": route.get("is_consolidated"),
            "above_60pct": route.get("above_60pct"),
            "origin": route.get("origin"),
            "destination": route.get("destination"),
            "via": route.get("via"),
            "source_file": route.get("source_file"),
            "origin_status": g.get("origin_status"),
            "destination_status": g.get("destination_status"),
            "origin_resolved_name": o.get("name") if o else None,
            "origin_lat": o.get("lat") if o else None,
            "origin_lon": o.get("lon") if o else None,
            "destination_resolved_name": d.get("name") if d else None,
            "destination_lat": d.get("lat") if d else None,
            "destination_lon": d.get("lon") if d else None,
            "has_geometry": line is not None,
            "geometry_source": "osrm" if line is not None else None,
        })

    snapshot = {
        "last_updated": meta.get("last_updated"),
        "route_count": len(routes),
        "source_files": meta.get("source_files", []),
    }
    routes_geojson = {
        "type": "FeatureCollection",
        "name": "ltfrb_routes",
        "metadata": snapshot,
        "features": route_features,
    }
    endpoints_geojson = {
        "type": "FeatureCollection",
        "name": "ltfrb_route_endpoints",
        "metadata": snapshot,
        "features": endpoint_features,
    }
    summary = {
        "routes": len(routes),
        "route_features": len(route_features),
        "route_lines": sum(1 for f in route_features if f["geometry"] is not None),
        "endpoint_features": len(endpoint_features),
        "parquet_rows": len(parquet_rows),
        "endpoints_geocoded": status_counts["geocoded"],
        "endpoints_city_estimate": status_counts["city_estimate"],
        "endpoints_unknown": status_counts["unknown"],
        "routes_both_endpoints": both_endpoints,
    }
    return {
        "routes_geojson": routes_geojson,
        "endpoints_geojson": endpoints_geojson,
        "parquet_rows": parquet_rows,
        "summary": summary,
    }


def write_artifacts(artifacts: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    routes_geo = out_dir / "routes.geojson"
    endpoints_geo = out_dir / "endpoints.geojson"
    routes_parquet = out_dir / "routes.parquet"
    routes_geo.write_text(
        json.dumps(artifacts["routes_geojson"], ensure_ascii=False),
        encoding="utf-8",
    )
    endpoints_geo.write_text(
        json.dumps(artifacts["endpoints_geojson"], ensure_ascii=False),
        encoding="utf-8",
    )
    table = pa.Table.from_pylist(artifacts["parquet_rows"], schema=PARQUET_SCHEMA)
    pq.write_table(table, routes_parquet, compression="snappy")


def load_snapshot(web: Path = WEB) -> tuple[list, list, dict, dict]:
    routes = json.loads((web / "routes.json").read_text(encoding="utf-8"))
    geo = json.loads((web / "geo.json").read_text(encoding="utf-8"))
    geometry = json.loads((web / "geometry.json").read_text(encoding="utf-8"))
    meta_path = web / "data-meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    return routes, geo, geometry, meta


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--web", type=Path, default=WEB)
    args = ap.parse_args()
    try:
        routes, geo, geometry, meta = load_snapshot(args.web)
        artifacts = build_artifacts(routes, geo, geometry, meta)
        write_artifacts(artifacts, args.out)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"export failed: {exc}", file=sys.stderr)
        return 1
    s = artifacts["summary"]
    print(
        f"wrote {args.out} — routes={s['routes']} "
        f"route_features={s['route_features']} lines={s['route_lines']} "
        f"endpoint_features={s['endpoint_features']} parquet_rows={s['parquet_rows']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
