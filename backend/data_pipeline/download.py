"""Download raw datasets into data/raw/ and record a manifest.

Usage:  python -m data_pipeline.download [--only key1,key2] [--force]

Raw files are never modified after download. Failures of optional sources are
recorded in the manifest and do not stop the pipeline.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from .sources import SOURCES, Source

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
MANIFEST = RAW / "manifest.json"
UA = {"User-Agent": "simcity-ai-data-pipeline/1.0 (research prototype)"}


def _headers(url: str) -> dict:
    """Request headers; adds the optional Socrata app token for NYC Open Data (from the environment)."""
    h = dict(UA)
    token = os.environ.get("NYC_OPEN_DATA_APP_TOKEN", "").strip()
    if token and "data.cityofnewyork.us" in url:
        h["X-App-Token"] = token
    return h


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(src: Source, force: bool = False, retries: int = 4) -> dict:
    RAW.mkdir(parents=True, exist_ok=True)
    out = RAW / src.filename
    if out.exists() and not force:
        return {"status": "cached", "bytes": out.stat().st_size, "sha256": _sha256(out)}
    last_err = ""
    for attempt in range(retries):
        try:
            if src.method == "POST":
                r = requests.post(src.url, data={"data": src.data}, headers=_headers(src.url), timeout=300, stream=True)
            else:
                r = requests.get(src.url, headers=_headers(src.url), timeout=300, stream=True)
            r.raise_for_status()
            tmp = out.with_suffix(out.suffix + ".part")
            with tmp.open("wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            tmp.replace(out)
            return {
                "status": "downloaded",
                "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "bytes": out.stat().st_size,
                "sha256": _sha256(out),
            }
        except Exception as exc:  # network errors are recorded, not raised
            last_err = f"{type(exc).__name__}: {str(exc)[:200]}"
            time.sleep(2 * (attempt + 1))
    return {"status": "failed", "error": last_err}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    only = {k for k in args.only.split(",") if k}
    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    failed_required = []
    for src in SOURCES:
        if only and src.key not in only:
            continue
        print(f"→ {src.key:16s} {src.name}", flush=True)
        res = fetch(src, force=args.force)
        prev = manifest.get(src.key, {})
        if res["status"] == "cached" and "downloaded_at" in prev:
            res["downloaded_at"] = prev["downloaded_at"]
        manifest[src.key] = {"filename": src.filename, "url": src.url, **res}
        print(f"   {res['status']} {res.get('bytes', '')} {res.get('error', '')}", flush=True)
        if res["status"] == "failed" and src.required:
            failed_required.append(src.key)
    MANIFEST.write_text(json.dumps(manifest, indent=2))
    if failed_required:
        print("Required sources failed:", failed_required, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
