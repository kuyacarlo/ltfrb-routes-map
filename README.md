# LTFRB Route Explorer

An interactive map + searchable browser for **LTFRB (Land Transportation
Franchising and Regulatory Board, Philippines)** public-utility-vehicle
routes, built on top of the archived `pub-routes` ETL pipeline.

## Public outputs

| Surface | URL |
|---|---|
| Live map | <https://ltfrb.kuyacarlo.dev> |
| Hugging Face Space | <https://huggingface.co/spaces/kuyacarlo/ltfrb-routes-map> |
| Dataset (GeoJSON + Parquet) | <https://huggingface.co/datasets/kuyacarlo/ltfrb-routes-map> |
| Source repository | <https://forge.kuyacarlo.dev/kuyacarlo/ltfrb-routes-map> |

**Data honesty note:** the source PDFs contain route *names* and regulatory
status only — no coordinates, no stop lists, no fares. This site plots endpoints
geocoded from route-name text via OpenStreetMap Nominatim plus validated manual
overrides. Anything that could not be geocoded is shown as *unknown*; city-level
matches are marked *city est.* Lines are drawn from OSRM road geometry where
available (2,184 routes), otherwise as straight segments in the UI; the published
dataset omits lines where no OSRM geometry exists rather than fabricating them.

## What is here

| Path | Contents |
|---|---|
| `01.py`, `02.py`, `03.py` | Original ETL: HTML → `out.jsonl` → PDFs → `output/Region/*/*.csv` |
| `Regions/` | Source PDFs (git-ignored; re-download via pipeline) |
| `output/` | Parsed CSVs (git-ignored; regenerate via `03.py`) |
| `scripts/consolidate.py` | CSVs → `web/routes.json` (deduped, terminals split) |
| `scripts/geocode.py` | Nominatim geocoder with on-disk cache → `web/geocode-cache.json` |
| `scripts/overrides.py` | validates `web/overrides.json` + `web/aliases.json` (`--check`) |
| `scripts/build_geo.py` | routes + cache → `web/geo.json` (per-endpoint status) |
| `scripts/route_geometry.py` | OSRM driving geometry → `web/geometry.json` |
| `scripts/export_hf_dataset.py` | snapshot → `dist/hf/data/{routes.geojson,endpoints.geojson,routes.parquet}` |
| `scripts/compress_web_data.py` | stage `web/` with gzipped `.json.gz` siblings for static hosts |
| `scripts/publish_hf_dataset.py` | stage + publish + verify the HF dataset |
| `scripts/publish_hf_space.py` | stage + publish + verify the static HF Space |
| `scripts/verify_public.py` | live checks for dataset, live map, and Space |
| `scripts/deploy_map.sh`, `wrangler.toml` | deploy `dist/web` to Cloudflare Workers Static Assets |
| `web/index.html` | Static Leaflet map + filterable route list (no build step) |
| `web/overrides.json`, `web/region_overrides.json`, `web/aliases.json` | Global and region-scoped manual terminal overrides + alias dictionary |
| `web/routes.json`, `web/geo.json`, `web/geocode-cache.json`, `web/geometry.json` | Committed generated data |
| `docs/hf-dataset-card.md`, `docs/hf-space-card.md` | Cards used by the publish scripts |

## Viewing the map locally

`web/index.html` is fully static. Serve the `web/` directory with any static
server and open `index.html`:

```sh
cd web && python3 -m http.server 8000
# → http://localhost:8000
```

The page prefers gzipped `*.json.gz` siblings and falls back to plain JSON when
they are absent. Production staging writes them to `dist/web/` and the Space.

Leaflet and OSM tiles are loaded from public CDNs — an internet connection is
required for the basemap.

## Data lineage & refresh

1. **Source**: <https://ltfrb.gov.ph/routes-with-consolidated-entities/> —
   Cloudflare-protected. You must save the page HTML manually
   (Ctrl+S → "Webpage, Complete") into
   `ingest/List of Routes with or without Consolidated Entities _ LTFRB.html`,
   then:
   ```sh
   uv run 01.py   # parses tables → out.jsonl (Google Drive links)
   uv run 02.py   # downloads PDFs into Regions/<Region>/
   uv run 03.py   # parses PDFs → output/<Region>/*.csv
   ```
2. **Consolidate**: `uv run python scripts/consolidate.py`
3. **Geocode** (optional refresh; cache makes it incremental):
   ```sh
   uv run python scripts/geocode.py --city-only   # ~146 city queries
   uv run python scripts/geocode.py --min-count 3 # terminal queries (~15 min)
   ```
4. **Build geo layer**: `uv run python scripts/build_geo.py`
   - Resolution order per endpoint: exact cache hit → alias expansion
     (`web/aliases.json`) → city fallback → manual override
     (`web/overrides.json`). Overrides only fill unknown/coarse endpoints unless
     marked `"authoritative": true` with a `"why"`.
   - Validate tables: `uv run python scripts/overrides.py --check`
     (`make check-overrides`).
5. **Road geometry** (optional, ~15 min at polite rate):
   `uv run python scripts/route_geometry.py` — OSRM driving geometry per route
   → `web/geometry.json`; failures are negative-cached as `[]`.
6. **Stamp freshness**: `uv run python scripts/build_meta.py` → `web/data-meta.json`.
7. Commit the updated `web/*.json` files.

Or run the whole chain: `make refresh`.

## Publishing and deploying

```sh
make hf-dataset          # build dist/hf/data/{routes.geojson,endpoints.geojson,routes.parquet}
make hf-publish-dataset  # create/update + verify kuyacarlo/ltfrb-routes-map dataset
make publish-hf-space    # create/update + verify the static Space
make deploy-map          # stage dist/web (adds .json.gz) and deploy Cloudflare Worker
make verify-public       # check dataset, live map, and Space against web/data-meta.json
```

- **HF auth**: `hf auth login` (or `HF_TOKEN`); the publish scripts call the `hf` CLI.
- **Cloudflare**: `scripts/deploy_map.sh` uses wrangler's default OAuth profile
  (or `CLOUDFLARE_API_TOKEN`) with the magallanes account; override
  `CLOUDFLARE_ACCOUNT_ID` if needed.
- `make deploy-map` binds custom domain `ltfrb.kuyacarlo.dev` from `wrangler.toml`.
- The dataset bundle is ~26 MB; the Space serves gzipped JSON (~4.1 MB initial
  transfer) instead of the 17.2 MB `geometry.json`.

## Known gaps

- **Geocoding coverage is partial.** 7,146 endpoints are `geocoded`, 1,069 are
  `city_estimate`, and 4,789 are `unknown`. Slang terminals are handled via
  `web/overrides.json`; ambiguous terminals that mean different places in
  different regions are handled by `web/region_overrides.json`; PDF spelling
  noise via `web/aliases.json`. Endpoints were audited against PSGC 3Q 2026
  boundaries (`faeldon/philippines-json-maps`): 2,470 routes now have both
  endpoints and 2,184 have OSRM geometry. Some route-level points remain
  deliberately unresolved instead of keeping a wrong province match.
- **Endpoint parsing is heuristic.** Names such as `ROUTE 1 BUTUAN INTRA-CITY`
  or multi-stop chains can produce imperfect origin/destination text.
- **Ambiguous bare names** (`STA MARIA`, `SAN ISIDRO`, …) may resolve to the
  wrong province; manual overrides fix verified cases and retain provenance.
- **Three routes have empty negative-cached OSRM geometry.** The UI falls back
  to a straight segment; the dataset publishes `geometry: null`.
- **Licensing is mixed.** Repository code is MIT. LTFRB route metadata is
  government-published; geocoded coordinates and OSRM geometry are derived from
  OpenStreetMap, © OpenStreetMap contributors, under ODbL 1.0. See the dataset
  card for attribution requirements.
- **Staleness.** Source data is a snapshot of the LTFRB PDFs as downloaded;
  routes change. `web/data-meta.json` carries `last_updated` + source provenance.

## Development

```sh
uv sync
uv run pytest -q
```
