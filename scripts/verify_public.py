#!/usr/bin/env python3
"""Verify all three public surfaces of ltfrb-routes-map.

Checks the Hugging Face dataset, the Cloudflare live map, and the HF static
Space against the local committed data-meta.json. No mocks; exits non-zero on
the first broken surface.

Usage:
    uv run python scripts/verify_public.py
"""
import argparse
import gzip
import io
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq
import requests

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_META = ROOT / "web" / "data-meta.json"
DEFAULT_DATASET = "kuyacarlo/ltfrb-routes-map"
DEFAULT_SPACE = "kuyacarlo/ltfrb-routes-map"
DEFAULT_LIVE = "https://ltfrb.kuyacarlo.dev"
DATASET_FILES = {
    "README.md",
    "data/routes.geojson",
    "data/endpoints.geojson",
    "data/routes.parquet",
}
SPACE_FILES = {
    "README.md",
    "index.html",
    "routes.json.gz",
    "geometry.json.gz",
    "data-meta.json.gz",
}
UA = {"User-Agent": "ltfrb-routes-map-verifier/1.0"}


class CheckError(RuntimeError):
    pass


def load_local_meta(path: Path = DEFAULT_META) -> dict:
    meta = json.loads(path.read_text(encoding="utf-8"))
    if not meta.get("route_count") or not meta.get("last_updated"):
        raise CheckError(f"{path} missing route_count or last_updated")
    return meta


def get_json(session, url: str, timeout: int = 30) -> dict:
    resp = session.get(url, timeout=timeout, headers=UA)
    if resp.status_code != 200:
        raise CheckError(f"{url} -> HTTP {resp.status_code}")
    try:
        return resp.json()
    except ValueError as exc:
        raise CheckError(f"{url} did not return JSON") from exc


def get_text(session, url: str, timeout: int = 30) -> str:
    resp = session.get(url, timeout=timeout, headers=UA)
    if resp.status_code != 200:
        raise CheckError(f"{url} -> HTTP {resp.status_code}")
    return resp.text


def routes_count_from_payload(payload: bytes) -> int:
    try:
        raw = gzip.decompress(payload)
    except OSError:
        # Server may have already applied Content-Encoding: gzip.
        raw = payload
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, list):
        raise CheckError("routes payload is not a list")
    return len(data)


def fetch_routes_count(session, base_url: str) -> int:
    base = base_url.rstrip("/")
    for path in ("/routes.json.gz", "/routes.json"):
        resp = session.get(base + path, timeout=60, headers=UA)
        if resp.status_code == 200:
            return routes_count_from_payload(resp.content)
        if resp.status_code != 404:
            raise CheckError(f"{base}{path} -> HTTP {resp.status_code}")
    raise CheckError(f"{base} has neither routes.json.gz nor routes.json")


def check_surface(session, label: str, base_url: str, expected_meta: dict) -> str:
    base = base_url.rstrip("/")
    html = get_text(session, base + "/")
    if "LTFRB Route Explorer" not in html:
        raise CheckError(f"{label}: HTML missing LTFRB Route Explorer marker")
    if "https://huggingface.co/datasets/kuyacarlo/ltfrb-routes-map" not in html:
        raise CheckError(f"{label}: HTML missing dataset link")
    if "https://github.com/kuyacarlo/ltfrb-routes-map" not in html:
        raise CheckError(f"{label}: HTML missing GitHub source link")

    meta = get_json(session, base + "/data-meta.json")
    if meta.get("route_count") != expected_meta["route_count"]:
        raise CheckError(
            f"{label}: route_count {meta.get('route_count')} != {expected_meta['route_count']}"
        )
    if meta.get("last_updated") != expected_meta["last_updated"]:
        raise CheckError(
            f"{label}: last_updated {meta.get('last_updated')} != {expected_meta['last_updated']}"
        )

    routes_count = fetch_routes_count(session, base)
    if routes_count != expected_meta["route_count"]:
        raise CheckError(
            f"{label}: routes payload has {routes_count} routes != {expected_meta['route_count']}"
        )
    return f"{label}: html ok, meta ok, routes={routes_count}, last_updated={meta['last_updated']}"


def check_dataset(session, repo_id: str, expected_meta: dict) -> str:
    info = get_json(session, f"https://huggingface.co/api/datasets/{repo_id}")
    if info.get("private"):
        raise CheckError(f"dataset {repo_id} is private")
    tree = get_json(
        session, f"https://huggingface.co/api/datasets/{repo_id}/tree/main?recursive=true"
    )
    paths = {item["path"] for item in tree}
    missing = sorted(DATASET_FILES - paths)
    if missing:
        raise CheckError(f"dataset missing files: {missing}")

    card = get_text(session, f"https://huggingface.co/datasets/{repo_id}/resolve/main/README.md")
    if "Open Database License (ODbL)" not in card:
        raise CheckError("dataset card missing ODbL attribution")
    if "OpenStreetMap contributors" not in card:
        raise CheckError("dataset card missing OpenStreetMap attribution")

    parquet_url = f"https://huggingface.co/datasets/{repo_id}/resolve/main/data/routes.parquet"
    resp = session.get(parquet_url, timeout=120, headers=UA)
    if resp.status_code != 200:
        raise CheckError(f"{parquet_url} -> HTTP {resp.status_code}")
    rows = pq.read_table(io.BytesIO(resp.content)).num_rows
    if rows != expected_meta["route_count"]:
        raise CheckError(f"dataset routes.parquet rows {rows} != {expected_meta['route_count']}")
    return f"dataset {repo_id}: files ok, ODbL card ok, parquet rows={rows}"


def check_space(session, repo_id: str, expected_meta: dict) -> str:
    info = get_json(session, f"https://huggingface.co/api/spaces/{repo_id}")
    if info.get("private"):
        raise CheckError(f"Space {repo_id} is private")
    if info.get("sdk") != "static":
        raise CheckError(f"Space {repo_id} sdk is {info.get('sdk')!r}, expected static")
    tree = get_json(
        session, f"https://huggingface.co/api/spaces/{repo_id}/tree/main?recursive=true"
    )
    missing = sorted(SPACE_FILES - {item["path"] for item in tree})
    if missing:
        raise CheckError(f"Space missing files: {missing}")
    host = info.get("host") or f"{repo_id.replace('/', '-')}.hf.space"
    if not host.startswith("http"):
        host = f"https://{host}"
    return check_surface(session, "space", host, expected_meta)


def run_checks(live_url: str, dataset_repo: str, space_repo: str,
               meta_path: Path = DEFAULT_META, session=None) -> list[str]:
    expected = load_local_meta(meta_path)
    sess = session or requests.Session()
    results = []
    results.append(check_dataset(sess, dataset_repo, expected))
    results.append(check_surface(sess, "live", live_url, expected))
    results.append(check_space(sess, space_repo, expected))
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live-url", default=DEFAULT_LIVE)
    ap.add_argument("--dataset-repo", default=DEFAULT_DATASET)
    ap.add_argument("--space-repo", default=DEFAULT_SPACE)
    ap.add_argument("--meta", type=Path, default=DEFAULT_META)
    args = ap.parse_args()
    try:
        for line in run_checks(args.live_url, args.dataset_repo, args.space_repo, args.meta):
            print("ok", line)
    except (CheckError, requests.RequestException, OSError, ValueError, KeyError) as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    print("all public surfaces verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
