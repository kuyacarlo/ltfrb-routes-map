# LTFRB Route Explorer — Post-MVP Roadmap

## Current state

Static Leaflet map + filterable list of 6,502 LTFRB public-utility-vehicle routes parsed from source PDFs. The map is live at <https://ltfrb.kuyacarlo.dev> and mirrored as a static Hugging Face Space; the snapshot is published as a dataset with GeoJSON + Parquet at <https://huggingface.co/datasets/kuyacarlo/ltfrb-routes-map>. No backend, no build step.

## Already complete

- Full ETL pipeline: HTML scrape → PDF download → CSV parse → consolidate → geocode → geo layer.
- Interactive map with route list, filters (region, type, status, map status), text search, marker clusters, GeoJSON export, provenance panel, and mobile responsive rules.
- Incremental geocoder with on-disk cache and manual override/alias tables validated by `scripts/overrides.py --check`; region-scoped overrides prevent ambiguous terminals (`BAGUIO PLAZA`, `SAN FERNANDO`, `LIBERTAD`, `SM ...`) from resolving to the wrong region. Endpoint audit uses PSGC 3Q 2026 boundaries.
- Road geometry: 2,184 routes have OSRM road geometry; the UI falls back to straight segments where absent, while the dataset publishes `null` geometry.
- Freshness metadata (`web/data-meta.json`), gzipped JSON staging for static hosts, and `make refresh`.
- Public distribution: HF dataset (GeoJSON + Parquet + ODbL card), live Cloudflare Worker, static HF Space, and `make verify-public`.
- 113 Python tests covering the parser, consolidation, geocoding, global/region-scoped overrides, dataset export/publish staging, Space staging, compression, and public verifier.

## Roadmap

### P1 — next

- **Route search by terminal** — "trips from X to Y" using parsed endpoints, with region-aware matching; currently text search only.
- **Mobile UX pass** — bottom-sheet route details and touch-friendly filters.
- **Accessibility** — full keyboard route list navigation, map marker alternatives, colorblind-safe status palette audit.
- **CI for generated data** — extend GitHub Actions to validate the exported dataset schema (`routes.geojson`, `endpoints.geojson`, `routes.parquet` counts) on every commit; current CI runs parser tests, compile check, consolidation and geo smoke tests.

### P2 — later

- **Parser quality** — reduce noisy endpoints (`ROUTE n ...`, multi-stop chains, `AND VICE VERSA`) before geocoding; add parse-confidence flags.
- **Geocoding accuracy** — region-bbox/viewbox bias, resolve the remaining pending override queries, and track coverage trends in `data-meta.json`.
- **Historical route tracking** — diff consecutive LTFRB snapshots to show route changes/closures over time.
- **GTFS-style export** — emit a routes feed usable by OSRM/OpenTripPlanner workflows.
- **PWA/offline** — cache tiles and route data for field use with poor connectivity.

## Non-goals

- **No real-time tracking** — static route registry; no GPS feeds, ETAs, or GTFS-RT.
- **No booking/payment** — purely informational.
- **No backend service** — static files + scheduled publish scripts only.
- **No turn-by-turn navigation** — endpoint-to-endpoint estimates, not official alignments.
