"""Tests for the manual override table + alias dictionary (scripts/overrides.py).

Covers three things:
  1. Table validation — a bad edit to web/overrides.json or web/aliases.json fails
     loudly instead of silently degrading the map.
  2. Alias dictionary — slang/abbreviation tokens are expanded before the cache
     lookup, but only on token boundaries.
  3. Override scope — an override only replaces a resolution that is empty
     ("unknown"), coarse ("city_estimate") or explicitly marked authoritative,
     and every applied override carries provenance in geo.json.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod          # so build_geo's `import overrides` shares this module
    spec.loader.exec_module(mod)
    return mod


overrides = _load("overrides")
build_geo = _load("build_geo")

ROUTE_STUB = {
    "id": 1, "region": "r", "region_label": "R", "transpo_type": "PUJ",
    "route_name": "X", "route_status": "s", "route_status_label": "S",
    "source_file": "f.csv",
}

HIGH = {"lat": 1.0, "lon": 2.0, "display_name": "X", "osm_type": "N",
        "osm_id": 1, "confidence": "high"}
LOW = {"lat": 1.0, "lon": 2.0, "display_name": "X", "osm_type": "N",
       "osm_id": 1, "confidence": "low"}


def _write(tmpdir: Path, name: str, obj) -> Path:
    p = tmpdir / "web" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj))
    return p


# --------------------------------------------------------------------------
# 1. Override table validation
# --------------------------------------------------------------------------

def test_load_override_table_classifies_entry_kinds(tmp_path):
    p = _write(tmp_path, "overrides.json", {
        "_comment": "keys starting with _ are comments",
        "ZCPM": {"query": "Zamboanga City Public Market", "why": "slang"},
        "IBT": {"lat": 6.9, "lon": 122.0, "name": "Integrated Bus Terminal"},
        "MKT": {"comment": "too ambiguous; left unresolved on purpose"},
    })
    table = overrides.load_override_table(p)
    assert table["ZCPM"]["kind"] == "query"
    assert table["IBT"]["kind"] == "fixed"
    assert table["MKT"]["kind"] == "unresolved"
    # original key kept for provenance in geo.json
    assert table["ZCPM"]["key"] == "ZCPM"
    assert "_comment" not in " ".join(table)  # comments are not entries


def test_fixed_override_requires_both_lat_and_lon(tmp_path):
    p = _write(tmp_path, "overrides.json", {"ZCPM": {"lat": 6.9}})
    with pytest.raises(overrides.OverrideError) as e:
        overrides.load_override_table(p)
    assert "ZCPM" in str(e.value)
    assert "lon" in str(e.value)


def test_fixed_override_coords_must_be_in_the_philippines(tmp_path):
    p = _write(tmp_path, "overrides.json", {"ZCPM": {"lat": 51.5, "lon": -0.12}})
    with pytest.raises(overrides.OverrideError) as e:
        overrides.load_override_table(p)
    assert "ZCPM" in str(e.value)
    assert "Philippines" in str(e.value)


def test_fixed_override_rejects_non_numeric_and_bool_coords(tmp_path):
    for bad in [{"lat": "6.9", "lon": 122.0}, {"lat": True, "lon": 122.0},
                {"lat": 6.9, "lon": None}]:
        p = _write(tmp_path, "overrides.json", {"ZCPM": bad})
        with pytest.raises(overrides.OverrideError):
            overrides.load_override_table(p)


def test_query_override_rejects_empty_or_whitespace_query(tmp_path):
    for bad in ["", "   ", 7]:
        p = _write(tmp_path, "overrides.json", {"FTI": {"query": bad}})
        with pytest.raises(overrides.OverrideError) as e:
            overrides.load_override_table(p)
        assert "FTI" in str(e.value)


def test_override_rejects_unknown_fields_and_mixed_forms(tmp_path):
    p = _write(tmp_path, "overrides.json", {"FTI": {"query": "FTI Complex", "url": "x"}})
    with pytest.raises(overrides.OverrideError) as e:
        overrides.load_override_table(p)
    assert "url" in str(e.value)
    # fixed coordinates and an expanded query at the same time is ambiguous
    p = _write(tmp_path, "overrides.json",
               {"FTI": {"query": "FTI Complex", "lat": 14.6, "lon": 121.0}})
    with pytest.raises(overrides.OverrideError):
        overrides.load_override_table(p)


def test_override_rejects_empty_entry(tmp_path):
    p = _write(tmp_path, "overrides.json", {"FTI": {}})
    with pytest.raises(overrides.OverrideError) as e:
        overrides.load_override_table(p)
    assert "FTI" in str(e.value)


def test_authoritative_override_requires_documented_reason(tmp_path):
    p = _write(tmp_path, "overrides.json",
               {"STA CRUZ": {"query": "Santa Cruz, Manila", "authoritative": True}})
    with pytest.raises(overrides.OverrideError) as e:
        overrides.load_override_table(p)
    assert "STA CRUZ" in str(e.value)
    assert "why" in str(e.value)
    # with a reason it validates
    p = _write(tmp_path, "overrides.json", {"STA CRUZ": {
        "query": "Santa Cruz, Manila", "authoritative": True,
        "why": "unqualified query matches Santa Cruz, Laguna"}})
    table = overrides.load_override_table(p)
    assert table["STA CRUZ"]["authoritative"] is True


def test_duplicate_keys_after_normalization_are_rejected(tmp_path):
    p = tmp_path / "web" / "overrides.json"
    p.parent.mkdir(parents=True)
    p.write_text('{"FTI": {"query": "FTI Complex"}, "fti": {"query": "FTI Complex2"}}')
    with pytest.raises(overrides.OverrideError) as e:
        overrides.load_override_table(p)
    assert "FTI" in str(e.value)


def test_punctuation_variants_with_conflicting_values_are_rejected(tmp_path):
    p = _write(tmp_path, "overrides.json", {
        "PASIG(TP)": {"query": "Pasig City, Metro Manila"},
        "PASIG (TP)": {"query": "Pasig, Rizal"},
    })
    with pytest.raises(overrides.OverrideError) as e:
        overrides.load_override_table(p)
    assert "PASIG" in str(e.value)


def test_punctuation_variants_with_same_value_are_allowed(tmp_path):
    p = _write(tmp_path, "overrides.json", {
        "PASIG(TP)": {"query": "Pasig City, Metro Manila"},
        "PASIG (TP)": {"query": "Pasig City, Metro Manila"},
    })
    table = overrides.load_override_table(p)
    assert table[overrides.norm("PASIG (TP)")]["kind"] == "query"


def test_comment_keys_must_be_strings_and_are_ignored(tmp_path):
    p = _write(tmp_path, "overrides.json", {"_note": 42})
    with pytest.raises(overrides.OverrideError):
        overrides.load_override_table(p)


def test_invalid_json_and_missing_file(tmp_path):
    p = tmp_path / "web" / "overrides.json"
    p.parent.mkdir(parents=True)
    p.write_text("{not json")
    with pytest.raises(overrides.OverrideError):
        overrides.load_override_table(p)
    # absent files are fine — build_geo tolerates a repo without overrides
    assert overrides.load_override_table(tmp_path / "nope.json") == {}
    assert overrides.load_alias_table(tmp_path / "nope.json") == {}


def test_too_short_key_rejected(tmp_path):
    p = _write(tmp_path, "overrides.json", {"X": {"query": "Somewhere"}})
    with pytest.raises(overrides.OverrideError):
        overrides.load_override_table(p)


# --------------------------------------------------------------------------
# 2. Alias dictionary
# --------------------------------------------------------------------------

def test_load_alias_table_validates_values_and_duplicates(tmp_path):
    p = _write(tmp_path, "aliases.json", {
        "_comment": "token -> expansion; empty expansion drops the token",
        "STA.": "STA",
        "BRGY.": "",
    })
    table = overrides.load_alias_table(p)
    assert table["STA."] == "STA"
    assert table["BRGY."] == ""

    bad = _write(tmp_path, "bad1.json", {"STA.": 5})
    with pytest.raises(overrides.OverrideError):
        overrides.load_alias_table(bad)
    bad = _write(tmp_path, "bad2.json", {"STA": "STA"})  # self-referential
    with pytest.raises(overrides.OverrideError):
        overrides.load_alias_table(bad)
    bad = _write(tmp_path, "bad3.json", {"": "X"})
    with pytest.raises(overrides.OverrideError):
        overrides.load_alias_table(bad)


def test_apply_aliases_only_on_token_boundaries(tmp_path):
    aliases = {"STA.": "STA", "BRGY.": "", "PTO": "PUERTO"}
    assert overrides.apply_aliases("STA. MARIA", aliases) == "STA MARIA"
    assert overrides.apply_aliases("BRGY. TAWANG", aliases) == "TAWANG"
    assert overrides.apply_aliases("PTO PRINCESA CITY", aliases) == "PUERTO PRINCESA CITY"
    # must not rewrite inside words
    assert overrides.apply_aliases("STAR CITY", aliases) == "STAR CITY"
    assert overrides.apply_aliases("REPTOWN", aliases) == "REPTOWN"
    assert overrides.apply_aliases("", aliases) == ""
    assert overrides.apply_aliases(None, aliases) == ""


def test_apply_aliases_prefers_longest_key_and_collapses_whitespace():
    aliases = {"G.M.A.": "GMA NETWORK CENTER", "G.M.A": "OTHER"}
    assert overrides.apply_aliases("G.M.A. EDSA", aliases) == "GMA NETWORK CENTER EDSA"
    assert overrides.apply_aliases("  TUBLAY   PROPER ", {"PROPER": ""}) == "TUBLAY"


# --------------------------------------------------------------------------
# 3. Scope + provenance, end to end through build_geo
# --------------------------------------------------------------------------

def _run_geo(tmp_path, routes, cache, override_table=None, alias_table=None,
             region_table=None):
    (tmp_path / "web").mkdir(exist_ok=True)
    (tmp_path / "web" / "routes.json").write_text(json.dumps(routes))
    (tmp_path / "web" / "geocode-cache.json").write_text(json.dumps(cache))
    ov = (_write(tmp_path, "overrides.json", override_table)
          if override_table is not None else tmp_path / "web" / "absent-overrides.json")
    al = (_write(tmp_path, "aliases.json", alias_table)
          if alias_table is not None else tmp_path / "web" / "absent-aliases.json")
    reg = (_write(tmp_path, "region_overrides.json", region_table)
           if region_table is not None else tmp_path / "web" / "absent-region-overrides.json")
    orig = (build_geo.ROUTES, build_geo.CACHE, build_geo.OUT,
            build_geo.OVERRIDES, build_geo.ALIASES, build_geo.REGION_OVERRIDES)
    build_geo.ROUTES = tmp_path / "web" / "routes.json"
    build_geo.CACHE = tmp_path / "web" / "geocode-cache.json"
    build_geo.OUT = tmp_path / "web" / "geo.json"
    build_geo.OVERRIDES = ov
    build_geo.ALIASES = al
    build_geo.REGION_OVERRIDES = reg
    try:
        build_geo.main()
        return json.loads(build_geo.OUT.read_text())
    finally:
        (build_geo.ROUTES, build_geo.CACHE, build_geo.OUT,
         build_geo.OVERRIDES, build_geo.ALIASES, build_geo.REGION_OVERRIDES) = orig


def test_query_override_fills_an_unknown_endpoint_with_provenance(tmp_path):
    # the expanded query is what geocode.py cached, so that is the cache key
    res = _run_geo(tmp_path, [dict(ROUTE_STUB, origin="ZCPM", destination="TUBLAY")],
                   {"ZAMBOANGA CITY PUBLIC MARKET": HIGH, "TUBLAY": HIGH},
                   {"ZCPM": {"query": "Zamboanga City Public Market", "why": "slang"}})
    origin = res[0]["origin"]
    assert res[0]["origin_status"] == "geocoded"
    assert origin["manual"] is True
    prov = origin["override"]
    assert prov["source"] == "web/overrides.json"
    assert prov["key"] == "ZCPM"
    assert prov["kind"] == "query"
    assert prov["why"] == "slang"
    assert res[0]["destination"].get("override") is None


def test_override_is_skipped_when_the_cache_match_is_already_confident(tmp_path):
    """An override must not clobber a good resolution unless it says so."""
    res = _run_geo(
        tmp_path, [dict(ROUTE_STUB, origin="CUBAO", destination="TUBLAY")],
        {"CUBAO": dict(HIGH, lat=14.62, lon=121.05, display_name="Cubao, Quezon City"),
         "TUBLAY": HIGH,
         "CUBAO ARANETA": dict(HIGH, lat=14.63, lon=121.06, display_name="Cubao, QC (override)")},
        {"CUBAO": {"query": "Cubao Araneta"}})
    assert res[0]["origin"]["lat"] == 14.62          # cache result kept
    assert res[0]["origin"].get("manual") is None    # and not flagged manual


def test_authoritative_override_replaces_a_confident_but_wrong_cache_match(tmp_path):
    res = _run_geo(
        tmp_path, [dict(ROUTE_STUB, origin="STA CRUZ", destination="TUBLAY")],
        {"STA CRUZ": dict(HIGH, lat=14.28, lon=121.41, display_name="Santa Cruz, Laguna"),
         "STA CRUZ MANILA": dict(HIGH, lat=14.60, lon=120.98,
                                 display_name="Santa Cruz, Manila"),
         "TUBLAY": HIGH},
        {"STA CRUZ": {"query": "STA CRUZ MANILA", "authoritative": True,
                      "why": "bare match resolves to Santa Cruz, Laguna"}})
    origin = res[0]["origin"]
    assert origin["lat"] == 14.60
    assert origin["manual"] is True
    assert origin["override"]["authoritative"] is True
    assert origin["override"]["why"].startswith("bare match resolves to")


def test_override_replaces_a_low_confidence_city_estimate(tmp_path):
    res = _run_geo(
        tmp_path, [dict(ROUTE_STUB, origin="ZAPOTE (BACOOR)", destination="TUBLAY")],
        {"ZAPOTE (BACOOR)": LOW, "ZAPOTE BACOOR": dict(HIGH, lat=14.44, lon=120.97),
         "TUBLAY": HIGH},
        {"ZAPOTE (BACOOR)": {"query": "ZAPOTE BACOOR"}})
    assert res[0]["origin"]["lat"] == 14.44
    assert res[0]["origin_status"] == "geocoded"
    assert res[0]["origin"]["manual"] is True


def test_fixed_coordinate_override_wins_and_is_flagged(tmp_path):
    res = _run_geo(
        tmp_path, [dict(ROUTE_STUB, origin="IBT", destination="TUBLAY")],
        {"IBT": dict(HIGH, lat=1.0, lon=1.0), "TUBLAY": HIGH},
        {"IBT": {"lat": 6.91, "lon": 122.08, "name": "Integrated Bus Terminal"}})
    origin = res[0]["origin"]
    assert (origin["lat"], origin["lon"]) == (6.91, 122.08)
    assert origin["manual"] is True
    assert origin["override"]["kind"] == "fixed"
    assert origin["osm"] == "manual"


def test_region_override_table_validates_and_groups(tmp_path):
    p = _write(tmp_path, "region_overrides.json", {
        "_comment": "region scoped",
        "region_1_ilocos_region": {
            "SAN FERNANDO": {"lat": 16.615874, "lon": 120.3170019,
                             "name": "San Fernando, La Union", "osm": "relation/14873723",
                             "why": "Region I route terminal"},
        },
    })
    table = overrides.load_region_override_table(p)
    assert set(table) == {"region_1_ilocos_region"}
    entry = table["region_1_ilocos_region"]["SAN FERNANDO"]
    assert entry["kind"] == "fixed" and entry["osm"] == "relation/14873723"


def test_region_override_bad_entry_fails_loudly(tmp_path):
    p = _write(tmp_path, "region_overrides.json", {
        "region_1_ilocos_region": {"SAN FERNANDO": {"lat": 16.6}},
    })
    with pytest.raises(overrides.OverrideError) as e:
        overrides.load_region_override_table(p)
    assert "SAN FERNANDO" in str(e.value)


def test_region_override_beats_global_and_global_still_works(tmp_path):
    routes = [
        dict(ROUTE_STUB, id=1, region="region_1_ilocos_region",
             origin="SAN FERNANDO", destination="TUBLAY"),
        dict(ROUTE_STUB, id=2, region="region_3_central_luzon",
             origin="SAN FERNANDO", destination="TUBLAY"),
    ]
    cache = {
        "SAN FERNANDO": dict(HIGH, lat=15.03, lon=120.69,
                             display_name="San Fernando, Pampanga"),
        "TUBLAY": HIGH,
    }
    region_table = {"region_1_ilocos_region": {
        "SAN FERNANDO": {"lat": 16.615874, "lon": 120.3170019,
                         "name": "San Fernando, La Union", "osm": "relation/14873723",
                         "why": "Region I route terminal"},
    }}
    res = _run_geo(tmp_path, routes, cache, region_table=region_table)
    assert res[0]["origin"]["lat"] == 16.615874
    assert res[0]["origin"]["override"]["source"] == "web/region_overrides.json"
    assert res[1]["origin"]["lat"] == 15.03
    assert res[1]["origin"].get("override") is None


def test_unresolved_override_entry_vetoes_a_guess(tmp_path):
    """A comment-only entry is a human decision to leave the endpoint unknown."""
    res = _run_geo(
        tmp_path, [dict(ROUTE_STUB, origin="MKT", destination="TUBLAY")],
        {"MKT": dict(HIGH, lat=14.5, lon=121.0), "TUBLAY": HIGH},
        {"MKT": {"comment": "too ambiguous — many public markets"}})
    assert res[0]["origin"] is None
    assert res[0]["origin_status"] == "unknown"



def test_alias_dictionary_expands_slang_before_the_cache_lookup(tmp_path):
    res = _run_geo(
        tmp_path, [dict(ROUTE_STUB, origin="STA. MARIA", destination="BRGY. TAWANG")],
        {"STA MARIA": dict(HIGH, lat=14.82, lon=120.96, display_name="Santa Maria, Bulacan"),
         "TAWANG": dict(HIGH, lat=16.45, lon=120.60, display_name="Tawang, La Trinidad"),
         "TUBLAY": HIGH},
        {}, {"STA.": "STA", "BRGY.": ""})
    origin, dest = res[0]["origin"], res[0]["destination"]
    assert res[0]["origin_status"] == "geocoded"
    assert origin["lat"] == 14.82
    assert origin["alias"]["from"] == "STA. MARIA"
    assert origin["alias"]["to"] == "STA MARIA"
    assert origin["alias"]["source"] == "web/aliases.json"
    assert res[0]["destination_status"] == "geocoded"
    assert dest["alias"]["to"] == "TAWANG"


def test_alias_does_not_override_an_exact_cache_hit(tmp_path):
    res = _run_geo(
        tmp_path, [dict(ROUTE_STUB, origin="STA. MARIA", destination="TUBLAY")],
        {"STA. MARIA": dict(HIGH, lat=9.9, lon=9.9, display_name="Exact"),
         "STA MARIA": dict(HIGH, lat=14.82, lon=120.96, display_name="Aliased"),
         "TUBLAY": HIGH},
        {}, {"STA.": "STA"})
    assert res[0]["origin"]["lat"] == 9.9
    assert res[0]["origin"].get("alias") is None


def test_invalid_override_table_aborts_the_build(tmp_path):
    """A bad override edit must fail loudly, not silently degrade geo.json."""
    with pytest.raises(overrides.OverrideError):
        _run_geo(tmp_path, [dict(ROUTE_STUB, origin="ZCPM", destination="TUBLAY")],
                 {"TUBLAY": HIGH},
                 {"ZCPM": {"lat": 6.9}})  # missing lon


def test_cli_check_reports_counts_and_exit_codes(tmp_path, capsys):
    ov = _write(tmp_path, "overrides.json",
                {"ZCPM": {"query": "Zamboanga City Public Market"},
                 "IBT": {"lat": 6.9, "lon": 122.0}, "MKT": {"comment": "ambiguous"}})
    al = _write(tmp_path, "aliases.json", {"STA.": "STA"})
    rc = overrides.main(["--check", str(ov), str(al)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "3 overrides" in out and "1 aliases" in out
    bad = _write(tmp_path, "bad.json", {"ZCPM": {"lat": 6.9}})
    assert overrides.main(["--check", str(bad)]) == 1


def test_repo_override_and_alias_tables_are_valid():
    """The committed web/overrides.json + web/aliases.json must pass validation."""
    table = overrides.load_override_table(ROOT / "web" / "overrides.json")
    aliases = overrides.load_alias_table(ROOT / "web" / "aliases.json")
    assert len(table) > 0
    assert len(aliases) > 0
    # slang terminals called out in POST-MVP.md are covered somewhere
    for term in ("ZCPM", "IBT", "WMSU"):
        covered = overrides.norm(term) in table or any(
            overrides.apply_aliases(term, aliases) != term for _ in [0])
        assert covered, term


# --------------------------------------------------------------------------
# 4. geocode.py uses the same validated tables
# --------------------------------------------------------------------------

geocode = _load("geocode")


def _geocode_tables(tmp_path, monkeypatch, overrides_obj, aliases_obj):
    ov_path = _write(tmp_path, "geocode-overrides.json", overrides_obj)
    al_path = _write(tmp_path, "geocode-aliases.json", aliases_obj)
    monkeypatch.setattr(geocode, "OVERRIDES", ov_path)
    monkeypatch.setattr(geocode, "ALIASES", al_path)


def test_expand_alias_uses_override_query_then_alias_dictionary(tmp_path, monkeypatch):
    _geocode_tables(tmp_path, monkeypatch,
                    {"ZCPM": {"query": "Zamboanga City Public Market", "why": "slang"},
                     "IBT": {"lat": 6.9, "lon": 122.0}},
                    {"STA.": "STA", "BRGY.": ""})
    assert geocode.expand_alias("ZCPM") == "Zamboanga City Public Market"
    assert geocode.expand_alias("STA. MARIA") == "STA MARIA"
    assert geocode.expand_alias("BRGY. TAWANG") == "TAWANG"
    # fixed-coordinate entries are not geocoded at all
    assert geocode.expand_alias("IBT") == "IBT"
    assert geocode.expand_alias("TUBLAY") == "TUBLAY"


def test_expand_alias_aborts_on_an_invalid_table(tmp_path, monkeypatch):
    _geocode_tables(tmp_path, monkeypatch, {"ZCPM": {"lat": 6.9}}, {})
    with pytest.raises(SystemExit):
        geocode.expand_alias("ZCPM")


def test_geocode_many_caches_the_alias_expanded_query(tmp_path, monkeypatch):
    """'STA. MARIA' and 'STA MARIA' must be one single Nominatim request."""
    _geocode_tables(tmp_path, monkeypatch, {}, {"STA.": "STA"})
    calls = []
    monkeypatch.setattr(geocode, "nominatim",
                        lambda q, retries=3: calls.append(q) or HIGH)
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)
    monkeypatch.setattr(geocode, "CACHE", tmp_path / "cache.json")
    cache = {}
    geocode.geocode_many(["STA. MARIA", "STA MARIA"], cache, "test")
    assert calls == ["STA MARIA, Philippines"]
    assert list(cache) == ["STA MARIA"]


def test_unresolved_override_entry_is_not_even_queried(tmp_path, monkeypatch):
    """A deliberate 'leave unresolved' entry must not cost a Nominatim call."""
    _geocode_tables(tmp_path, monkeypatch, {"MKT": {"comment": "too ambiguous"}}, {})
    calls = []
    monkeypatch.setattr(geocode, "nominatim",
                        lambda q, retries=3: calls.append(q) or HIGH)
    monkeypatch.setattr(geocode.time, "sleep", lambda s: None)
    web = tmp_path / "main-web"
    web.mkdir()
    (web / "routes.json").write_text(json.dumps([
        {"origin": "MKT", "destination": "TUBLAY"},
        {"origin": "MKT", "destination": "TUBLAY"},
        {"origin": "MKT", "destination": "TUBLAY"},
    ]))
    monkeypatch.setattr(geocode, "ROUTES", web / "routes.json")
    monkeypatch.setattr(geocode, "CACHE", web / "geocode-cache.json")
    monkeypatch.setattr(sys, "argv", ["geocode.py", "--min-count", "3"])
    geocode.main()
    assert calls == ["TUBLAY, Philippines"]



def test_region_override_shadows_global_across_punctuation(tmp_path):
    """Region-scoped entry wins even when global uses a different punctuation form."""
    routes = [dict(ROUTE_STUB, id=1, region="region_4b_mimaropa",
                   origin="STA. CRUZ", destination="TUBLAY")]
    cache = {
        "STA CRUZ MANILA": HIGH,
        "TUBLAY": HIGH,
    }
    res = _run_geo(
        tmp_path, routes, cache,
        override_table={"STA. CRUZ": {"query": "STA CRUZ MANILA",
                                      "authoritative": True, "why": "global NCR"}},
        region_table={"region_4b_mimaropa": {
            "STA CRUZ": {"comment": "Marinduque routes: target Santa Cruz, Marinduque; leave unresolved"},
        }},
    )
    assert res[0]["origin_status"] == "unknown"
    assert res[0]["origin"] is None
