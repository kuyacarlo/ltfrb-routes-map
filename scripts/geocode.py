#!/usr/bin/env python3
"""Geocode LTFRB route terminals via OpenStreetMap Nominatim.

Two passes:
  1. City pass — detect "<NAME> CITY" / known city names inside origin and
     destination strings; geocode each unique city once.
   2. Terminal pass — geocode unique origin/destination terminal strings that
      appear at least --min-count times and were not already resolved.

Results are cached in web/geocode-cache.json keyed by the normalized query
string, with provenance (matched OSM name, class, type, confidence) so the UI
can mark estimates.

Nominatim usage policy: max 1 req/s, identify with a User-Agent, no heavy
bulk geocoding. This script sleeps 1.1s between requests, retries transient
errors with backoff, and resumes from the cache.
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import overrides as ov  # noqa: E402  (validated override/alias tables)

ROOT = Path(__file__).resolve().parent.parent
ROUTES = ROOT / "web" / "routes.json"
CACHE = ROOT / "web" / "geocode-cache.json"
UA = "ltfrb-routes-map/1.0 (static route explorer; contact: local dev)"
NOMINATIM = "https://nominatim.openstreetmap.org/search"

STOPWORDS = {
    "VIA", "THRU", "THROUGH", "ETC", "AND", "THE", "OF", "BRGY", "BARANGAY",
    "PROPER", "CITY", "TOWN", "MUNICIPALITY", "PROVINCE", "NCR", "ROUTE",
    "TERMINAL", "STATION", "DEPOT", "PORT", "PIER", "MARKET", "PROPER",
}
BAD_TERMINAL = re.compile(
    r"^(ROUTE|PUJ|UVEX|UV|JE|BUS|VAN|COASTER|TRICYCLE|MULTI|INTRA|INTER|"
    r"NCR|N\.C\.R|P\.?H\.?|PHILIPPINES?|CONSOLIDATED|ENTITIES|COUNT|"
    r"APPROVED|DEVELOPMENTAL|MISSIONARY|NEW)\b",
    re.I,
)
# OSM classes/types that are trustworthy point matches for a place name.
HIGH_CONF_TYPES = {
    ("place", "city"), ("place", "town"), ("place", "village"),
    ("place", "municipality"), ("place", "suburb"), ("place", "neighbourhood"),
    ("boundary", "administrative"), ("aeroway", "aerodrome"),
    ("amenity", "bus_station"), ("amenity", "ferry_terminal"),
    ("public_transport", "station"), ("public_transport", "stop_position"),
}


def norm_query(q: str) -> str:
    """Normalize a query string so cache keys dedupe trivially."""
    return re.sub(r"\s+", " ", (q or "").strip().upper())


OVERRIDES = ROOT / "web" / "overrides.json"
ALIASES = ROOT / "web" / "aliases.json"


def expand_alias(q: str, table: dict | None = None, aliases: dict | None = None) -> str:
    """Translate slang/ambiguous terminals into a Nominatim query.

    Two tables, both validated by scripts/overrides.py:
      * web/overrides.json "query" entries (exact terminal match) — fixed lat/lon
        entries need no geocoding and are skipped here, build_geo.py applies them
        directly.
      * web/aliases.json token dictionary — expands abbreviations inside longer
        terminal strings ("STA. MARIA" -> "STA MARIA").

    Returns the expanded query (still suffixed with ", Philippines" by the
    caller) or the original string. An invalid table aborts instead of silently
    geocoding the raw slang.
    """
    try:
        if table is None:
            table = ov.load_override_table(OVERRIDES)
        if aliases is None:
            aliases = ov.load_alias_table(ALIASES)
    except ov.OverrideError as e:
        raise SystemExit(f"ERROR: {e}")
    entry = table.get(ov.norm(q))
    if entry and entry["kind"] == "query":
        return entry["query"]
    return ov.apply_aliases(q, aliases) or q


def load_cache() -> dict:
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    return {}


def save_cache(cache: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")


def _fetch(query: str) -> list:
    params = urllib.parse.urlencode(
        {"q": query, "format": "json", "limit": 1, "countrycodes": "ph"}
    )
    req = urllib.request.Request(
        f"{NOMINATIM}?{params}", headers={"User-Agent": UA}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def nominatim(query: str, retries: int = 3) -> dict | None:
    """One Nominatim lookup. Returns None on no-match or persistent error."""
    delay = 5
    for attempt in range(retries):
        try:
            data = _fetch(query)
            break
        except urllib.error.HTTPError as e:
            # 429 = rate limited, 5xx = transient; back off and retry
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                print(f"  ! HTTP {e.code} for {query!r}, retrying in {delay}s",
                      file=sys.stderr)
                time.sleep(delay)
                delay *= 2
                continue
            print(f"  ! HTTP {e.code} for {query!r}", file=sys.stderr)
            return None
        except Exception as e:  # noqa: BLE001
            if attempt < retries - 1:
                print(f"  ! error for {query!r}: {e}; retrying", file=sys.stderr)
                time.sleep(delay)
                delay *= 2
                continue
            print(f"  ! error for {query!r}: {e}", file=sys.stderr)
            return None
    else:
        return None
    if not data:
        return None
    top = data[0]
    cls, typ = top.get("class"), top.get("type")
    confidence = (
        "high" if (cls, typ) in HIGH_CONF_TYPES or (top.get("importance") or 0) >= 0.4
        else "low"
    )
    return {
        "lat": float(top["lat"]),
        "lon": float(top["lon"]),
        "display_name": top.get("display_name", ""),
        "osm_type": top.get("osm_type"),
        "osm_id": top.get("osm_id"),
        "class": cls,
        "type": typ,
        "importance": top.get("importance", 0),
        "confidence": confidence,
    }


def clean_terminal(t: str) -> str:
    t = (t or "").upper().strip()
    t = re.sub(r"\bROUTE\s*\d+[A-Z]?\b.*", "", t)
    t = re.sub(r"[.,;:()\[\]{}]", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -–—/")
    return t


def city_candidates(routes: list[dict]) -> list[str]:
    """Extract '<NAME> CITY' style candidates from route endpoints."""
    cands = {}
    for r in routes:
        for k in ("origin", "destination"):
            t = (r.get(k) or "").upper()
            for m in re.findall(r"([A-Z][A-Z'\. ]{2,30}?)\s+CITY\b", t):
                name = m.strip()
                if name and name not in STOPWORDS and not BAD_TERMINAL.match(name):
                    cands[name] = cands.get(name, 0) + 1
    return [k for k, _ in sorted(cands.items(), key=lambda kv: -kv[1])]


def terminal_candidates(routes: list[dict], min_count: int,
                        skip: set[str] | None = None) -> list[str]:
    counts = {}
    for r in routes:
        for k in ("origin", "destination"):
            t = clean_terminal(r.get(k))
            if len(t) < 4 or len(t) > 80:
                continue
            if BAD_TERMINAL.match(t):
                continue
            if skip and t in skip:
                continue  # an override entry says this terminal stays unresolved
            counts[t] = counts.get(t, 0) + 1
    return [k for k, v in sorted(counts.items(), key=lambda kv: -kv[1]) if v >= min_count]


def load_tables() -> tuple[dict, dict]:
    """Load + validate web/overrides.json and web/aliases.json (abort on error)."""
    try:
        return ov.load_override_table(OVERRIDES), ov.load_alias_table(ALIASES)
    except ov.OverrideError as e:
        raise SystemExit(f"ERROR: {e}")


def geocode_many(queries: list[str], cache: dict, label: str) -> int:
    # one validation pass per run, not per query
    table, aliases = load_tables()
    done = 0
    seen = set()
    for i, q in enumerate(queries):
        # Query-form overrides are cached under the expanded query's key so
        # build_geo.py's override lookup (by_key[norm(query)]) resolves.
        expanded = expand_alias(q, table, aliases)
        key = norm_query(expanded)
        if key in seen:
            continue
        seen.add(key)
        if key in cache:
            continue
        res = nominatim(expanded + ", Philippines")
        cache[key] = res  # may be None -> negative cache
        done += 1
        if done % 25 == 0:
            save_cache(cache)
            print(f"[{label}] {i+1}/{len(queries)} queried, {done} new")
        time.sleep(1.1)  # Nominatim: max 1 req/s
    save_cache(cache)
    return done


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-count", type=int, default=2)
    ap.add_argument("--city-only", action="store_true")
    ap.add_argument("--max-queries", type=int, default=0, help="0 = unlimited")
    ap.add_argument("--dry-run", action="store_true",
                    help="print candidate counts without geocoding")
    args = ap.parse_args()

    routes = json.loads(ROUTES.read_text(encoding="utf-8"))
    cache = load_cache()
    table, _aliases = load_tables()
    skip = {ov.norm(e["key"]) for e in table.values() if e["kind"] == "unresolved"}

    cities = city_candidates(routes)
    terms = [] if args.city_only else terminal_candidates(routes, args.min_count, skip=skip)
    if args.max_queries:
        terms = terms[: args.max_queries]
    print(f"city candidates: {len(cities)}; terminal candidates: {len(terms)}")
    if args.dry_run:
        print("dry run — sample cities:", cities[:10])
        print("dry run — sample terminals:", terms[:10])
        return

    geocode_many(cities, cache, "city")
    if args.city_only:
        print("city-only pass complete")
        return
    geocode_many(terms, cache, "terminal")
    print("done")


if __name__ == "__main__":
    main()
