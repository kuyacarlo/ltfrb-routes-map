#!/usr/bin/env python3
"""Write web/data-meta.json — provenance + freshness stamp for the UI.

Run as the last step of a data refresh. Stamps last_updated from the newest
mtime of the generated web artifacts and lists the source LTFRB PDF CSVs the
data was consolidated from.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
OUT = WEB / "data-meta.json"
ARTIFACTS = ["routes.json", "geo.json", "geometry.json", "geocode-cache.json"]


def main() -> None:
    routes = json.loads((WEB / "routes.json").read_text(encoding="utf-8"))
    sources = sorted({r.get("source_file", "?") for r in routes})
    mtimes = [
        (WEB / a).stat().st_mtime for a in ARTIFACTS if (WEB / a).exists()
    ]
    last = max(mtimes) if mtimes else datetime.now(timezone.utc).timestamp()
    meta = {
        "last_updated": datetime.fromtimestamp(last, timezone.utc).isoformat(),
        "route_count": len(routes),
        "source_files": sources,
        "pipeline": {
            "routes": "scripts/consolidate.py (output/**/*.csv → routes.json)",
            "geocode": "scripts/geocode.py (OSM Nominatim + web/overrides.json)",
            "geo": "scripts/build_geo.py (routes + cache + overrides → geo.json)",
            "geometry": "scripts/route_geometry.py (OSRM → geometry.json)",
        },
    }
    OUT.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT} — {meta['route_count']} routes, {len(sources)} source files")


if __name__ == "__main__":
    main()
