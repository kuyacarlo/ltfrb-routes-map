"""End-to-end pipeline test: route names -> consolidate -> geocode (mocked)
-> build_geo -> assert output shape. Also a web/index.html smoke check.
"""
import csv
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def _load(name):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


consolidate = _load("consolidate")
geocode = _load("geocode")
build_geo = _load("build_geo")


@pytest.fixture()
def pipeline(tmp_path, monkeypatch):
    """Redirect all pipeline outputs into tmp_path and stub Nominatim."""
    web = tmp_path / "web"
    web.mkdir()
    outdir = tmp_path / "output" / "region_1_test"
    outdir.mkdir(parents=True)

    monkeypatch.setattr(consolidate, "OUT", web / "routes.json")
    monkeypatch.setattr(consolidate, "ROOT", tmp_path)
    monkeypatch.setattr(geocode, "ROUTES", web / "routes.json")
    monkeypatch.setattr(geocode, "CACHE", web / "geocode-cache.json")
    monkeypatch.setattr(build_geo, "ROUTES", web / "routes.json")
    monkeypatch.setattr(build_geo, "CACHE", web / "geocode-cache.json")
    monkeypatch.setattr(build_geo, "OUT", web / "geo.json")

    # Fake Nominatim: known places get coords, unknowns return [].
    known = {
        "BAGUIO CITY": (16.4023, 120.5960, "place", "city", 0.8),
        "TUBLAY": (16.6551, 120.7953, "place", "town", 0.6),
        "NAGA CITY": (13.6194, 123.1948, "place", "city", 0.9),
        "LEGAZPI CITY": (13.1396, 123.7438, "place", "city", 0.85),
        "ZCPM TERMINAL": (14.0, 121.0, "amenity", "fuel", 0.05),
    }

    def fake_fetch(query):
        q = query.rsplit(",", 1)[0].strip().upper()
        if q in known:
            lat, lon, cls, typ, imp = known[q]
            return [{
                "lat": str(lat), "lon": str(lon),
                "display_name": f"{q}, Philippines",
                "class": cls, "type": typ, "importance": imp,
                "osm_type": "N", "osm_id": 1,
            }]
        return []

    monkeypatch.setattr(geocode, "_fetch", fake_fetch)
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)

    return {"web": web, "outdir": outdir}


def _write_csv(outdir, rows):
    with open(outdir / "routes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def _route_row(name, **kw):
    row = {
        "transpo_type": "PUJ",
        "route_name": name,
        "route_status": "approved_lptrp",
        "is_consolidated": "false",
        "is_above_consolidation_threshold": "false",
    }
    row.update(kw)
    return row


def test_pipeline_end_to_end(pipeline, monkeypatch):
    outdir, web = pipeline["outdir"], pipeline["web"]
    _write_csv(outdir, [
        _route_row("BAGUIO CITY - TUBLAY VIA CAPONGA"),
        _route_row("NAGA CITY - LEGAZPI CITY V.V."),
        _route_row("ZCPM TERMINAL - SOMEWHERE UNKNOWN"),
        _route_row("ROUTE 12 BUTUAN INTRA-CITY"),  # bad terminal, filtered
    ])

    # 1. consolidate
    monkeypatch.setattr(sys, "argv", ["consolidate.py"])
    consolidate.main()
    routes = json.loads((web / "routes.json").read_text())
    assert len(routes) == 4
    by_name = {r["route_name"]: r for r in routes}
    assert by_name["BAGUIO CITY - TUBLAY VIA CAPONGA"]["origin"] == "BAGUIO CITY"
    assert by_name["BAGUIO CITY - TUBLAY VIA CAPONGA"]["via"] == "CAPONGA"
    assert by_name["NAGA CITY - LEGAZPI CITY V.V."]["destination"] == "LEGAZPI CITY"

    # 2. geocode (city pass + terminal pass; min-count=1 to catch singletons)
    monkeypatch.setattr(
        sys, "argv", ["geocode.py", "--min-count", "1", "--max-queries", "50"])
    geocode.main()
    cache = json.loads((web / "geocode-cache.json").read_text())
    assert cache["BAGUIO CITY"]["confidence"] == "high"
    assert cache["ZCPM TERMINAL"]["confidence"] == "low"

    # 3. build geo.json
    build_geo.main()
    geo = json.loads((web / "geo.json").read_text())
    assert len(geo) == len(routes)
    g = {r["id"]: r for r in geo}

    bag = g[by_name["BAGUIO CITY - TUBLAY VIA CAPONGA"]["id"]]
    assert bag["origin_status"] == "geocoded"
    assert bag["destination_status"] == "geocoded"
    assert bag["origin"]["lat"] == pytest.approx(16.4023)

    # Low-confidence terminal demoted; unknown stays unknown.
    zc = g[by_name["ZCPM TERMINAL - SOMEWHERE UNKNOWN"]["id"]]
    assert zc["origin_status"] == "city_estimate"  # demoted low -> estimate
    assert zc["destination_status"] == "unknown"
    assert zc["destination"] is None

    # Junk route: both endpoints unknown, no coords invented.
    junk = g[by_name["ROUTE 12 BUTUAN INTRA-CITY"]["id"]]
    assert junk["origin_status"] == "unknown" or junk["destination_status"] == "unknown"


def test_pipeline_geocode_only_mode(pipeline, monkeypatch, capsys):
    """--city-only stops after the city pass."""
    web = pipeline["web"]
    (web / "routes.json").write_text(json.dumps([
        {"id": 0, "region": "r", "region_label": "R", "transpo_type": "PUJ",
         "route_name": "BAGUIO CITY - TUBLAY", "origin": "BAGUIO CITY",
         "destination": "TUBLAY", "via": None, "route_status": "s",
         "route_status_label": "S", "is_consolidated": False,
         "above_60pct": False, "source_file": "f.csv"},
    ]))
    monkeypatch.setattr(
        sys, "argv", ["geocode.py", "--city-only", "--min-count", "1"])
    geocode.main()
    cache = json.loads((web / "geocode-cache.json").read_text())
    # city_candidates strips the " CITY" suffix, so the key is the bare name
    assert "BAGUIO" in cache
    # city-only: TUBLAY (no CITY suffix) should not be queried
    assert "TUBLAY" not in cache


# ---------- web smoke ----------

def test_web_index_html_has_required_dom_and_cdn():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    # Leaflet + markercluster CDN references
    assert "unpkg.com/leaflet@" in html
    assert "leaflet.js" in html
    assert "leaflet.markercluster" in html
    # Required DOM ids used by app.js logic
    for dom_id in ["map", "side", "filters", "fRegion", "fType", "fStatus",
                   "fGeo", "fQ", "list", "count", "fitBtn", "exportBtn",
                   "provBtn", "notice", "provenance", "legend"]:
        assert f'id="{dom_id}"' in html, dom_id
    # Data file references
    assert "routes.json" in html or "geo.json" in html


def test_web_data_files_shape():
    routes = json.loads((ROOT / "web" / "routes.json").read_text())
    geo = json.loads((ROOT / "web" / "geo.json").read_text())
    cache = json.loads((ROOT / "web" / "geocode-cache.json").read_text())
    assert len(routes) == len(geo)
    for r in routes:
        assert {"id", "region", "route_name", "origin", "destination"} <= set(r)
    for g in geo:
        assert {"id", "origin", "destination",
                "origin_status", "destination_status"} <= set(g)
        for ep in ("origin", "destination"):
            if g[ep] is not None:
                assert {"lat", "lon"} <= set(g[ep])
                assert g[ep]["lat"] != 0 or g[ep]["lon"] != 0
            assert g[f"{ep}_status"] in {"geocoded", "city_estimate", "unknown"}
    for k, v in cache.items():
        assert v is None or {"lat", "lon"} <= set(v)


def test_web_serves_over_http():
    """Serve web/ with http.server; index and data files must return 200."""
    import functools
    import http.server
    import socketserver
    import threading
    import urllib.request

    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(ROOT / "web"))
    with socketserver.TCPServer(("127.0.0.1", 0), handler) as srv:
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            for path in ["/", "/routes.json", "/geo.json", "/geocode-cache.json"]:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}{path}", timeout=5) as resp:
                    assert resp.status == 200, path
                    body = resp.read()
                    assert len(body) > 2, path
        finally:
            srv.shutdown()
