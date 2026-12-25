---
license: other
language:
- en
- tl
pretty_name: LTFRB Public Utility Vehicle Routes (Philippines)
tags:
- philippines
- ltfrb
- public-transit
- transportation
- geospatial
- geojson
- parquet
- openstreetmap
size_categories:
- 1K<n<10K
configs:
- config_name: default
  data_files:
  - split: train
    path: data/routes.parquet
---

# LTFRB Public Utility Vehicle Routes (Philippines)

A snapshot of public-utility-vehicle route records published by the Philippine **Land Transportation Franchising and Regulatory Board (LTFRB)**, with resolved terminal coordinates and estimated road geometry for map use.

**This dataset is a convenience mirror, not an official LTFRB publication.** LTFRB publishes route names and regulatory status only. It does not publish stop lists, fares, schedules, or official route alignments. Endpoint coordinates and road geometry here are derived estimates, not official LTFRB data.

## Snapshot

- **Last updated:** {{last_updated}}
- **Routes:** {{route_count}}
- **Source files:** 4 LTFRB regional route-list PDFs
- **Regions covered:** 17
- **Routes with both endpoints resolved:** {{routes_both_endpoints}}
- **Routes with OSRM road geometry:** {{route_lines}}
- **Resolved endpoint points:** {{endpoint_features}}
- **Endpoint status:** {{endpoints_geocoded}} `geocoded`, {{endpoints_city_estimate}} `city_estimate`, {{endpoints_unknown}} `unknown`

## Files

| File | Description |
|---|---|
| `data/routes.parquet` | One row per route, flattened for analysis and the dataset viewer |
| `data/routes.geojson` | One Feature per route. `LineString` geometry where OSRM geometry exists; `null` geometry otherwise. Straight-line fallbacks are never published. |
| `data/endpoints.geojson` | One `Point` Feature per resolved origin or destination, with status, confidence, OSM id, and override/alias provenance |

## Endpoint status

| Status | Meaning |
|---|---|
| `geocoded` | Matched to an OpenStreetMap feature via Nominatim or a validated manual override |
| `city_estimate` | Matched only at city level, or demoted because the match was low confidence. Treat as a centroid, not a terminal. |
| `unknown` | No safe coordinate match. The endpoint is omitted from `endpoints.geojson` and its columns are null in Parquet. |

`routes.geojson` has `geometry_source: "osrm"` only when geometry comes from OSRM. A route with no geometry has `geometry: null`, `has_geometry: false`, and `geometry_source: null`.

## Parquet schema

| Column | Type | Description |
|---|---|---|
| `route_id` | int64 | Stable id within this snapshot |
| `route_name` | string | LTFRB route name as printed |
| `region` | string | Region slug |
| `region_label` | string | Human-readable region |
| `transpo_type` | string | `PUJ` or `UVX` |
| `route_status` | string | LTFRB regulatory status code |
| `route_status_label` | string | Human-readable status |
| `is_consolidated` | bool | Consolidated-entity flag from source |
| `above_60pct` | bool | Consolidation threshold flag from source |
| `origin` | string | Parsed origin text |
| `destination` | string | Parsed destination text |
| `via` | string | Parsed via text, if present |
| `source_file` | string | Source PDF category |
| `origin_status` | string | Endpoint resolution status |
| `destination_status` | string | Endpoint resolution status |
| `origin_resolved_name` | string | OSM or override display name |
| `origin_lat`, `origin_lon` | float64 | Resolved origin coordinate |
| `destination_resolved_name` | string | OSM or override display name |
| `destination_lat`, `destination_lon` | float64 | Resolved destination coordinate |
| `has_geometry` | bool | Whether `routes.geojson` carries OSRM geometry |
| `geometry_source` | string | `osrm` or null |

## Usage

```python
import pandas as pd

df = pd.read_parquet("data/routes.parquet")
print(len(df), df["region_label"].nunique())
print(df["origin_status"].value_counts())
```

```python
import json

routes = json.load(open("data/routes.geojson"))
endpoints = json.load(open("data/endpoints.geojson"))
line_routes = [f for f in routes["features"] if f["geometry"]]
print(len(routes["features"]), len(line_routes), len(endpoints["features"]))
```

## Data quality and limitations

- **Route endpoints are parsed from route names.** Names such as `ROUTE 1 BUTUAN INTRA-CITY` or multi-stop chains can produce imperfect origin/destination text. Treat parsed terminal text as a heuristic.
- **No stops, fares, schedules, or real-time data.** The source publishes none of these.
- **Coordinates are estimates.** `city_estimate` points are city-level centroids. A `geocoded` point is the matched OSM feature, not a verified terminal.
- **Road geometry is approximate.** `geometry.json` is an OSRM driving path between two geocoded endpoints, not the official franchise alignment.
- **Routes without OSRM geometry publish with `geometry: null`.** The export never fabricates a straight line.
- **Ambiguous place names may resolve to the wrong locality.** Manual overrides and alias mappings are included where they were verified, with provenance retained on each point.
- **Snapshot freshness.** LTFRB route lists change. Check `last_updated` and re-run the source pipeline for current data.

## Data source and provenance

- **Route metadata:** LTFRB, *List of Routes with or without Consolidated Entities*, `https://ltfrb.gov.ph/routes-with-consolidated-entities/`. Snapshot parsed from the four published regional PDF categories.
- **Geocoding:** OpenStreetMap Nominatim, with hand-validated `overrides.json` and `aliases.json` in the source repository.
- **Road geometry:** OSRM demo routing between resolved endpoints.
- **Pipeline and map:** `https://forge.kuyacarlo.dev/kuyacarlo/ltfrb-routes-map`
- **Live map:** `https://ltfrb.kuyacarlo.dev`
- **Hugging Face Space:** `https://huggingface.co/spaces/kuyacarlo/ltfrb-routes-map`

## License and attribution

The repository code and compilation scripts are **MIT** licensed. The dataset combines layers with different provenance:

- **LTFRB route records:** published by the Philippine government. Attribute LTFRB as the source; this dataset is not endorsed by LTFRB.
- **Geocoded coordinates and OSRM road geometry:** derived from OpenStreetMap data, **© OpenStreetMap contributors**, available under the **Open Database License (ODbL) 1.0**. Retain attribution and ODbL share-alike obligations when redistributing those layers.

SPDX summary: `NOASSERTION` for the combined bundle; `MIT` for repository code; `ODbL-1.0` for OpenStreetMap-derived geometry and coordinates.
