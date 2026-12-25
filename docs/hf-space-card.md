---
title: LTFRB Route Explorer
emoji: 🗺️
colorFrom: blue
colorTo: green
sdk: static
pinned: false
---

Interactive Leaflet map and searchable list of LTFRB public-utility-vehicle routes in the Philippines.

Route names and regulatory status come from LTFRB-published route lists. Endpoint coordinates are geocoded estimates (OpenStreetMap Nominatim plus validated manual overrides), and lines follow OSRM road geometry where available. The source data contains no stops, fares, or schedules.

- Source repository: https://forge.kuyacarlo.dev/kuyacarlo/ltfrb-routes-map
- Dataset (GeoJSON + Parquet): https://huggingface.co/datasets/kuyacarlo/ltfrb-routes-map
- Live map: https://ltfrb.kuyacarlo.dev
