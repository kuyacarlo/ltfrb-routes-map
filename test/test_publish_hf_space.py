"""Tests for publish_hf_space.py without network access."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "publish_hf_space", ROOT / "scripts" / "publish_hf_space.py"
)
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


def _web(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    for name in ("index.html", "routes.json", "geo.json", "geometry.json", "data-meta.json"):
        (web / name).write_text(f"<{name}>", encoding="utf-8")
    card = tmp_path / "card.md"
    card.write_text("---\nsdk: static\n---\n# Map\n", encoding="utf-8")
    return web, card


def test_stage_space_copies_web_and_card(tmp_path):
    web, card = _web(tmp_path)
    out = tmp_path / "space"
    staged = publisher.stage_space(web, out, card)
    assert (out / "index.html").read_text() == "<index.html>"
    assert (out / "routes.json").is_file()
    assert (out / "geometry.json").is_file()
    assert (out / "README.md").read_text().startswith("---\nsdk: static")
    assert staged["files"] == sorted([
        "README.md", "data-meta.json", "data-meta.json.gz",
        "geo.json", "geo.json.gz", "geometry.json", "geometry.json.gz",
        "index.html", "routes.json", "routes.json.gz",
    ])
    assert staged["total_bytes"] > 0


def test_stage_space_replaces_previous_staging(tmp_path):
    web, card = _web(tmp_path)
    out = tmp_path / "space"
    out.mkdir()
    (out / "stale.txt").write_text("old", encoding="utf-8")
    publisher.stage_space(web, out, card)
    assert not (out / "stale.txt").exists()


def test_stage_space_requires_index(tmp_path):
    web, card = _web(tmp_path)
    (web / "index.html").unlink()
    try:
        publisher.stage_space(web, tmp_path / "space", card)
    except FileNotFoundError as exc:
        assert "missing map entrypoint" in str(exc)
    else:
        raise AssertionError("expected missing index error")


def test_stage_space_requires_all_data_files(tmp_path):
    web, card = _web(tmp_path)
    (web / "geometry.json").unlink()
    try:
        publisher.stage_space(web, tmp_path / "space", card)
    except FileNotFoundError as exc:
        assert "geometry.json" in str(exc)
    else:
        raise AssertionError("expected missing required file error")


def test_stage_real_space_contains_dataset_link(tmp_path):
    staged = publisher.stage_space(ROOT / "web", tmp_path / "space", ROOT / "docs" / "hf-space-card.md")
    html = (tmp_path / "space" / "index.html").read_text(encoding="utf-8")
    assert "huggingface.co/datasets/kuyacarlo/ltfrb-routes-map" in html
    assert "huggingface.co/spaces" not in html
    assert "README.md" in staged["files"]
    assert "geometry.json.gz" in staged["files"]
    assert "sdk: static" in (tmp_path / "space" / "README.md").read_text(encoding="utf-8")
