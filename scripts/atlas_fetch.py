"""Shared download helper for the Access Lag Atlas raw-source scripts.

Every raw file is saved untouched under sources/<collection>/<snapshot date>/
and logged in sources/manifest.csv with its URL, retrieval time, size and
SHA-256, so any date in the dataset can be traced back to the exact bytes it
was read from.

Standard library only.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import pathlib
import time
import urllib.error
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
SOURCES = REPO / "sources"
MANIFEST = SOURCES / "manifest.csv"
MANIFEST_FIELDS = [
    "path", "url", "retrieved_at_utc", "http_status", "bytes", "sha256", "content_type",
]
USER_AGENT = "Mozilla/5.0 (compatible; research-data-fetch)"


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def _read_manifest() -> list[dict]:
    if not MANIFEST.exists():
        return []
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _write_manifest(rows: list[dict]) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: r["path"])
    with MANIFEST.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=MANIFEST_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def record(dest: pathlib.Path, url: str, status: int, body: bytes, content_type: str = "") -> None:
    """Save body to dest untouched and log it in the manifest (replacing an older entry for dest)."""
    rel = dest.relative_to(REPO).as_posix()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(body)
    rows = [r for r in _read_manifest() if r["path"] != rel]
    rows.append({
        "path": rel,
        "url": url,
        "retrieved_at_utc": utc_now(),
        "http_status": status,
        "bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "content_type": content_type,
    })
    _write_manifest(rows)


def fetch(url: str, dest: pathlib.Path, *, retries: int = 3, timeout: int = 120,
          skip_existing: bool = True) -> pathlib.Path | None:
    """Download url to dest and log it. Returns dest, or None if it failed."""
    rel = dest.relative_to(REPO).as_posix()
    rows = _read_manifest()
    if skip_existing and dest.exists() and any(r["path"] == rel for r in rows):
        print(f"  have  {rel}")
        return dest
    last_error = ""
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
                status = response.status
                content_type = response.headers.get("Content-Type", "")
            record(dest, url, status, body, content_type)
            print(f"  saved {rel} ({len(body):,} bytes)")
            return dest
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (403, 404, 407):
                break  # blocked or missing: retrying will not help
            time.sleep(2 * attempt)
    print(f"  FAILED {url} -> {last_error}")
    return None
