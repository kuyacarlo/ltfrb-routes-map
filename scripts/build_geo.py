#!/usr/bin/env python3
"""Join routes.json with geocode-cache.json into web/geo.json.

For each route endpoint we resolve in this order:
  1. Exact terminal hit in the geocode cache (status "geocoded").
  2. Alias expansion (web/aliases.json) — slang/abbreviation tokens rewritten
     before the lookup, e.g. "STA. MARIA" -> "STA MARIA".
  3. City-level fallback: if the terminal string contains a cached "<X> CITY"
     or a cached city name, use that city's coordinates ("city_estimate").
  4. Manual override (web/overrides.json):
       - {"lat","lon"}          fixed coordinates, always win
       - {"query": "..."}       resolved via the cache under the expanded query;
                                applied only where the pipeline came up empty
                                ("unknown") or coarse ("city_estimate"), or when
                                the entry is marked "authoritative": true
       - {"comment": "..."}     deliberate veto — the endpoint stays unknown
     Overrides never silently replace a confident automatic match, and every
     applied override records its provenance on the point ({"override": {...}}).

A route gets a polyline only when BOTH endpoints resolve; we still emit the
endpoints individually so the UI can plot partial matches.

Cache entries are keyed by the normalized query used in geocode.py
(see scripts/geocode.norm_query). Entries may carry a "confidence" field:
"high" for trustworthy OSM place matches, "low" otherwise. Low-confidence
terminal matches are demoted to "city_estimate" so the UI doesn't present a
random POI as a precise endpoint.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import overrides as ov  # noqa: E402  (validated override/alias tables)

ROOT = Path(__file__).resolve().parent.parent
ROUTES = ROOT / "web" / "routes.json"
CACHE = ROOT / "web" / "geocode-cache.json"
OVERRIDES = ROOT / "web" / "overrides.json"
ALIASES = ROOT / "web" / "aliases.json"
REGION_OVERRIDES = ROOT / "web" / "region_overrides.json"
OUT = ROOT / "web" / "geo.json"

OVERRIDE_SOURCE = "web/overrides.json"
REGION_OVERRIDE_SOURCE = "web/region_overrides.json"
ALIAS_SOURCE = "web/aliases.json"


def norm(t: str) -> str:
    return ov.norm(t)


def index_overrides(table: dict) -> dict:
    """Index validated entries by every lookup form of each key.

    Punctuation-insensitive variants are indexed too, so "STA CRUZ" matches a
    "STA. CRUZ" entry and vice versa.
    """
    out = {}
    for entry in table.values():
        key = entry["key"]
        out[norm(key)] = entry
        out.setdefault(norm(key.replace(".", "")), entry)
        out.setdefault(ov.punctuation_free(key), entry)
    return out


def load_overrides(path: Path | str | None = None) -> dict:
    """Validated override table indexed by every lookup form of each key."""
    return index_overrides(ov.load_override_table(path or OVERRIDES))


def load_aliases(path: Path | str | None = None) -> dict:
    return ov.load_alias_table(path or ALIASES)


def load_region_overrides(path: Path | str | None = None) -> dict:
    return ov.load_region_override_table(path or REGION_OVERRIDES)


def status_of(v: dict) -> str:
    return "geocoded" if v.get("confidence", "high") == "high" else "city_estimate"


def point_of(v: dict, label: str) -> dict:
    return {
        "lat": v["lat"], "lon": v["lon"],
        "name": v.get("display_name", label),
        "osm": f'{v.get("osm_type")}/{v.get("osm_id")}',
        "confidence": v.get("confidence", "high"),
    }


def resolve_endpoint(term: str, by_key: dict, cities: list, overrides: dict,
                     aliases: dict, counters: dict | None = None):
    """Full endpoint resolution including the manual override table.

    Returns (point | None, status). Mutates ``counters`` (if given) with
    applied/skipped/vetoed override tallies for the run summary.
    """
    p, status = resolve_base_with_aliases(term, by_key, cities, aliases)
    entry = None
    if term:
        entry = overrides.get(norm(term))
        if entry is None:
            entry = overrides.get(ov.punctuation_free(term))
    if entry is None:
        return p, status

    kind = entry["kind"]
    if kind == "unresolved":
        # A human wrote down that this terminal must not be guessed.
        if counters is not None:
            counters["vetoed"] += 1
        return None, "unknown"

    if kind == "fixed":
        if counters is not None:
            counters["applied"] += 1
        return {
            "lat": entry["lat"], "lon": entry["lon"],
            "name": entry.get("name", term),
            "osm": entry.get("osm", "manual"),
            "confidence": "high",
            "manual": True,
            "override": _provenance(entry),
        }, "geocoded"

    # kind == "query"
    v = by_key.get(norm(entry["query"]))
    authoritative = bool(entry.get("authoritative"))
    if not v:
        if counters is not None:
            counters["pending"] += 1
        return p, status
    if not authoritative and status == "geocoded":
        # the automatic match is already confident — leave it alone
        if counters is not None:
            counters["skipped"] += 1
        return p, status
    if counters is not None:
        counters["applied"] += 1
    out = point_of(v, norm(entry["query"]))
    out["manual"] = True
    out["override"] = _provenance(entry)
    return out, status_of(v)


def _provenance(entry: dict) -> dict:
    prov = {"source": entry.get("_source", OVERRIDE_SOURCE), "key": entry["key"], "kind": entry["kind"]}
    if entry.get("why"):
        prov["why"] = entry["why"]
    if entry.get("authoritative"):
        prov["authoritative"] = True
    return prov


def resolve_base_with_aliases(term, by_key, cities, aliases):
    """resolve_base() with the alias table passed in (no disk access)."""
    t = norm(term)
    if not t:
        return None, "unknown"
    v = by_key.get(t)
    if v:
        return point_of(v, t), status_of(v)
    expanded = ov.apply_aliases(term, aliases)
    ek = norm(expanded)
    if ek and ek != t and ek in by_key:
        v = by_key[ek]
        p = point_of(v, t)
        p["alias"] = {"source": ALIAS_SOURCE, "from": term, "to": expanded}
        return p, status_of(v)
    return _city_fallback(t, by_key, cities)


def _city_fallback(t: str, by_key: dict, cities: list):
    m = re.search(r"([A-Z][A-Z'\. ]{2,40}?)\s+CITY\b", t)
    if m:
        ck = norm(m.group(1) + " CITY")
        if ck in by_key:
            return point_of(by_key[ck], t), "city_estimate"
    for cname, lat, lon, ot, oi in cities:
        if not (cname.endswith(" CITY") or len(cname) >= 7):
            continue
        bare = cname[:-5] if cname.endswith(" CITY") else cname
        if re.search(r"\b" + re.escape(bare) + r"\b", t):
            return {"lat": lat, "lon": lon, "name": cname,
                    "osm": f"{ot}/{oi}", "confidence": "high"}, "city_estimate"
    return None, "unknown"


def main() -> None:
    routes = json.loads(ROUTES.read_text(encoding="utf-8"))
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    # index cache by normalized key (same normalization as geocode.py)
    by_key = {}
    cities = []  # (name, lat, lon, osm) for fallback search
    for k, v in cache.items():
        if not v:
            continue
        nk = norm(k)
        by_key[nk] = v
        # Only real settlements/admin boundaries belong in city fallback.
        # A cached POI whose key merely ends in " CITY" (e.g. "SM CITY",
        # "DANAO CITY" ferry terminal) must not become a fallback centroid.
        cls, typ = v.get("class"), v.get("type")
        is_place = cls == "place" and typ in {"city", "town", "municipality"}
        is_admin = cls == "boundary" and typ == "administrative"
        if (is_place or is_admin) and (k.upper().endswith(" CITY") or len(nk) >= 7):
            cities.append((nk, v["lat"], v["lon"], v.get("osm_type"), v.get("osm_id")))
    # longest-name-first for substring matching
    cities.sort(key=lambda c: -len(c[0]))

    overrides = load_overrides()
    aliases = load_aliases()
    region_overrides = load_region_overrides()

    existing_geo = {}
    if OUT.exists():
        for g in json.loads(OUT.read_text(encoding="utf-8")):
            existing_geo[g["id"]] = g

    out = []
    stats = {"geocoded": 0, "city_estimate": 0, "unknown": 0}
    oc = {"applied": 0, "skipped": 0, "vetoed": 0, "pending": 0}
    both = 0
    for r in routes:
        # Preserve pre-resolved GTFS rows (e.g., sakayph/gtfs LTFRB_PUB) whose
        # exact stop coordinates are already authoritative and not in Nominatim cache.
        if r.get("route_status") == "gtfs_pub_bus" and r["id"] in existing_geo:
            rec = existing_geo[r["id"]]
            stats[rec["origin_status"]] += 1
            stats[rec["destination_status"]] += 1
            if rec.get("origin") and rec.get("destination"):
                both += 1
            out.append(rec)
            continue
        route_overrides = overrides
        regional = region_overrides.get(r.get("region"), {})
        if regional:
            route_overrides = dict(overrides)
            regional_pfs = {ov.punctuation_free(e["key"]) for e in regional.values()}
            for k in [k for k in route_overrides if ov.punctuation_free(k) in regional_pfs]:
                del route_overrides[k]
            for k, e in index_overrides(regional).items():
                tagged = dict(e)
                tagged["_source"] = REGION_OVERRIDE_SOURCE
                route_overrides[k] = tagged
        o, os_ = resolve_endpoint(r.get("origin"), by_key, cities, route_overrides, aliases, oc)
        d, ds = resolve_endpoint(r.get("destination"), by_key, cities, route_overrides, aliases, oc)
        stats[os_] += 1
        stats[ds] += 1
        if o and d:
            both += 1
        out.append({
            "id": r["id"],
            "origin": o, "origin_status": os_,
            "destination": d, "destination_status": ds,
        })
    OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT} — endpoints: {stats}, routes with both ends: {both}")
    print(f"overrides from {OVERRIDE_SOURCE}: applied={oc['applied']} "
          f"skipped(confident auto-match)={oc['skipped']} "
          f"vetoed={oc['vetoed']} "
          f"pending(expanded query not geocoded yet)={oc['pending']}")


if __name__ == "__main__":
    try:
        main()
    except ov.OverrideError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        raise SystemExit(2)
