#!/usr/bin/env python3
"""Stage and publish the LTFRB snapshot as a Hugging Face dataset.

Builds the export artifacts with export_hf_dataset.py, fills the dataset card
template, then (unless --dry-run) creates/updates the public dataset repo and
verifies the uploaded files.

Usage:
    uv run python scripts/publish_hf_dataset.py --dry-run
    uv run python scripts/publish_hf_dataset.py
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export_hf_dataset as exporter  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = "kuyacarlo/ltfrb-routes-map"
DEFAULT_OUT = ROOT / "dist" / "hf"
DEFAULT_TEMPLATE = ROOT / "docs" / "hf-dataset-card.md"

PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")


def card_values(summary: dict, meta: dict) -> dict:
    return {
        "last_updated": meta.get("last_updated") or "unknown",
        "route_count": f"{summary['routes']:,}",
        "route_lines": f"{summary['route_lines']:,}",
        "endpoint_features": f"{summary['endpoint_features']:,}",
        "endpoints_geocoded": f"{summary['endpoints_geocoded']:,}",
        "endpoints_city_estimate": f"{summary['endpoints_city_estimate']:,}",
        "endpoints_unknown": f"{summary['endpoints_unknown']:,}",
        "routes_both_endpoints": f"{summary['routes_both_endpoints']:,}",
    }


def render_card(template: str, summary: dict, meta: dict) -> str:
    values = card_values(summary, meta)

    def replace(match):
        key = match.group(1)
        if key not in values:
            raise ValueError(f"unknown card placeholder: {key}")
        return values[key]

    rendered = PLACEHOLDER_RE.sub(replace, template)
    leftover = re.findall(r"\{\{\w+\}\}", rendered)
    if leftover:
        raise ValueError(f"unresolved card placeholders: {leftover}")
    return rendered


def stage_dataset(out_dir: Path = DEFAULT_OUT, template_path: Path = DEFAULT_TEMPLATE) -> dict:
    """Write data/* artifacts and README.md into out_dir; return summary."""
    routes, geo, geometry, meta = exporter.load_snapshot()
    artifacts = exporter.build_artifacts(routes, geo, geometry, meta)
    data_dir = out_dir / "data"
    exporter.write_artifacts(artifacts, data_dir)
    template = template_path.read_text(encoding="utf-8")
    card = render_card(template, artifacts["summary"], meta)
    (out_dir / "README.md").write_text(card, encoding="utf-8")
    return {
        "summary": artifacts["summary"],
        "meta": meta,
        "out_dir": str(out_dir),
        "files": sorted(str(p.relative_to(out_dir)) for p in out_dir.rglob("*") if p.is_file()),
    }


def _hf_bin() -> str:
    hf = shutil.which("hf")
    if not hf:
        raise RuntimeError("hf CLI not found on PATH")
    return hf


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    print("+", " ".join(cmd))
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        raise RuntimeError(f"command failed ({proc.returncode}): {cmd[0]}")
    if proc.stdout.strip():
        print(proc.stdout.strip())
    return proc


def publish(out_dir: Path, repo_id: str, commit_message: str | None = None) -> None:
    hf = _hf_bin()
    _run([hf, "repo", "create", repo_id, "--type", "dataset", "--public", "--exist-ok"])
    msg = commit_message or "Update LTFRB routes dataset snapshot"
    _run([
        hf, "upload", repo_id, str(out_dir / "README.md"), "README.md",
        "--repo-type", "dataset", "--commit-message", msg,
    ])
    _run([
        hf, "upload", repo_id, str(out_dir / "data"), "data",
        "--repo-type", "dataset", "--commit-message", msg,
    ])


def verify_remote(repo_id: str, summary: dict) -> None:
    """Check the public HF API, file tree, and a downloaded Parquet sample."""
    base = f"https://huggingface.co"
    api = f"{base}/api/datasets/{repo_id}"
    with urllib.request.urlopen(api, timeout=30) as resp:
        info = json.loads(resp.read().decode("utf-8"))
    if info.get("private"):
        raise RuntimeError(f"dataset {repo_id} is still private")

    tree_url = f"{base}/api/datasets/{repo_id}/tree/main?recursive=true"
    with urllib.request.urlopen(tree_url, timeout=30) as resp:
        tree = json.loads(resp.read().decode("utf-8"))
    paths = {item["path"] for item in tree}
    expected = {"README.md", "data/routes.geojson", "data/endpoints.geojson", "data/routes.parquet"}
    missing = sorted(expected - paths)
    if missing:
        raise RuntimeError(f"remote dataset missing files: {missing}")

    parquet_url = f"{base}/datasets/{repo_id}/resolve/main/data/routes.parquet"
    with urllib.request.urlopen(parquet_url, timeout=120) as resp:
        payload = resp.read()
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "routes.parquet"
        p.write_bytes(payload)
        import pyarrow.parquet as pq
        rows = pq.read_table(p).num_rows
    if rows != summary["routes"]:
        raise RuntimeError(f"remote Parquet row count {rows} != {summary['routes']}")
    print(f"verified {repo_id}: {len(paths)} files, routes.parquet rows={rows}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-id", default=DEFAULT_REPO)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--commit-message", default=None)
    args = ap.parse_args()

    try:
        staged = stage_dataset(args.out, args.template)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"stage failed: {exc}", file=sys.stderr)
        return 1
    s = staged["summary"]
    print(
        f"staged {args.out} — files={staged['files']} routes={s['routes']} "
        f"lines={s['route_lines']} endpoints={s['endpoint_features']}"
    )
    if args.dry_run:
        return 0
    try:
        publish(args.out, args.repo_id, args.commit_message)
        verify_remote(args.repo_id, s)
    except (RuntimeError, OSError, KeyError, json.JSONDecodeError, urllib.error.URLError) as exc:
        print(f"publish failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
