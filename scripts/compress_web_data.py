#!/usr/bin/env python3
"""Stage web/ into a deployment directory with gzipped copies of map JSON.

Static surfaces differ in compression. Cloudflare compresses JSON on the fly;
Hugging Face static Spaces serve large files uncompressed from object storage.
Shipping deterministic .json.gz siblings lets the map fetch ~3.9 MB instead of
~22 MB on both surfaces, with the plain JSON kept as a fallback for browsers
without DecompressionStream.

Usage:
    uv run python scripts/compress_web_data.py --src web --out dist/web
"""
import argparse
import gzip
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCUMENTED_FILES = ("routes.json", "geo.json", "geometry.json", "data-meta.json")


def copy_web_with_gzip(src: Path = ROOT / "web", out: Path = ROOT / "dist" / "web") -> dict:
    if not (src / "index.html").is_file():
        raise FileNotFoundError(f"missing map entrypoint: {src / 'index.html'}")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for item in sorted(src.iterdir()):
        if item.is_file():
            shutil.copyfile(item, out / item.name)
    written = []
    for name in DOCUMENTED_FILES:
        source = src / name
        if not source.is_file():
            raise FileNotFoundError(f"missing web data file: {source}")
        target = out / f"{name}.gz"
        with source.open("rb") as fh_in, target.open("wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as gz:
                shutil.copyfileobj(fh_in, gz)
        written.append(target.name)
    files = sorted(p.name for p in out.iterdir() if p.is_file())
    return {"out_dir": str(out), "gz_files": written, "files": files}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, default=ROOT / "web")
    ap.add_argument("--out", type=Path, default=ROOT / "dist" / "web")
    args = ap.parse_args()
    try:
        result = copy_web_with_gzip(args.src, args.out)
    except (OSError, ValueError) as exc:
        print(f"compress failed: {exc}")
        return 1
    total = sum((Path(result["out_dir"]) / name).stat().st_size for name in result["files"])
    print(f"staged {result['out_dir']} — files={result['files']} gz={result['gz_files']} total_bytes={total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
