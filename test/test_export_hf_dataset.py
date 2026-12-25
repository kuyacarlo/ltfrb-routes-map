"""Tests for export_hf_dataset.py — synthetic fixtures plus a real-snapshot smoke test."""
import importlib.util
import json
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "export_hf_dataset", ROOT / "scripts" / "export_hf_dataset.py"
)
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)


def _route(rid, origin="BAGUIO CITY", destination="TUBLAY", **extra):
    base = {
        "id": rid,
        "region": "cordillera",
        "region_label": "Cordillera Administrative Region",
        "transpo_type": "PUJ",
        "route_name": f"{origin} - {destination}",
        "origin": origin,
        "destination": destination,
        "via": None,
        "route_status": "no_lptrp",
        "route_status_label": "No LPTRP",
        "is_consolidated": True,
        "above_60pct": False,
        "source_file": "PUJ Routes.csv",
    }
    base.update(extra)
    return base


def _geo(rid, origin=None, origin_status="unknown", destination=None,
         destination_status="unknown"):
    return {
        "id": rid,
        "origin": origin,
        "origin_status": origin_status,
        "destination": destination,
        "destination_status": destination_status,
    }


def _sample():
    routes = [
        _route(0),
        _route(1, origin="MANILA", destination="QUEZON CITY"),
    ]
    geo = [
        _geo(
            0,
            origin={"lat": 16.412, "lon": 120.593, "name": "Baguio City",
                    "osm": "relation/1", "confidence": "high"},
            origin_status="geocoded",
            destination={"lat": 16.6, "lon": 120.8, "name": "Tublay",
                         "osm": "node/2", "confidence": "low", "manual": True,
                         "override": {"source": "web/overrides.json", "key": "TUBLAY",
                                      "kind": "query", "why": "test reason"}},
            destination_status="city_estimate",
        ),
        _geo(
            1,
            origin={"lat": 14.599, "lon": 120.984, "name": "Manila",
                    "osm": "relation/3", "confidence": "high",
                    "alias": {"source": "web/aliases.json", "from": "MANILA",
                              "to": "CITY OF MANILA"}},
            origin_status="geocoded",
            destination=None,
            destination_status="unknown",
        ),
    ]
    geometry = {"0": [[120.593, 16.412], [120.65, 16.45], [120.8, 16.6]]}
    meta = {"last_updated": "2026-12-24T17:57:44Z", "route_count": 2,
            "source_files": ["PUJ Routes.csv"]}
    return routes, geo, geometry, meta


def test_route_features_have_geometry_only_when_osrm_exists():
    routes, geo, geometry, meta = _sample()
    art = exporter.build_artifacts(routes, geo, geometry, meta)
    feats = art["routes_geojson"]["features"]
    assert len(feats) == 2
    assert feats[0]["id"] == 0
    assert feats[0]["geometry"]["type"] == "LineString"
    assert len(feats[0]["geometry"]["coordinates"]) == 3
    assert feats[0]["properties"]["has_geometry"] is True
    assert feats[0]["properties"]["geometry_source"] == "osrm"
    # No fabricated straight line for a route with no OSRM geometry.
    assert feats[1]["geometry"] is None
    assert feats[1]["properties"]["has_geometry"] is False
    assert feats[1]["properties"]["geometry_source"] is None


def test_route_properties_carry_metadata_and_statuses():
    routes, geo, geometry, meta = _sample()
    art = exporter.build_artifacts(routes, geo, geometry, meta)
    p = art["routes_geojson"]["features"][0]["properties"]
    assert p["route_id"] == 0
    assert p["route_name"] == "BAGUIO CITY - TUBLAY"
    assert p["region_label"] == "Cordillera Administrative Region"
    assert p["route_status_label"] == "No LPTRP"
    assert p["origin_status"] == "geocoded"
    assert p["destination_status"] == "city_estimate"
    assert art["routes_geojson"]["metadata"]["route_count"] == 2
    s = art["summary"]
    assert s["endpoints_geocoded"] == 2
    assert s["endpoints_city_estimate"] == 1
    assert s["endpoints_unknown"] == 1
    assert s["routes_both_endpoints"] == 1


def test_endpoints_carry_status_confidence_and_provenance():
    routes, geo, geometry, meta = _sample()
    art = exporter.build_artifacts(routes, geo, geometry, meta)
    feats = art["endpoints_geojson"]["features"]
    assert len(feats) == 3  # route 1 destination is unknown -> omitted
    by_id = {f["id"]: f for f in feats}
    origin = by_id["0:origin"]
    assert origin["geometry"] == {"type": "Point", "coordinates": [120.593, 16.412]}
    assert origin["properties"]["status"] == "geocoded"
    assert origin["properties"]["query_text"] == "BAGUIO CITY"
    assert origin["properties"]["manual"] is False
    dest = by_id["0:destination"]
    assert dest["properties"]["status"] == "city_estimate"
    assert dest["properties"]["confidence"] == "low"
    assert dest["properties"]["manual"] is True
    assert dest["properties"]["override_key"] == "TUBLAY"
    assert dest["properties"]["override_why"] == "test reason"
    manila = by_id["1:origin"]
    assert manila["properties"]["alias_from"] == "MANILA"
    assert manila["properties"]["alias_to"] == "CITY OF MANILA"


def test_validation_rejects_missing_geo_id():
    routes, geo, geometry, meta = _sample()
    try:
        exporter.build_artifacts(routes, geo[:1], geometry, meta)
    except ValueError as exc:
        assert "missing route ids" in str(exc)
    else:
        raise AssertionError("expected missing geo id error")


def test_validation_rejects_unknown_geometry_id():
    routes, geo, geometry, meta = _sample()
    geometry = {**geometry, "999": [[120.0, 14.0], [121.0, 15.0]]}
    try:
        exporter.build_artifacts(routes, geo, geometry, meta)
    except ValueError as exc:
        assert "unknown route id" in str(exc)
    else:
        raise AssertionError("expected unknown geometry id error")


def test_validation_rejects_out_of_bbox_coordinate():
    routes, geo, geometry, meta = _sample()
    geo = json.loads(json.dumps(geo))
    geo[0]["origin"].update({"lat": 51.5, "lon": -0.1})
    try:
        exporter.build_artifacts(routes, geo, geometry, meta)
    except ValueError as exc:
        assert "outside PH bbox" in str(exc)
    else:
        raise AssertionError("expected bbox error")


def test_validation_rejects_short_geometry():
    routes, geo, geometry, meta = _sample()
    geometry = {"0": [[120.593, 16.412]]}
    try:
        exporter.build_artifacts(routes, geo, geometry, meta)
    except ValueError as exc:
        assert "at least two points" in str(exc)
    else:
        raise AssertionError("expected short geometry error")


def test_empty_geometry_negative_cache_becomes_null_geometry():
    routes, geo, geometry, meta = _sample()
    geometry = {"0": [], "1": []}
    art = exporter.build_artifacts(routes, geo, geometry, meta)
    assert all(f["geometry"] is None for f in art["routes_geojson"]["features"])
    assert art["summary"]["route_lines"] == 0


def test_write_artifacts_parquet_roundtrip(tmp_path):
    routes, geo, geometry, meta = _sample()
    art = exporter.build_artifacts(routes, geo, geometry, meta)
    exporter.write_artifacts(art, tmp_path)
    assert (tmp_path / "routes.geojson").is_file()
    assert (tmp_path / "endpoints.geojson").is_file()
    assert (tmp_path / "routes.parquet").is_file()

    routes_geo = json.loads((tmp_path / "routes.geojson").read_text())
    endpoints_geo = json.loads((tmp_path / "endpoints.geojson").read_text())
    assert routes_geo["type"] == "FeatureCollection"
    assert len(routes_geo["features"]) == 2
    assert len(endpoints_geo["features"]) == 3

    table = pq.read_table(tmp_path / "routes.parquet")
    assert table.num_rows == 2
    cols = table.to_pylist()
    assert cols[0]["route_id"] == 0
    assert cols[0]["has_geometry"] is True
    assert cols[0]["geometry_source"] == "osrm"
    assert cols[0]["origin_lat"] == 16.412
    assert cols[1]["has_geometry"] is False
    assert cols[1]["destination_lat"] is None
    assert cols[1]["origin_status"] == "geocoded"


def test_cli_writes_to_custom_out(tmp_path):
    routes, geo, geometry, meta = _sample()
    web = tmp_path / "web"
    web.mkdir()
    (web / "routes.json").write_text(json.dumps(routes))
    (web / "geo.json").write_text(json.dumps(geo))
    (web / "geometry.json").write_text(json.dumps(geometry))
    (web / "data-meta.json").write_text(json.dumps(meta))
    out = tmp_path / "out"
    # main() parses argv; monkeypatch sys.argv for a direct CLI test.
    import sys
    old = sys.argv
    sys.argv = ["export_hf_dataset.py", "--web", str(web), "--out", str(out)]
    try:
        assert exporter.main() == 0
    finally:
        sys.argv = old
    assert (out / "routes.parquet").is_file()


def test_real_snapshot_invariants():
    routes, geo, geometry, meta = exporter.load_snapshot()
    art = exporter.build_artifacts(routes, geo, geometry, meta)
    s = art["summary"]
    assert s["routes"] == len(routes)
    assert s["route_features"] == len(routes)
    valid_geom = {
        int(k) for k, v in geometry.items()
        if isinstance(v, list) and len(v) >= 2
    }
    assert s["route_lines"] == len(valid_geom)
    assert s["endpoint_features"] == sum(
        1 for g in geo for k in ("origin", "destination") if g.get(k)
    )
    assert s["parquet_rows"] == len(routes)
    # Every published line must be backed by geometry.json; nothing invented.
    line_ids = {
        f["id"] for f in art["routes_geojson"]["features"] if f["geometry"] is not None
    }
    assert line_ids == valid_geom
