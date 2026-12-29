#!/usr/bin/env python3
"""Consolidate the per-PDF CSVs in output/ into a single routes.json.

Run 03.py first to (re)generate the CSVs from the PDF files in Regions/.
"""
import csv
import glob
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web" / "routes.json"
GEO_OUT = ROOT / "web" / "geocode-cache.json"

STATUS_LABELS = {
    "approved_lptrp": "With Approved LPTRP",
    "no_lptrp": "No LPTRP",
    "approved_mucep_rrp_irip": "With Approved MUCEP RRP/IRIP",
    "no_mucep_rrp_irip": "No MUCEP RRP/IRIP",
    "new_developmental_missionary_route": "New / Developmental / Missionary",
    None: "Unknown",
}

REGION_LABELS = {
    "ncr": "NCR (National Capital Region)",
    "cordillera": "Cordillera Administrative Region",
    "caraga": "Caraga",
    "central_office": "Central Office (LTFRB HQ)",
}


def region_label(slug: str) -> str:
    if slug in REGION_LABELS:
        return REGION_LABELS[slug]
    # e.g. region_1_ilocos_region -> Region 1 (Ilocos Region)
    m = re.match(r"region_(\d+[a-z]?)_(.+)", slug)
    if m:
        name = m.group(2).replace("_", " ").title().replace("Calabarzon", "CALABARZON").replace("Mimaropa", "MIMAROPA").replace("Soccsksargen", "SOCCSKSARGEN")
        return f"Region {m.group(1).upper()} ({name})"
    # e.g. bicol -> Bicol Region; mimicropa stays as-is
    pretty = slug.replace("_", " ").title()
    if not pretty.endswith("Region"):
        pretty += " Region"
    return pretty


def parse_terminals(route_name: str):
    """Split 'A - B VIA C' style names into origin / destination / via text.

    Returns (origin, destination, via) — each may be None. Purely textual;
    no coordinates are invented here.
    """
    name = (route_name or "").strip()
    if not name:
        return None, None, None
    # Truncate at bookkeeping suffixes like "& V.V." handled by caller later.
    via = None
    via_match = re.split(r"\bVIA\b|\bTHRU\b|\bTHROUGH\b", name, maxsplit=1, flags=re.I)
    if len(via_match) == 2:
        head, via = via_match[0].strip(), via_match[1].strip()
    else:
        head = name
    # Strip terminal "VV"/"V.V."/"& VV"/"ROUND TRIP" bookkeeping suffixes.
    # Loop because suffixes can stack ("ROUND TRIP VV", "& VV, ROUND TRIP").
    prev = None
    while prev != head:
        prev = head
        head = re.sub(r"(?:\s*(?:,|&|\bAND\b)?\s*(?:ROUND[\s-]*)?TRIP|ROUND[\s-]*TRIP)\s*$", "", head, flags=re.I).strip()
        head = re.sub(
            r"(?:\s*(?:,|&|\bAND\b)\s*)?(?:ROUND\s*)?V\.?V\.?(?:\s*[-–—]\s*\d+)?\s*$",
            "", head, flags=re.I).strip()
        head = head.rstrip(" ,&-").strip()
    head = re.split(r"\bETC\.?\b", head, maxsplit=1, flags=re.I)[0].strip()
    # Split origin/destination on dash separators. Prefer spaced dashes, then
    # unspaced single dashes between word chars, then commas.
    parts = re.split(r"\s+[-–—]\s+", head, maxsplit=1)
    if len(parts) != 2:
        parts = re.split(r"(?<=[A-Z0-9])\s*[-–—]\s*(?=[A-Z0-9])", head, maxsplit=1)
    if len(parts) != 2:
        parts = re.split(r"\s*,\s*", head, maxsplit=1)
    if len(parts) == 2:
        o, d = parts[0].strip(" ,"), parts[1].strip(" ,")
        # Reject degenerate splits that just echo the whole name
        if o and d and o.upper() != head.upper():
            return o, d, via
    return head or None, None, via


def clean_route_name(name: str) -> str:
    """Normalize PDF-wrapped route names: collapse newlines/whitespace runs
    into single spaces, fix PDF mojibake, and trim stray wrap artifacts."""
    t = re.sub(r"\s+", " ", (name or "")).strip()
    t = t.replace("\uff64", "Ñ")
    # De-hyphenate words split across PDF lines ("SAN ISI-\ndRO" → keep as-is;
    # only collapse obvious wrap artifacts: space before punctuation).
    t = re.sub(r"\s+([,.;:])", r"\1", t)
    return t


def main() -> None:
    routes = []
    seen = set()
    dropped = {"skipped": 0, "noise": 0, "dup": 0}
    cleaned_names = 0
    for path in sorted(glob.glob(str(ROOT / "output") + "/**/*.csv", recursive=True)):
        region_dir = Path(path).parent.name
        source_file = Path(path).name
        for row in csv.DictReader(open(path, newline="", encoding="utf-8")):
            raw_name = (row.get("route_name") or "")
            route_name = clean_route_name(raw_name)
            if route_name != raw_name.strip():
                cleaned_names += 1
            if (
                not route_name
                or route_name.lower() in {"count", "route name", "none", "null", "nan"}
                or route_name.lower().startswith("below 60%")
                or route_name.lower().startswith("60% and above")
            ):
                dropped["skipped"] += 1
                continue
            # Post-parse noise: non-name rows that slipped through (digits,
            # stray fragments under 4 chars).
            if not re.search(r"[A-Za-z]", route_name) or len(route_name) < 4:
                dropped["noise"] += 1
                continue
            # Prefer the region derived from the source folder name; it keeps
            # the region number that get_region_name() strips (e.g. "region_1").
            region_slug = re.sub(
                r"[^a-z0-9]+", "_", region_dir.lower()
            ).strip("_").removesuffix("_routes")
            key = (region_slug, route_name.upper())
            if key in seen:
                dropped["dup"] += 1
                continue
            seen.add(key)
            origin, dest, via = parse_terminals(route_name)
            routes.append(
                {
                    "id": len(routes),
                    "region": region_slug,
                    "region_label": region_label(region_slug),
                    "transpo_type": row.get("transpo_type") or "",
                    "route_name": route_name,
                    "origin": origin,
                    "destination": dest,
                    "via": via,
                    "route_status": row.get("route_status") or "",
                    "route_status_label": STATUS_LABELS.get(row.get("route_status"), "Unknown"),
                    "is_consolidated": (row.get("is_consolidated") or "").lower() == "true",
                    "above_60pct": (row.get("is_above_consolidation_threshold") or "").lower()
                    == "true",
                    "source_file": source_file,
                }
            )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(routes, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(routes)} routes to {OUT}")
    print(f"cleanup: {cleaned_names} names whitespace-normalized; "
          f"skipped={dropped['skipped']} noise={dropped['noise']} dup={dropped['dup']}")

    # Terminal geocoding candidates: origin/destination/via fragments that
    # look like place names. Deduplicated and frequency-ranked upstream.
    print(f"Unique routes: {len({(r['region'], r['route_name'].upper()) for r in routes})}")


if __name__ == "__main__":
    main()
