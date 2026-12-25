#!/usr/bin/env python3
"""Validation + loading for the two hand-edited geocoding tables.

``web/overrides.json`` — manual per-terminal decisions. Each non-``_`` key is a
terminal string as it appears in route names; the value is one of:

    {"lat": 6.9, "lon": 122.0, "name": "...", "osm": "manual"}
        fixed coordinates, authoritative, never geocoded
    {"query": "Expanded Place Name, City", "authoritative": true, "why": "..."}
        expanded Nominatim query; resolves through web/geocode-cache.json.
        Applies only where the normal pipeline came up empty or coarse, unless
        the entry is marked authoritative (which then requires a "why").
    {"comment": "..."}  /  {"why": "..."}
        deliberately left unresolved — documents *why* nothing was guessed

``web/aliases.json`` — slang/abbreviation token dictionary. Keys are tokens (or
whole terminal strings); values are the expansion substituted before the cache
lookup. An empty expansion drops the token. Substitution happens on token
boundaries only, longest key first, one pass.

Both tables are validated before use: a malformed entry aborts the build with a
message naming the offending key, instead of silently degrading the map.

CLI:  python scripts/overrides.py --check [overrides.json] [aliases.json]
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OVERRIDES = ROOT / "web" / "overrides.json"
ALIASES = ROOT / "web" / "aliases.json"
REGION_OVERRIDES = ROOT / "web" / "region_overrides.json"

# Rough bounding box for the Philippines — coordinates outside it are a typo.
PH_LAT = (4.0, 21.5)
PH_LON = (116.0, 127.0)

COMMON_FIELDS = {"comment", "why"}
STRING_FIELDS = COMMON_FIELDS | {"name", "osm"}
FIXED_FIELDS = STRING_FIELDS | {"lat", "lon"}
QUERY_FIELDS = COMMON_FIELDS | {"query", "authoritative"}
UNRESOLVED_FIELDS = COMMON_FIELDS

MAX_ALIAS_LEN = 120
MIN_KEY_LEN = 2


class OverrideError(Exception):
    """Validation failure in web/overrides.json or web/aliases.json."""


def norm(t: str) -> str:
    """Normalize a terminal/query so table keys and cache keys agree."""
    return re.sub(r"\s+", " ", (t or "").upper()).strip(" ,.-")


def norm_token(t: str) -> str:
    """Normalize a table *key* without stripping punctuation.

    Alias tokens such as ``STA.`` or ``BRGY.`` carry meaning in their trailing
    dot, so they keep it.
    """
    return re.sub(r"\s+", " ", (t or "").upper()).strip()


def punctuation_free(key: str) -> str:
    """Index form that ignores punctuation: 'ZAPOTE (BACOOR)' == 'ZAPOTE, BACOOR'."""
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]+", " ", norm(key))).strip()


def _read_json(path: Path, what: str) -> dict:
    if not path.exists():
        return {}
    try:
        raw = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_no_duplicate_pairs,
        )
    except OverrideError:
        raise
    except json.JSONDecodeError as e:
        raise OverrideError(f"{what} is not valid JSON: {e}") from e
    if not isinstance(raw, dict):
        raise OverrideError(f"{what} must be a JSON object at top level")
    return raw


def _no_duplicate_pairs(pairs: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for k, v in pairs:
        if k in out:
            raise OverrideError(f"duplicate key {k!r} in table")
        out[k] = v
    return out


def _is_number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _check_strings(key: str, entry: dict, allowed: set[str], name: str) -> None:
    """Every optional text field that is present must be a non-empty string."""
    for f in allowed & STRING_FIELDS & set(entry):
        if not isinstance(entry[f], str) or not entry[f].strip():
            raise OverrideError(f"{name}[{key!r}]: {f!r} must be a non-empty string")


def _validate_override(key: str, raw: object, name: str) -> dict:
    """Validate one entry and return it with 'key' and 'kind' added."""
    if not isinstance(raw, dict):
        raise OverrideError(f"{name}[{key!r}]: value must be an object")
    entry = dict(raw)
    has_query = "query" in entry
    has_coords = "lat" in entry or "lon" in entry

    if has_query and has_coords:
        raise OverrideError(
            f"{name}[{key!r}]: use either \"query\" or \"lat\"/\"lon\", not both"
        )

    if has_coords:
        if "lat" not in entry or "lon" not in entry:
            raise OverrideError(
                f"{name}[{key!r}]: fixed coordinates need both \"lat\" and \"lon\""
            )
        allowed, kind = FIXED_FIELDS, "fixed"
    elif has_query:
        allowed, kind = QUERY_FIELDS, "query"
    else:
        allowed, kind = UNRESOLVED_FIELDS, "unresolved"

    unknown = set(entry) - allowed
    if unknown:
        raise OverrideError(
            f"{name}[{key!r}]: unexpected field(s) {sorted(unknown)} for a "
            f"{kind} entry (allowed: {sorted(allowed)})"
        )

    if kind == "unresolved":
        if not any(entry.get(f, "").strip() for f in COMMON_FIELDS):
            raise OverrideError(
                f"{name}[{key!r}]: empty entry — give \"lat\"/\"lon\", a \"query\", "
                f"or a \"comment\" explaining why it stays unresolved"
            )
    else:
        _check_strings(key, entry, allowed, name)

    if kind == "fixed":
        for f, (lo, hi), label in (("lat", PH_LAT, "latitude"),
                                   ("lon", PH_LON, "longitude")):
            v = entry[f]
            if not _is_number(v):
                raise OverrideError(f"{name}[{key!r}]: {label} must be a number, got {v!r}")
            if not lo <= float(v) <= hi:
                raise OverrideError(
                    f"{name}[{key!r}]: {label} {v} is outside the Philippines "
                    f"({lo}..{hi}) — refusing to plot it"
                )
    if kind == "query":
        q = entry["query"]
        if not isinstance(q, str) or len(q.strip()) < 3 or "\n" in q:
            raise OverrideError(
                f"{name}[{key!r}]: \"query\" must be a single-line string of 3+ chars"
            )

    if "authoritative" in entry:
        if kind != "query":
            raise OverrideError(
                f"{name}[{key!r}]: \"authoritative\" only applies to query entries"
            )
        if not isinstance(entry["authoritative"], bool):
            raise OverrideError(f"{name}[{key!r}]: \"authoritative\" must be true/false")
        if entry["authoritative"] and not str(entry.get("why", "")).strip():
            raise OverrideError(
                f"{name}[{key!r}]: an authoritative override must document \"why\" "
                f"(what the default resolution got wrong)"
            )

    entry["key"] = key
    entry["kind"] = kind
    return entry


def load_override_table(path: Path | str = OVERRIDES) -> dict[str, dict]:
    """Load and validate web/overrides.json. Returns {normalized key: entry}.

    Entry dicts carry the original ``key`` and derived ``kind`` (fixed / query /
    unresolved) alongside the authored fields, so callers can record provenance.
    A missing file is not an error; a malformed one raises OverrideError.
    """
    path = Path(path)
    label = str(path)
    raw = _read_json(path, label)
    table: dict[str, dict] = {}
    origin: dict[str, str] = {}       # normalized key -> original key
    punct: dict[str, dict] = {}       # punctuation-free key -> entry

    for key, value in raw.items():
        if key.startswith("_"):
            if not isinstance(value, str):
                raise OverrideError(
                    f"{label}[{key!r}]: comment keys must be strings"
                )
            continue
        if not isinstance(key, str) or not key.strip():
            raise OverrideError(f"{label}: keys must be non-empty strings")
        nk = norm(key)
        if len(nk) < MIN_KEY_LEN:
            raise OverrideError(
                f"{label}[{key!r}]: key is too short to be a terminal"
            )
        if nk in table:
            raise OverrideError(
                f"{label}[{key!r}]: duplicates {origin[nk]!r} once "
                f"normalized — keep one"
            )
        entry = _validate_override(key, value, label)
        table[nk] = entry
        origin[nk] = key
        pf = punctuation_free(key)
        prev = punct.get(pf)
        if prev is not None and {k: v for k, v in prev.items() if k not in {"key"}} != \
                {k: v for k, v in entry.items() if k not in {"key"}}:
            raise OverrideError(
                f"{label}[{key!r}] conflicts with {prev['key']!r}: both "
                f"normalize to {pf!r} but describe different places — keep one"
            )
        punct[pf] = entry
    return table



def load_region_override_table(path: Path | str = REGION_OVERRIDES) -> dict[str, dict[str, dict]]:
    """Load and validate web/region_overrides.json.

    Shape: {region_slug: {terminal: override-entry}}. Entries obey the same
    rules as web/overrides.json and take precedence for routes in that region.
    Returns {region_slug: {normalized terminal: entry}}.
    """
    path = Path(path)
    label = str(path)
    raw = _read_json(path, label)
    regions: dict[str, dict[str, dict]] = {}
    for region, values in raw.items():
        if region.startswith("_"):
            if not isinstance(values, str):
                raise OverrideError(f"{label}[{region!r}]: comment keys must be strings")
            continue
        if not isinstance(region, str) or not region.strip():
            raise OverrideError(f"{label}: region keys must be non-empty strings")
        if not isinstance(values, dict):
            raise OverrideError(f"{label}[{region!r}]: value must be an object")
        table: dict[str, dict] = {}
        origin: dict[str, str] = {}
        punct: dict[str, dict] = {}
        for key, value in values.items():
            if key.startswith("_"):
                if not isinstance(value, str):
                    raise OverrideError(f"{label}[{region!r}][{key!r}]: comment keys must be strings")
                continue
            if not isinstance(key, str) or not key.strip():
                raise OverrideError(f"{label}[{region!r}]: terminal keys must be non-empty strings")
            nk = norm(key)
            if len(nk) < MIN_KEY_LEN:
                raise OverrideError(f"{label}[{region!r}][{key!r}]: key is too short to be a terminal")
            if nk in table:
                raise OverrideError(
                    f"{label}[{region!r}][{key!r}]: duplicates {origin[nk]!r} once normalized — keep one"
                )
            entry = _validate_override(key, value, f"{label}[{region!r}]")
            table[nk] = entry
            origin[nk] = key
            pf = punctuation_free(key)
            prev = punct.get(pf)
            if prev is not None and {k: v for k, v in prev.items() if k not in {"key"}} != \
                    {k: v for k, v in entry.items() if k not in {"key"}}:
                raise OverrideError(
                    f"{label}[{region!r}][{key!r}] conflicts with {prev['key']!r}: both "
                    f"normalize to {pf!r} but describe different places — keep one"
                )
            punct[pf] = entry
        regions[region] = table
    return regions

def load_alias_table(path: Path | str = ALIASES) -> dict[str, str]:
    """Load and validate web/aliases.json. Returns {token (uppercased): expansion}.

    An empty expansion means "drop this token". Length of a key is checked after
    uppercasing/whitespace collapse; punctuation is kept (``STA.`` != ``STA``).
    """
    path = Path(path)
    label = str(path)
    raw = _read_json(path, label)
    table: dict[str, str] = {}
    for key, value in raw.items():
        if isinstance(key, str) and key.startswith("_"):
            if not isinstance(value, str):
                raise OverrideError(
                    f"{label}[{key!r}]: comment keys must be strings"
                )
            continue
        if not isinstance(key, str) or not key.strip():
            raise OverrideError(f"{label}: keys must be non-empty strings")
        tk = norm_token(key)
        if len(tk) < MIN_KEY_LEN:
            raise OverrideError(
                f"{label}[{key!r}]: token is too short to substitute safely"
            )
        if not isinstance(value, str):
            raise OverrideError(
                f"{label}[{key!r}]: expansion must be a string "
                f"(use \"\" to drop the token)"
            )
        expansion = re.sub(r"\s+", " ", value.upper()).strip()
        if len(expansion) > MAX_ALIAS_LEN or "\n" in expansion:
            raise OverrideError(
                f"{label}[{key!r}]: expansion must be one line, "
                f"<= {MAX_ALIAS_LEN} chars"
            )
        if expansion and re.search(r"(?<![A-Z0-9])" + re.escape(tk) + r"(?![A-Z0-9])",
                                   expansion):
            raise OverrideError(
                f"{label}[{key!r}]: expansion {expansion!r} contains the "
                f"token itself — that would never terminate"
            )
        if tk in table:
            raise OverrideError(
                f"{label}[{key!r}]: duplicate token once normalized"
            )
        table[tk] = expansion
    return table


def apply_aliases(term: str | None, aliases: dict[str, str]) -> str:
    """Expand slang/abbreviation tokens inside a terminal string.

    One pass, longest key first, on token boundaries only, so ``STA.`` rewrites
    "STA. MARIA" but never "STAR CITY". Empty expansions drop the token. The
    original case is preserved when nothing is substituted, so queries that do
    not use the dictionary keep their spelling (and cache key).
    """
    if not term:
        return ""
    text = re.sub(r"\s+", " ", term.strip())
    if aliases:
        pattern = "|".join(re.escape(k) for k in sorted(aliases, key=len, reverse=True))
        text, n = re.subn(
            r"(?<![A-Z0-9])(?:" + pattern + r")(?![A-Z0-9])",
            lambda m: aliases[m.group(0).upper()],
            text,
            flags=re.IGNORECASE,
        )
        if not n:
            return text
    return re.sub(r"\s+", " ", text).strip(" ,.-")


def report(overrides_path: Path | str = OVERRIDES,
           aliases_path: Path | str = ALIASES,
           region_overrides_path: Path | str = REGION_OVERRIDES) -> dict:
    """Validate all tables and return a summary dict (raises OverrideError)."""
    table = load_override_table(overrides_path)
    aliases = load_alias_table(aliases_path)
    region_table = load_region_override_table(region_overrides_path)
    kinds = Counter(e["kind"] for e in table.values())
    region_entries = [e for reg in region_table.values() for e in reg.values()]
    return {
        "overrides": len(table),
        "fixed": kinds["fixed"],
        "query": kinds["query"],
        "unresolved": kinds["unresolved"],
        "aliases": len(aliases),
        "region_overrides": len(region_entries),
        "region_count": len(region_table),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate the geocoding override tables.")
    ap.add_argument("--check", action="store_true",
                    help="validate and print counts (default action)")
    ap.add_argument("overrides_path", nargs="?", default=str(OVERRIDES))
    ap.add_argument("aliases_path", nargs="?", default=str(ALIASES))
    args = ap.parse_args(argv)
    try:
        s = report(args.overrides_path, args.aliases_path)
    except OverrideError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"{args.overrides_path}: {s['overrides']} overrides "
          f"({s['fixed']} fixed, {s['query']} query, {s['unresolved']} unresolved)")
    print(f"{args.aliases_path}: {s['aliases']} aliases")
    print(f"region overrides: {s['region_overrides']} entries across {s['region_count']} regions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
