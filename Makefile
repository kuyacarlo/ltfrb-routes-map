# Refresh the whole dataset: parse PDFs → consolidate → geocode → geo → geometry → meta.
# Requires: uv (deps), network access to nominatim.openstreetmap.org + router.project-osrm.org.
# PDFs in Regions/ are inputs to 03.py; output/ CSVs feed consolidate.py.

.PHONY: refresh parse consolidate geocode geo geometry meta check-overrides test hf-dataset hf-publish-dataset publish-hf-space web-stage deploy-map verify-public

refresh: parse consolidate geocode geo geometry meta
	@echo "refresh complete — open web/index.html"

parse:
	uv run 03.py

consolidate:
	uv run python scripts/consolidate.py

geocode:
	uv run python scripts/geocode.py

geo:
	uv run python scripts/build_geo.py

geometry:
	uv run python scripts/route_geometry.py

meta:
	uv run python scripts/build_meta.py

check-overrides:
	uv run python scripts/overrides.py --check

hf-dataset:
	uv run python scripts/export_hf_dataset.py

hf-publish-dataset:
	uv run python scripts/publish_hf_dataset.py

publish-hf-space:
	uv run python scripts/publish_hf_space.py

web-stage:
	uv run python scripts/compress_web_data.py --src web --out dist/web

deploy-map:
	./scripts/deploy_map.sh

verify-public:
	uv run python scripts/verify_public.py

test:
	uv run pytest test/
