"""Tests for compress_web_data.py."""
import gzip
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "compress_web_data", ROOT / "scripts" / "compress_web_data.py"
)
compressor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compressor)


def _web(tmp_path):
    src = tmp_path / "web"
    src.mkdir()
    (src / "index.html").write_text("<html></html>", encoding="utf-8")
    for name in compressor.DOCUMENTED_FILES:
        (src / name).write_text(json.dumps({"file": name}), encoding="utf-8")
    return src


def test_copy_web_with_gzip_writes_plain_and_gz(tmp_path):
    src = _web(tmp_path)
    out = tmp_path / "dist"
    result = compressor.copy_web_with_gzip(src, out)
    assert result["gz_files"] == [
        "routes.json.gz", "geo.json.gz", "geometry.json.gz", "data-meta.json.gz"
    ]
    assert (out / "index.html").read_text() == "<html></html>"
    for name in compressor.DOCUMENTED_FILES:
        raw = (out / name).read_bytes()
        packed = (out / f"{name}.gz").read_bytes()
        assert gzip.decompress(packed) == raw
        assert json.loads(gzip.decompress(packed)) == {"file": name}


def test_copy_web_with_gzip_is_deterministic(tmp_path):
    src = _web(tmp_path)
    a, b = tmp_path / "a", tmp_path / "b"
    compressor.copy_web_with_gzip(src, a)
    compressor.copy_web_with_gzip(src, b)
    for name in compressor.DOCUMENTED_FILES:
        assert (a / f"{name}.gz").read_bytes() == (b / f"{name}.gz").read_bytes()


def test_copy_web_with_gzip_requires_index(tmp_path):
    src = _web(tmp_path)
    (src / "index.html").unlink()
    try:
        compressor.copy_web_with_gzip(src, tmp_path / "out")
    except FileNotFoundError as exc:
        assert "missing map entrypoint" in str(exc)
    else:
        raise AssertionError("expected missing index error")


def test_copy_web_with_gzip_requires_all_data_files(tmp_path):
    src = _web(tmp_path)
    (src / "geo.json").unlink()
    try:
        compressor.copy_web_with_gzip(src, tmp_path / "out")
    except FileNotFoundError as exc:
        assert "geo.json" in str(exc)
    else:
        raise AssertionError("expected missing data file error")
