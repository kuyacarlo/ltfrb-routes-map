"""Tests for publish_hf_dataset.py without network access."""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "publish_hf_dataset", ROOT / "scripts" / "publish_hf_dataset.py"
)
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)

SUMMARY = {
    "routes": 6502,
    "route_lines": 2524,
    "endpoint_features": 8732,
    "endpoints_geocoded": 7133,
    "endpoints_city_estimate": 1599,
    "endpoints_unknown": 4272,
    "routes_both_endpoints": 2798,
}


def test_render_card_fills_placeholders_and_formats_numbers():
    template = (
        "updated={{last_updated}} routes={{route_count}} lines={{route_lines}} "
        "endpoints={{endpoint_features}} geo={{endpoints_geocoded}} "
        "city={{endpoints_city_estimate}} unknown={{endpoints_unknown}} "
        "both={{routes_both_endpoints}}"
    )
    card = publisher.render_card(
        template, SUMMARY, {"last_updated": "2026-12-24T17:57:44Z"}
    )
    assert "updated=2026-12-24T17:57:44Z" in card
    assert "routes=6,502" in card
    assert "lines=2,524" in card
    assert "geo=7,133" in card
    assert "city=1,599" in card
    assert "unknown=4,272" in card
    assert "both=2,798" in card
    assert "{{" not in card


def test_render_card_rejects_unknown_placeholder():
    try:
        publisher.render_card("{{nope}}", SUMMARY, {})
    except ValueError as exc:
        assert "unknown card placeholder" in str(exc)
    else:
        raise AssertionError("expected placeholder error")


def test_render_card_rejects_leftover_braces():
    try:
        publisher.render_card("{{route_count}} {{stillHere}}", SUMMARY, {})
    except ValueError as exc:
        assert "unknown card placeholder" in str(exc)
    else:
        raise AssertionError("expected placeholder error")


def test_render_card_missing_last_updated_uses_unknown():
    card = publisher.render_card("{{last_updated}}", SUMMARY, {})
    assert card == "unknown"


def test_stage_dataset_writes_card_and_artifacts(tmp_path):
    staged = publisher.stage_dataset(tmp_path)
    assert (tmp_path / "README.md").is_file()
    assert (tmp_path / "data" / "routes.parquet").is_file()
    assert (tmp_path / "data" / "routes.geojson").is_file()
    assert (tmp_path / "data" / "endpoints.geojson").is_file()
    card = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "license: other" in card
    assert "Open Database License (ODbL)" in card
    assert "OpenStreetMap contributors" in card
    assert not re.search(r"\{\{\w+\}\}", card)
    assert staged["summary"]["routes"] == 6502
    assert "data/routes.parquet" in staged["files"]
    assert "README.md" in staged["files"]
