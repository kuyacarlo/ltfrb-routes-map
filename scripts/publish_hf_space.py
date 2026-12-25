#!/usr/bin/env python3
"""Stage and publish the static map as a Hugging Face Space.

Copies web/* into dist/hf-space/, adds the Space README card, then (unless
--dry-run) creates/updates the public static Space and verifies the live host.

Usage:
    uv run python scripts/publish_hf_space.py --dry-run
    uv run python scripts/publish_hf_space.py
"""
import argparse
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compress_web_data  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = "kuyacarlo/ltfrb-routes-map"
DEFAULT_WEB = ROOT / "web"
DEFAULT_OUT = ROOT / "dist" / "hf-space"
DEFAULT_CARD = ROOT / "docs" / "hf-space-card.md"

REQUIRED_FILES = {
    "README.md", "index.html", "routes.json", "geo.json", "geometry.json", "data-meta.json",
    "routes.json.gz", "geo.json.gz", "geometry.json.gz", "data-meta.json.gz",
}


def stage_space(web_dir: Path = DEFAULT_WEB, out_dir: Path = DEFAULT_OUT,
                card_path: Path = DEFAULT_CARD) -> dict:
    compress_web_data.copy_web_with_gzip(web_dir, out_dir)
    if not card_path.is_file():
        raise FileNotFoundError(f"missing Space card: {card_path}")
    shutil.copyfile(card_path, out_dir / "README.md")
    missing = sorted(name for name in REQUIRED_FILES if not (out_dir / name).is_file())
    if missing:
        raise ValueError(f"Space staging missing required files: {missing}")
    files = sorted(p.name for p in out_dir.iterdir() if p.is_file())
    total = sum((out_dir / name).stat().st_size for name in files)
    return {"out_dir": str(out_dir), "files": files, "total_bytes": total}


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
    _run([hf, "repo", "create", repo_id, "--type", "space", "--sdk", "static",
          "--public", "--exist-ok"])
    msg = commit_message or "Update LTFRB Route Explorer Space"
    _run([
        hf, "upload", repo_id, str(out_dir), ".", "--repo-type", "space",
        "--commit-message", msg,
    ])


def _get_json(url: str, timeout: int = 30):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def verify_remote(repo_id: str, expected_files: set[str], timeout_s: int = 90) -> None:
    info = _get_json(f"https://huggingface.co/api/spaces/{repo_id}")
    if info.get("private"):
        raise RuntimeError(f"Space {repo_id} is still private")
    if info.get("sdk") != "static":
        raise RuntimeError(f"Space {repo_id} sdk is {info.get('sdk')!r}, expected static")
    tree = _get_json(f"https://huggingface.co/api/spaces/{repo_id}/tree/main?recursive=true")
    paths = {item["path"] for item in tree}
    missing = sorted(expected_files - paths)
    if missing:
        raise RuntimeError(f"remote Space missing files: {missing}")

    host = info.get("host") or f"{repo_id.replace('/', '-')}.hf.space"
    if not host.startswith("http"):
        host = f"https://{host}"
    deadline = time.monotonic() + timeout_s
    last_error = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(host + "/", timeout=30) as resp:
                html = resp.read().decode("utf-8", "replace")
            if "LTFRB Route Explorer" not in html:
                last_error = RuntimeError("Space host did not return the map HTML")
            else:
                with urllib.request.urlopen(host + "/data-meta.json", timeout=30) as resp:
                    meta = json.loads(resp.read().decode("utf-8"))
                print(f"verified {repo_id}: host={host} route_count={meta.get('route_count')}")
                return
        except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            last_error = exc
        time.sleep(3)
    raise RuntimeError(f"Space did not become ready in {timeout_s}s: {last_error}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-id", default=DEFAULT_REPO)
    ap.add_argument("--web", type=Path, default=DEFAULT_WEB)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--card", type=Path, default=DEFAULT_CARD)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--commit-message", default=None)
    args = ap.parse_args()

    try:
        staged = stage_space(args.web, args.out, args.card)
    except (OSError, ValueError) as exc:
        print(f"stage failed: {exc}", file=sys.stderr)
        return 1
    print(f"staged {args.out} — files={staged['files']} total_bytes={staged['total_bytes']}")
    if args.dry_run:
        return 0
    try:
        publish(args.out, args.repo_id, args.commit_message)
        verify_remote(args.repo_id, set(staged["files"]))
    except (RuntimeError, OSError, KeyError, json.JSONDecodeError, urllib.error.URLError) as exc:
        print(f"publish failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
