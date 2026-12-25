"""Unit tests for geocode.py pure functions — no network access."""
import importlib.util
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
spec = importlib.util.spec_from_file_location(
    "geocode", Path(__file__).resolve().parents[1] / "scripts" / "geocode.py"
)
geocode = importlib.util.module_from_spec(spec)
spec.loader.exec_module(geocode)


def test_norm_query_dedupes_case_and_whitespace():
    assert geocode.norm_query("  baguio   city ") == "BAGUIO CITY"
    assert geocode.norm_query("Baguio City") == "BAGUIO CITY"
    assert geocode.norm_query("A  -  B") == "A - B"


def test_clean_terminal_strips_route_prefix_and_punctuation():
    # "ROUTE 12 ..." prefix is stripped entirely (it is a route number, not a place)
    assert geocode.clean_terminal("ROUTE 12 BAGUIO CITY - TUBLAY VIA CAPONGA") == ""
    # route numbers embedded mid-string truncate the remainder too
    assert geocode.clean_terminal("BAGUIO CITY ROUTE 12 - TUBLAY") == "BAGUIO CITY"
    assert geocode.clean_terminal("Mabalacat, Pampanga.") == "MABALACAT PAMPANGA"
    assert geocode.clean_terminal("") == ""
    assert geocode.clean_terminal(None) == ""


def test_bad_terminal_rejects_meta_strings():
    for s in ["ROUTE 1", "PUJ ROUTES", "CONSOLIDATED ENTITIES", "APPROVED LPTRP", "NCR"]:
        assert geocode.BAD_TERMINAL.match(s), s
    for s in ["BAGUIO CITY", "TUBLAY", "NAGA"]:
        assert not geocode.BAD_TERMINAL.match(s), s


def test_city_candidates_extracts_city_names():
    routes = [
        {"origin": "BAGUIO CITY PROPER", "destination": "TUBLAY VIA CAPONGA"},
        {"origin": "NAGA CITY", "destination": "LEGAZPI CITY"},
        {"origin": "VIA ROUTE 1", "destination": "X"},
    ]
    cities = geocode.city_candidates(routes)
    assert "BAGUIO" in cities
    assert "NAGA" in cities
    assert "LEGAZPI" in cities
    # 'VIA ROUTE 1' has no CITY suffix -> not a candidate
    assert all("VIA" not in c for c in cities)


def test_terminal_candidates_ranks_by_frequency_and_filters():
    routes = [
        {"origin": "BAGUIO CITY", "destination": "TUBLAY"},
        {"origin": "BAGUIO CITY", "destination": "LA TRINIDAD"},
        {"origin": "ROUTE 5", "destination": "TUBLAY"},  # BAD_TERMINAL filtered
        {"origin": "X", "destination": "Y"},            # too short filtered
    ]
    terms = geocode.terminal_candidates(routes, min_count=2)
    assert terms[0] == "BAGUIO CITY"
    assert "TUBLAY" in terms
    assert all(not t.startswith("ROUTE") for t in terms)
    assert all(len(t) >= 4 for t in terms)


def test_terminal_candidates_respects_min_count():
    routes = [{"origin": "BAGUIO CITY", "destination": "TUBLAY"}]
    assert geocode.terminal_candidates(routes, min_count=2) == []
    assert geocode.terminal_candidates(routes, min_count=1) != []


def test_geocode_many_dedupes_before_cache_lookup(monkeypatch):
    """Same normalized query appearing twice must hit the API at most once."""
    calls = []

    def fake_nominatim(q, retries=3):
        calls.append(q)
        return {"lat": 1.0, "lon": 2.0, "display_name": q}

    monkeypatch.setattr(geocode, "nominatim", fake_nominatim)
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)
    # geocode_many() persists via save_cache() → module CACHE; redirect to tmp
    # so the test cannot clobber the real web/geocode-cache.json.
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        monkeypatch.setattr(geocode, "CACHE", Path(td) / "geocode-cache.json")
        cache = {}
        queries = ["Baguio City", "  BAGUIO   CITY  ", "Baguio City"]
        geocode.geocode_many(queries, cache, "test")
    assert len(calls) == 1
    assert calls[0].endswith(", Philippines")


def test_geocode_many_skips_cached_queries(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        geocode, "nominatim",
        lambda q, retries=3: calls.append(q) or {"lat": 0, "lon": 0})
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)
    # geocode_many() saves through module CACHE — redirect so the test never
    # writes to the committed web/geocode-cache.json.
    monkeypatch.setattr(geocode, "CACHE", tmp_path / "geocode-cache.json")
    cache = {"BAGUIO CITY": {"lat": 16.4, "lon": 120.6}}
    geocode.geocode_many(["Baguio City", "Tublay"], cache, "test")
    assert calls == ["Tublay, Philippines"]
    assert set(json.loads((tmp_path / "geocode-cache.json").read_text())) == {
        "BAGUIO CITY", "TUBLAY"}


def test_geocode_many_negative_caches_misses(monkeypatch, tmp_path):
    """A query with no Nominatim match is stored as None, not retried later."""
    calls = []
    monkeypatch.setattr(
        geocode, "nominatim",
        lambda q, retries=3: calls.append(q) or None)
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)
    monkeypatch.setattr(geocode, "CACHE", tmp_path / "geocode-cache.json")
    cache = {}
    geocode.geocode_many(["NOWHERE XYZ"], cache, "test")
    geocode.geocode_many(["NOWHERE XYZ"], cache, "test")
    assert calls == ["NOWHERE XYZ, Philippines"]
    assert cache["NOWHERE XYZ"] is None



def _http_error(code):
    return geocode.urllib.error.HTTPError(
        "http://x", code, "err", {}, None)


def test_nominatim_retries_on_429_with_backoff(monkeypatch):
    attempts = []

    def fake_fetch(q):
        attempts.append(q)
        if len(attempts) < 3:
            raise _http_error(429)
        return [{"lat": "1.0", "lon": "2.0", "display_name": "X",
                 "class": "place", "type": "city", "importance": 0.9}]

    sleeps = []
    monkeypatch.setattr(geocode, "_fetch", fake_fetch)
    monkeypatch.setattr(geocode.time, "sleep", lambda s: sleeps.append(s))
    res = geocode.nominatim("BAGUIO CITY")
    assert len(attempts) == 3
    assert sleeps == [5, 10]  # exponential backoff
    assert res["confidence"] == "high"


def test_nominatim_gives_up_after_retries(monkeypatch):
    monkeypatch.setattr(
        geocode, "_fetch",
        lambda q: (_ for _ in ()).throw(_http_error(503)))
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)
    assert geocode.nominatim("X", retries=3) is None


def test_nominatim_non_retryable_http_error_returns_none(monkeypatch):
    monkeypatch.setattr(
        geocode, "_fetch",
        lambda q: (_ for _ in ()).throw(_http_error(404)))
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)
    assert geocode.nominatim("X", retries=3) is None


def test_nominatim_network_error_retried(monkeypatch):
    attempts = []

    def fake_fetch(q):
        attempts.append(q)
        if len(attempts) == 1:
            raise geocode.urllib.error.URLError("conn reset")
        return [{"lat": "3.0", "lon": "4.0", "display_name": "Y",
                 "class": "amenity", "type": "fuel",
                 "importance": 0.01}]

    monkeypatch.setattr(geocode, "_fetch", fake_fetch)
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)
    res = geocode.nominatim("SOMEWHERE")
    assert len(attempts) == 2
    assert res["confidence"] == "low"  # low importance, non-place class


def test_nominatim_confidence_high_for_place_city(monkeypatch):
    monkeypatch.setattr(geocode, "_fetch", lambda q: [
        {"lat": "16.4", "lon": "120.6", "display_name": "Baguio",
         "class": "place", "type": "city", "importance": 0.3}])
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)
    assert geocode.nominatim("BAGUIO CITY")["confidence"] == "high"


def test_nominatim_confidence_high_for_importance(monkeypatch):
    monkeypatch.setattr(geocode, "_fetch", lambda q: [
        {"lat": "1", "lon": "2", "display_name": "X",
         "class": "shop", "type": "mall", "importance": 0.55}])
    assert geocode.nominatim("X")["confidence"] == "high"


def test_nominatim_empty_result_returns_none(monkeypatch):
    monkeypatch.setattr(geocode, "_fetch", lambda q: [])
    assert geocode.nominatim("NOTHING") is None


def test_fetch_builds_philippines_query(monkeypatch):
    """_fetch must scope to PH and identify with the project User-Agent."""
    captured = {}

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"[]"

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["ua"] = req.headers.get("User-agent")
        return FakeResp()

    monkeypatch.setattr(geocode.urllib.request, "urlopen", fake_urlopen)
    assert geocode._fetch("BAGUIO CITY") == []
    assert "countrycodes=ph" in captured["url"]
    assert "BAGUIO+CITY" in captured["url"] or "BAGUIO%20CITY" in captured["url"]
    assert "ltfrb" in captured["ua"].lower()


def test_dry_run_prints_candidates_and_skips_network(capsys, monkeypatch, tmp_path):
    """--dry-run must not call Nominatim at all."""
    web = tmp_path / "web"
    web.mkdir()
    (web / "routes.json").write_text(json.dumps([
        {"id": 0, "region": "r", "region_label": "R", "transpo_type": "PUJ",
         "route_name": "BAGUIO CITY - TUBLAY", "origin": "BAGUIO CITY",
         "destination": "TUBLAY", "via": None, "route_status": "s",
         "route_status_label": "S", "is_consolidated": False,
         "above_60pct": False, "source_file": "f.csv"},
    ]))
    (web / "geocode-cache.json").write_text("{}")
    monkeypatch.setattr(geocode, "ROUTES", web / "routes.json")
    monkeypatch.setattr(geocode, "CACHE", web / "geocode-cache.json")
    monkeypatch.setattr(
        sys, "argv",
        ["geocode.py", "--dry-run", "--min-count", "1"])
    geocode.main()
    out = capsys.readouterr().out
    assert "dry run" in out
    assert "BAGUIO CITY" in out
    # no cache entries created
    assert json.loads((web / "geocode-cache.json").read_text()) == {}
