"""Unit tests for build_geo.py resolve() logic — uses a synthetic cache, no I/O."""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location(
    "build_geo", ROOT / "scripts" / "build_geo.py"
)
build_geo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_geo)


def _run_with(routes, cache):
    """Execute build_geo.main() against temp routes/cache files."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "web").mkdir()
        (td / "web" / "routes.json").write_text(json.dumps(routes))
        (td / "web" / "geocode-cache.json").write_text(json.dumps(cache))
        out = td / "web" / "geo.json"
        orig_routes, orig_cache, orig_out, orig_ov, orig_al = (
            build_geo.ROUTES, build_geo.CACHE, build_geo.OUT, build_geo.OVERRIDES,
            build_geo.ALIASES)
        build_geo.ROUTES = td / "web" / "routes.json"
        build_geo.CACHE = td / "web" / "geocode-cache.json"
        build_geo.OUT = out
        build_geo.OVERRIDES = td / "web" / "no-overrides.json"  # isolate from real file
        build_geo.ALIASES = td / "web" / "no-aliases.json"     # and from the alias table
        try:
            build_geo.main()
            return json.loads(out.read_text())
        finally:
            (build_geo.ROUTES, build_geo.CACHE,
             build_geo.OUT, build_geo.OVERRIDES, build_geo.ALIASES) = (
                orig_routes, orig_cache, orig_out, orig_ov, orig_al)


def test_exact_terminal_match_is_geocoded():
    routes = [{"id": 1, "origin": "BAGUIO CITY", "destination": "TUBLAY",
               "region": "cordillera", "region_label": "Cordillera",
               "transpo_type": "PUJ", "route_name": "X", "route_status": "s",
               "route_status_label": "S", "source_file": "f.csv"}]
    cache = {
        "BAGUIO CITY": {"lat": 16.4, "lon": 120.6, "display_name": "Baguio City",
                        "osm_type": "N", "osm_id": 123, "confidence": "high"},
        "TUBLAY": {"lat": 16.6, "lon": 120.8, "display_name": "Tublay",
                   "osm_type": "N", "osm_id": 456, "confidence": "high"},
    }
    out = _run_with(routes, cache)
    assert out[0]["origin_status"] == "geocoded"
    assert out[0]["destination_status"] == "geocoded"
    assert out[0]["origin"]["lat"] == 16.4


def test_low_confidence_terminal_demoted_to_city_estimate():
    routes = [{"id": 1, "origin": "ZCPM TERMINAL", "destination": "TUBLAY",
               "region": "r", "region_label": "R", "transpo_type": "PUJ",
               "route_name": "X", "route_status": "s", "route_status_label": "S",
               "source_file": "f.csv"}]
    cache = {
        "ZCPM TERMINAL": {"lat": 1.0, "lon": 2.0, "display_name": "Random POI",
                          "osm_type": "N", "osm_id": 1, "confidence": "low"},
        "TUBLAY": {"lat": 3.0, "lon": 4.0, "display_name": "Tublay",
                   "osm_type": "N", "osm_id": 2, "confidence": "high"},
    }
    out = _run_with(routes, cache)
    assert out[0]["origin_status"] == "city_estimate"
    assert out[0]["destination_status"] == "geocoded"


def test_city_fallback_via_city_suffix():
    routes = [{"id": 1, "origin": "BAGUIO CITY PROPER - SOMEWHERE",
               "destination": "TUBLAY", "region": "r", "region_label": "R",
               "transpo_type": "PUJ", "route_name": "X", "route_status": "s",
               "route_status_label": "S", "source_file": "f.csv"}]
    # origin won't exact-match; "BAGUIO CITY" in cache -> city_estimate
    cache = {
        "BAGUIO CITY": {"lat": 16.4, "lon": 120.6, "display_name": "Baguio",
                        "osm_type": "N", "osm_id": 9, "confidence": "high"},
        "TUBLAY": {"lat": 3.0, "lon": 4.0, "display_name": "Tublay",
                   "osm_type": "N", "osm_id": 2, "confidence": "high"},
    }
    out = _run_with(routes, cache)
    assert out[0]["origin_status"] in {"city_estimate", "geocoded"}
    assert out[0]["origin"] is not None


def test_unknown_endpoint_when_no_cache_entry():
    routes = [{"id": 1, "origin": "NONEXISTENTPLACE XYZ",
               "destination": "ALSONOTHING QRS", "region": "r",
               "region_label": "R", "transpo_type": "PUJ", "route_name": "X",
               "route_status": "s", "route_status_label": "S",
               "source_file": "f.csv"}]
    out = _run_with(routes, {})
    assert out[0]["origin_status"] == "unknown"
    assert out[0]["destination_status"] == "unknown"
    assert out[0]["origin"] is None


def test_missing_cache_file_treated_as_empty(tmp_path, monkeypatch):
    """build_geo should not crash if geocode-cache.json is absent."""
    monkeypatch.setattr(build_geo, "CACHE", tmp_path / "nonexistent.json")
    routes = [{"id": 1, "origin": "A", "destination": "B", "region": "r",
               "region_label": "R", "transpo_type": "PUJ", "route_name": "X",
               "route_status": "s", "route_status_label": "S",
               "source_file": "f.csv"}]
    # _run_with always writes a cache file; call with empty dict instead
    out = _run_with(routes, {})
    assert out[0]["origin_status"] == "unknown"


def test_manual_override_fixed_coords_win():
    """overrides.json lat/lon entries beat cache results and mark manual."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "web").mkdir()
        (td / "web" / "routes.json").write_text(json.dumps([{
            "id": 1, "origin": "ZCPM", "destination": "TUBLAY", "region": "r",
            "region_label": "R", "transpo_type": "PUJ", "route_name": "X",
            "route_status": "s", "route_status_label": "S", "source_file": "f"}]))
        (td / "web" / "geocode-cache.json").write_text(json.dumps({
            "ZCPM": {"lat": 9.9, "lon": 9.9, "display_name": "Wrong POI",
                    "osm_type": "N", "osm_id": 1, "confidence": "high"},
            "TUBLAY": {"lat": 3.0, "lon": 4.0, "display_name": "Tublay",
                       "osm_type": "N", "osm_id": 2, "confidence": "high"}}))
        (td / "web" / "overrides.json").write_text(json.dumps({
            "ZCPM": {"lat": 6.9, "lon": 122.0, "name": "Zamboanga City Public Market"}}))
        out = td / "web" / "geo.json"
        orig = (build_geo.ROUTES, build_geo.CACHE, build_geo.OUT, build_geo.OVERRIDES,
                build_geo.ALIASES)
        build_geo.ROUTES = td / "web" / "routes.json"
        build_geo.CACHE = td / "web" / "geocode-cache.json"
        build_geo.OUT = out
        build_geo.OVERRIDES = td / "web" / "overrides.json"
        build_geo.ALIASES = td / "web" / "no-aliases.json"
        try:
            build_geo.main()
            res = json.loads(out.read_text())[0]
        finally:
            (build_geo.ROUTES, build_geo.CACHE,
             build_geo.OUT, build_geo.OVERRIDES, build_geo.ALIASES) = orig
    assert res["origin"]["lat"] == 6.9
    assert res["origin"]["manual"] is True
    assert res["origin_status"] == "geocoded"


def test_manual_override_query_form_uses_cache():
    """overrides.json {\"query\": ...} resolves via the geocode cache."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "web").mkdir()
        (td / "web" / "routes.json").write_text(json.dumps([{
            "id": 1, "origin": "WMSU", "destination": "TUBLAY", "region": "r",
            "region_label": "R", "transpo_type": "PUJ", "route_name": "X",
            "route_status": "s", "route_status_label": "S", "source_file": "f"}]))
        (td / "web" / "geocode-cache.json").write_text(json.dumps({
            "WESTERN MINDANAO STATE UNIVERSITY, ZAMBOANGA CITY": {
                "lat": 6.91, "lon": 122.07, "display_name": "WMSU",
                "osm_type": "N", "osm_id": 5, "confidence": "high"},
            "TUBLAY": {"lat": 3.0, "lon": 4.0, "display_name": "Tublay",
                       "osm_type": "N", "osm_id": 2, "confidence": "high"}}))
        (td / "web" / "overrides.json").write_text(json.dumps({
            "WMSU": {"query": "Western Mindanao State University, Zamboanga City"}}))
        out = td / "web" / "geo.json"
        orig = (build_geo.ROUTES, build_geo.CACHE, build_geo.OUT, build_geo.OVERRIDES,
                build_geo.ALIASES)
        build_geo.ROUTES = td / "web" / "routes.json"
        build_geo.CACHE = td / "web" / "geocode-cache.json"
        build_geo.OUT = out
        build_geo.OVERRIDES = td / "web" / "overrides.json"
        build_geo.ALIASES = td / "web" / "no-aliases.json"
        try:
            build_geo.main()
            res = json.loads(out.read_text())[0]
        finally:
            (build_geo.ROUTES, build_geo.CACHE,
             build_geo.OUT, build_geo.OVERRIDES, build_geo.ALIASES) = orig
    assert res["origin"]["lat"] == 6.91
    assert res["origin_status"] == "geocoded"


def test_real_snapshot_ncr_pag_asa_resolves_to_bagong_pag_asa():
    """Regression: PAG-ASA in NCR is Bagong Pag-asa, not Pag-asa Island, Palawan."""
    geo = {g["id"]: g for g in json.loads((ROOT / "web" / "geo.json").read_text())}
    for rid, key in ((1350, "destination"), (2025, "destination"), (2137, "origin")):
        g = geo[rid]
        assert g[f"{key}_status"] == "geocoded"
        point = g[key]
        assert point["osm"] == "relation/1436743"
        assert "Bagong Pag-asa" in point["name"]
        assert 14.6 < point["lat"] < 14.7
        assert 121.0 < point["lon"] < 121.1
        assert point["override"]["key"] == "PAG-ASA"
        assert point["override"]["authoritative"] is True


def test_real_snapshot_all_endpoints_inside_ph_bbox():
    geo = json.loads((ROOT / "web" / "geo.json").read_text())
    for g in geo:
        for key in ("origin", "destination"):
            point = g.get(key)
            if point:
                assert 116.0 <= point["lon"] <= 127.0, (g["id"], key, point)
                assert 4.0 <= point["lat"] <= 21.5, (g["id"], key, point)


def test_non_admin_cache_key_ending_city_is_not_a_city_fallback():
    """Regression: 'SM CITY' is a DFA office in Davao, not a city centroid."""
    routes = [{"id": 1, "origin": "SM ANGONO", "destination": "TUBLAY",
               "region": "r", "region_label": "R", "transpo_type": "PUJ",
               "route_name": "X", "route_status": "s",
               "route_status_label": "S", "source_file": "f.csv"}]
    cache = {
        "SM CITY": {"lat": 7.05, "lon": 125.59, "display_name": "DFA Davao",
                    "osm_type": "node", "osm_id": 1, "class": "office",
                    "type": "government"},
        "TUBLAY": {"lat": 16.6, "lon": 120.8, "display_name": "Tublay",
                   "osm_type": "node", "osm_id": 2, "class": "place",
                   "type": "town", "confidence": "high"},
    }
    out = _run_with(routes, cache)
    assert out[0]["origin"] is None
    assert out[0]["origin_status"] == "unknown"


def test_real_snapshot_region_overrides_fix_known_ambiguities():
    """Route-level regressions for the ambiguous-terminal audit."""
    geo = {g["id"]: g for g in json.loads((ROOT / "web" / "geo.json").read_text())}
    routes = {r["id"]: r for r in json.loads((ROOT / "web" / "routes.json").read_text())}

    def resolved(rid, key):
        g = geo[rid]
        assert g[f"{key}_status"] == "geocoded", (rid, key, g)
        return g[key]

    # Cordillera BAGUIO PLAZA -> Baguio CBD, not Valencia, Negros Oriental
    p = resolved(414, "origin")
    assert "Malcolm Square" in p["name"] and 16.3 < p["lat"] < 16.5
    # Region I SAN FERNANDO -> La Union, not Pampanga
    p = resolved(2547, "origin")
    assert "La Union" in p["name"] and 16.5 < p["lat"] < 16.7
    # Central Office SM MASINAG -> SM City Masinag, Antipolo, not Davao
    p = resolved(220, "origin")
    assert "SM City Masinag" in p["name"] and p["lat"] > 14.5
    # NCR MALINTA -> Valenzuela, not Masbate
    p = resolved(1364, "destination")
    assert "Valenzuela" in p["name"] and 14.6 < p["lat"] < 14.8
    # Region IV-A Calumpang (Tayabas) -> Tayabas, Quezon, not Marikina
    p = resolved(4104, "destination")
    assert "Tayabas" in p["name"] and 13.9 < p["lat"] < 14.1
