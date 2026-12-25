"""Tests for verify_public.py using an in-memory fake HTTP session."""
import gzip
import importlib.util
import io
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "verify_public", ROOT / "scripts" / "verify_public.py"
)
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)

META = {"route_count": 2, "last_updated": "2026-12-24T17:57:44Z"}


class FakeResponse:
    def __init__(self, status_code=200, payload=b""):
        self.status_code = status_code
        self.content = payload if isinstance(payload, bytes) else str(payload).encode()

    @property
    def text(self):
        return self.content.decode("utf-8")

    def json(self):
        return json.loads(self.content.decode("utf-8"))


class FakeSession:
    def __init__(self, mapping):
        self.mapping = mapping
        self.urls = []

    def get(self, url, timeout=30, headers=None):
        self.urls.append(url)
        if url not in self.mapping:
            return FakeResponse(404, b"not found")
        value = self.mapping[url]
        if isinstance(value, FakeResponse):
            return value
        if isinstance(value, (dict, list)):
            return FakeResponse(200, json.dumps(value).encode())
        if isinstance(value, str):
            return FakeResponse(200, value.encode())
        return FakeResponse(200, value)


def _routes_bytes(routes):
    return gzip.compress(json.dumps(routes).encode(), mtime=0)


def _parquet_bytes(rows):
    table = pa.table({"route_id": list(range(rows))})
    buf = io.BytesIO()
    pq.write_table(table, buf)
    return buf.getvalue()


def _surface_map(base, n):
    return {
        base + "/": "<title>LTFRB Route Explorer</title> "
                    "<a href='https://huggingface.co/datasets/kuyacarlo/ltfrb-routes-map'>data</a> "
                    "<a href='https://github.com/kuyacarlo/ltfrb-routes-map'>source</a>",
        base + "/data-meta.json": {"route_count": n, "last_updated": META["last_updated"]},
        base + "/routes.json.gz": _routes_bytes([{"id": i} for i in range(n)]),
    }


def test_routes_count_accepts_gzip_and_plain_payloads():
    payload = json.dumps([{"id": 1}, {"id": 2}]).encode()
    assert verify.routes_count_from_payload(gzip.compress(payload)) == 2
    assert verify.routes_count_from_payload(payload) == 2


def test_fetch_routes_count_falls_back_to_plain():
    base = "https://example.test"
    session = FakeSession({base + "/routes.json": [{"id": 1}]})
    assert verify.fetch_routes_count(session, base) == 1
    assert session.urls == [base + "/routes.json.gz", base + "/routes.json"]


def test_check_surface_reports_count_and_freshness():
    base = "https://example.test"
    session = FakeSession(_surface_map(base, 2))
    result = verify.check_surface(session, "live", base, META)
    assert "routes=2" in result
    assert META["last_updated"] in result


def test_check_surface_rejects_stale_meta():
    base = "https://example.test"
    mapping = _surface_map(base, 2)
    mapping[base + "/data-meta.json"] = {"route_count": 2, "last_updated": "old"}
    try:
        verify.check_surface(FakeSession(mapping), "live", base, META)
    except verify.CheckError as exc:
        assert "last_updated" in str(exc)
    else:
        raise AssertionError("expected stale meta error")


def test_run_checks_verifies_all_three_surfaces(tmp_path):
    meta_path = tmp_path / "data-meta.json"
    meta_path.write_text(json.dumps(META), encoding="utf-8")
    dataset = "kuyacarlo/ltfrb-routes-map"
    mapping = {}
    mapping[f"https://huggingface.co/api/datasets/{dataset}"] = {"private": False}
    mapping[
        f"https://huggingface.co/api/datasets/{dataset}/tree/main?recursive=true"
    ] = [{"path": p} for p in verify.DATASET_FILES]
    mapping[f"https://huggingface.co/datasets/{dataset}/resolve/main/README.md"] = (
        "Open Database License (ODbL) — © OpenStreetMap contributors"
    )
    mapping[f"https://huggingface.co/datasets/{dataset}/resolve/main/data/routes.parquet"] = (
        _parquet_bytes(2)
    )
    mapping[f"https://huggingface.co/api/spaces/{dataset}"] = {
        "private": False, "sdk": "static", "host": "https://space.example"
    }
    mapping[
        f"https://huggingface.co/api/spaces/{dataset}/tree/main?recursive=true"
    ] = [{"path": p} for p in verify.SPACE_FILES]
    mapping.update(_surface_map("https://live.example", 2))
    mapping.update(_surface_map("https://space.example", 2))

    results = verify.run_checks(
        "https://live.example", dataset, dataset, meta_path, FakeSession(mapping)
    )
    assert len(results) == 3
    assert results[0].startswith("dataset ")
    assert results[1].startswith("live:")
    assert results[2].startswith("space:")
    assert "parquet rows=2" in results[0]
