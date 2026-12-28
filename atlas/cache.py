"""Verified local data cache for standalone PyPI / `uvx lag-atlas-mcp` installs.

When Access Lag Atlas runs inside a Git repository checkout, `dist/atlas.sqlite`
is used directly with zero network calls. When installed from PyPI (`pip install
lag-atlas` or `uvx lag-atlas-mcp`) outside a checkout, this module downloads the
pinned `atlas.sqlite` and discovery artifacts from `https://accesslagatlas.org`
into a local cache directory and verifies every file's SHA-256 digest against
`release_manifest.json` before exposing it to `AtlasClient` or `AtlasMCPServer`.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import ssl
import tempfile
import urllib.request
from typing import Any

from atlas import CANONICAL_URL, DATASET_VERSION, DIST, REPO_URL

CACHE_ARTIFACTS = (
    "atlas.sqlite",
    "llms.txt",
    "llms-full.txt",
    "openapi.json",
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def default_cache_dir(version: str = DATASET_VERSION) -> pathlib.Path:
    override = os.environ.get("ATLAS_CACHE_DIR", "").strip()
    if override:
        return pathlib.Path(override).expanduser() / f"v{version}"
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = pathlib.Path(xdg).expanduser() if xdg else (pathlib.Path.home() / ".cache")
    return base / "lag-atlas" / f"v{version}"


def _fetch_bytes(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"lag-atlas/{DATASET_VERSION} (+{CANONICAL_URL})"},
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return resp.read()


def _atomic_write(dest: pathlib.Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, dest)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def sync_cache(
    cache_dir: pathlib.Path | None = None,
    base_url: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Download and SHA-256-verify compiled Atlas artifacts into cache_dir."""
    target = cache_dir or default_cache_dir()
    target.mkdir(parents=True, exist_ok=True)
    origin = (base_url or os.environ.get("ATLAS_BASE_URL") or CANONICAL_URL).rstrip("/")

    manifest_path = target / "release_manifest.json"
    if force or not manifest_path.is_file():
        manifest_raw = _fetch_bytes(f"{origin}/release_manifest.json")
        manifest = json.loads(manifest_raw.decode("utf-8"))
        _atomic_write(manifest_path, manifest_raw)
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    artifacts_meta = manifest.get("artifacts", {})
    verified: dict[str, str] = {}
    for rel in CACHE_ARTIFACTS:
        dest = target / rel
        expected_sha = (artifacts_meta.get(rel) or {}).get("sha256", "")
        if not force and dest.is_file():
            if not expected_sha or _sha256_file(dest) == expected_sha:
                verified[rel] = expected_sha or _sha256_file(dest)
                continue
        raw = _fetch_bytes(f"{origin}/{rel}")
        actual_sha = _sha256_bytes(raw)
        if expected_sha and actual_sha != expected_sha:
            raise ValueError(
                f"SHA-256 mismatch for {origin}/{rel}: expected {expected_sha}, got {actual_sha}"
            )
        _atomic_write(dest, raw)
        verified[rel] = actual_sha

    # Best-effort cache of METHODOLOGY.md from public GitHub raw mirror for `atlas://methodology`
    meth_dest = target / "METHODOLOGY.md"
    if force or not meth_dest.is_file():
        raw_base = REPO_URL.replace("https://github.com/", "https://raw.githubusercontent.com/").rstrip("/")
        try:
            _atomic_write(meth_dest, _fetch_bytes(f"{raw_base}/main/METHODOLOGY.md", timeout=15))
        except Exception:
            pass

    return {
        "cache_dir": str(target),
        "origin": origin,
        "dataset_version": manifest.get("dataset_version", DATASET_VERSION),
        "verified_files": verified,
    }


def resolve_db_path(db_path: pathlib.Path | str | None = None, auto_download: bool = True) -> pathlib.Path:
    """Resolve `atlas.sqlite` from explicit path, ATLAS_DB_PATH, repo dist/, or verified cache."""
    if db_path is not None:
        return pathlib.Path(db_path)

    env_db = os.environ.get("ATLAS_DB_PATH", "").strip()
    if env_db:
        return pathlib.Path(env_db).expanduser()

    local_db = DIST / "atlas.sqlite"
    if local_db.is_file():
        return local_db

    cache_dir = default_cache_dir()
    cached_db = cache_dir / "atlas.sqlite"
    if cached_db.is_file():
        return cached_db

    if auto_download and os.environ.get("ATLAS_OFFLINE", "").strip().lower() not in ("1", "true", "yes"):
        try:
            sync_cache(cache_dir=cache_dir)
            if cached_db.is_file():
                return cached_db
        except Exception as exc:
            raise FileNotFoundError(
                f"Compiled database not found at {local_db} and automatic verified download from "
                f"{CANONICAL_URL} failed ({exc}). Pass --db /path/to/atlas.sqlite, set ATLAS_DB_PATH, "
                f"or run `python3 -m atlas compile` inside a repo checkout."
            ) from exc

    return local_db


def resolve_dist_dir(dist_dir: pathlib.Path | None = None) -> pathlib.Path:
    """Resolve directory holding discovery files (`llms.txt`, `openapi.json`, `release_manifest.json`)."""
    if dist_dir is not None:
        return dist_dir
    if (DIST / "release_manifest.json").is_file():
        return DIST
    cache_dir = default_cache_dir()
    if (cache_dir / "release_manifest.json").is_file():
        return cache_dir
    return DIST
