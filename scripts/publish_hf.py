#!/usr/bin/env python3
"""Stage, verify, and publish Access Lag Atlas to Hugging Face Datasets.

Bundles the 12 ZSTD Parquet tables, 12 clean CSV tables (so every FileObject in
Croissant 1.0 and resource in Frictionless DataPackage resolves locally inside
the Hugging Face repo without 404s), MLCommons Croissant 1.0 JSON-LD,
Frictionless Data Package metadata, HF-scoped SHA-256 release manifest,
CC-BY-4.0 license, and Hugging Face Dataset Card (`distribution/huggingface/README.md`).

Usage:
  # Offline validation & staging check (no HF_TOKEN required):
  python3 scripts/publish_hf.py --dry-run

  # Live publish to personal Hugging Face account (auto-detects handle from HF_TOKEN):
  HF_TOKEN=hf_... uv run --no-project --with huggingface_hub \\
    python3 scripts/publish_hf.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from atlas import DATA_LICENSE, DATASET_VERSION, DIST, __version__

DEFAULT_HF_REPO = "akinloluwa/lag-atlas"


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stage_dataset(stage_dir: pathlib.Path, target_repo_id: str = DEFAULT_HF_REPO) -> dict[str, object]:
    """Copy and SHA-256-verify all Hugging Face dataset artifacts into stage_dir."""
    manifest_path = DIST / "release_manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(
            "dist/release_manifest.json missing. Run `uv run --no-project --with duckdb python3 -m atlas compile` first."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest.get("duckdb_and_parquet_compiled"):
        raise RuntimeError(
            "Parquet files were not compiled in dist/. Run `uv run --no-project --with duckdb python3 -m atlas compile`."
        )

    pq_src_dir = DIST / "parquet"
    pq_files = sorted(pq_src_dir.glob("*.parquet"))
    if len(pq_files) != 12:
        raise RuntimeError(f"Expected 12 Parquet tables in {pq_src_dir}, found {len(pq_files)}.")

    csv_src_dir = DIST / "csv"
    csv_files = sorted(csv_src_dir.glob("*.csv"))
    if len(csv_files) != 12:
        raise RuntimeError(f"Expected 12 CSV tables in {csv_src_dir}, found {len(csv_files)}.")

    (stage_dir / "parquet").mkdir(parents=True, exist_ok=True)
    (stage_dir / "csv").mkdir(parents=True, exist_ok=True)
    staged_files: list[dict[str, object]] = []

    # 1. Stage & verify all 12 Parquet tables and 12 CSV tables against dist/release_manifest.json
    for sub, files in (("parquet", pq_files), ("csv", csv_files)):
        for fpath in files:
            rel = f"{sub}/{fpath.name}"
            expected_sha = manifest["artifacts"].get(rel, {}).get("sha256")
            actual_sha = sha256_file(fpath)
            if expected_sha and actual_sha != expected_sha:
                raise RuntimeError(f"SHA-256 mismatch on {rel}: expected {expected_sha}, got {actual_sha}")
            dest = stage_dir / rel
            shutil.copy2(fpath, dest)
            staged_files.append({"path": rel, "bytes": dest.stat().st_size, "sha256": actual_sha})

    # 2. Stage Croissant 1.0, Frictionless DataPackage, License, and Dataset Card
    meta_copies = [
        (DIST / "croissant.json", "croissant.json", True),
        (DIST / "datapackage.json", "datapackage.json", True),
        (REPO / "LICENSE-DATA", "LICENSE", False),
        (REPO / "distribution" / "huggingface" / "README.md", "README.md", False),
    ]
    for src, rel, verify_in_manifest in meta_copies:
        if not src.is_file():
            raise FileNotFoundError(f"Required dataset artifact missing: {src}")
        actual_sha = sha256_file(src)
        if verify_in_manifest:
            expected_sha = manifest["artifacts"].get(rel, {}).get("sha256")
            if expected_sha and actual_sha != expected_sha:
                raise RuntimeError(f"SHA-256 mismatch on {rel}")
        dest = stage_dir / rel
        shutil.copy2(src, dest)
        if rel == "README.md" and target_repo_id and target_repo_id != DEFAULT_HF_REPO:
            patched = dest.read_text(encoding="utf-8").replace(DEFAULT_HF_REPO, target_repo_id)
            dest.write_text(patched, encoding="utf-8")
            actual_sha = sha256_file(dest)
        staged_files.append({"path": rel, "bytes": dest.stat().st_size, "sha256": actual_sha})

    # 3. Verify every contentUrl in croissant.json and path in datapackage.json exists in stage_dir
    staged_rel_set = {str(item["path"]) for item in staged_files}
    croissant_doc = json.loads((stage_dir / "croissant.json").read_text(encoding="utf-8"))
    for fobj in croissant_doc.get("distribution", []):
        curl = fobj.get("contentUrl", "")
        if curl not in staged_rel_set:
            raise RuntimeError(f"croissant.json references unstaged file: {curl}")

    datapkg_doc = json.loads((stage_dir / "datapackage.json").read_text(encoding="utf-8"))
    for res in datapkg_doc.get("resources", []):
        rpath = res.get("path", "")
        if rpath not in staged_rel_set:
            raise RuntimeError(f"datapackage.json references unstaged file: {rpath}")

    # 4. Validate that every Parquet path referenced in README.md YAML frontmatter exists in staging
    card_text = (stage_dir / "README.md").read_text(encoding="utf-8")
    referenced_pqs = sorted(set(re.findall(r"path:\s*(parquet/[a-z0-9_]+\.parquet)", card_text)))
    staged_pq_names = sorted(f"parquet/{p.name}" for p in (stage_dir / "parquet").glob("*.parquet"))
    if referenced_pqs != staged_pq_names:
        raise RuntimeError(
            f"Hugging Face README.md config mismatch: card references {referenced_pqs}, staged has {staged_pq_names}"
        )

    # 5. Write an HF-scoped release_manifest.json containing ONLY the artifacts present in this HF repo
    hf_artifacts = {
        str(item["path"]): {"bytes": item["bytes"], "sha256": item["sha256"]}
        for item in sorted(staged_files, key=lambda x: str(x["path"]))
    }
    hf_manifest = {
        "dataset_version": DATASET_VERSION,
        "engine_version": __version__,
        "built_at_utc": manifest.get("built_at_utc", ""),
        "license": DATA_LICENSE,
        "repository_scope": "huggingface_dataset",
        "target_repo_id": target_repo_id,
        "table_row_counts": manifest.get("table_row_counts", {}),
        "artifact_count": len(hf_artifacts),
        "artifacts": hf_artifacts,
    }
    hf_manifest_path = stage_dir / "release_manifest.json"
    hf_manifest_path.write_text(json.dumps(hf_manifest, indent=2) + "\n", encoding="utf-8")
    staged_files.append({
        "path": "release_manifest.json",
        "bytes": hf_manifest_path.stat().st_size,
        "sha256": sha256_file(hf_manifest_path),
    })

    total_bytes = sum(int(f["bytes"]) for f in staged_files)
    return {
        "dataset_version": DATASET_VERSION,
        "target_repo_id": target_repo_id,
        "file_count": len(staged_files),
        "parquet_count": len(pq_files),
        "csv_count": len(csv_files),
        "total_bytes": total_bytes,
        "files": staged_files,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and publish Access Lag Atlas to Hugging Face Datasets.")
    parser.add_argument(
        "--repo-id",
        default=None,
        help=f"Target Hugging Face dataset repository ID (default: $HF_DATASET_REPO, <authenticated-user>/lag-atlas, or {DEFAULT_HF_REPO}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Stage and SHA-256-verify all files locally without uploading to Hugging Face Hub.",
    )
    parser.add_argument(
        "--private",
        action="store_true",
        help="Create the target Hugging Face dataset repository as private (default: public).",
    )
    parser.add_argument(
        "--tag",
        default=f"v{DATASET_VERSION}",
        help="Git tag to apply on the Hugging Face dataset repository after upload.",
    )
    parser.add_argument(
        "--commit-message",
        default=f"Release Access Lag Atlas v{DATASET_VERSION} (30 products x 28 countries, 4 modalities)",
        help="Commit message for the Hugging Face Hub upload.",
    )
    args = parser.parse_args(argv)

    explicit_repo = args.repo_id or os.environ.get("HF_DATASET_REPO", "").strip() or None

    if args.dry_run:
        target_repo = explicit_repo or DEFAULT_HF_REPO
        with tempfile.TemporaryDirectory(prefix="lag-atlas-hf-") as tmp:
            stage_dir = pathlib.Path(tmp)
            summary = stage_dataset(stage_dir, target_repo_id=target_repo)
            print(
                f"Staged Access Lag Atlas v{summary['dataset_version']} for Hugging Face Datasets ({target_repo}): "
                f"{summary['file_count']} files ({summary['parquet_count']} Parquet + {summary['csv_count']} CSV tables, "
                f"{summary['total_bytes']:,} bytes) — SHA-256, Croissant 1.0, DataPackage & YAML config parity verified."
            )
            for item in summary["files"]:
                print(f"  [OK] {item['path']:<34} {item['bytes']:>9,} B  sha256={item['sha256'][:12]}...")
            print(
                "\nDry-run passed. To publish live under your personal Hugging Face account, export a write HF_TOKEN and run:\n"
                "  HF_TOKEN=hf_... uv run --no-project --with huggingface_hub python3 scripts/publish_hf.py"
            )
        return 0

    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if not token:
        print(
            "ERROR: HF_TOKEN environment variable is not set.\n"
            "Create a write token at https://huggingface.co/settings/tokens and run:\n"
            "  HF_TOKEN=hf_... uv run --no-project --with huggingface_hub python3 scripts/publish_hf.py",
            file=sys.stderr,
        )
        return 2

    try:
        from huggingface_hub import HfApi  # type: ignore
    except ImportError:
        print(
            "ERROR: huggingface_hub is not installed. Run via uv:\n"
            "  HF_TOKEN=hf_... uv run --no-project --with huggingface_hub python3 scripts/publish_hf.py",
            file=sys.stderr,
        )
        return 2

    api = HfApi(token=token)
    who = api.whoami()
    username = str(who.get("name") or "").strip()
    print(f"Authenticated to Hugging Face Hub as: {username or 'unknown'}")

    target_repo = explicit_repo or (f"{username}/lag-atlas" if username else DEFAULT_HF_REPO)
    if "/" not in target_repo and username:
        target_repo = f"{username}/{target_repo}"
    print(f"Target Hugging Face dataset repository: {target_repo}")

    with tempfile.TemporaryDirectory(prefix="lag-atlas-hf-") as tmp:
        stage_dir = pathlib.Path(tmp)
        summary = stage_dataset(stage_dir, target_repo_id=target_repo)
        print(
            f"Staged {summary['file_count']} verified artifacts ({summary['total_bytes']:,} bytes) for {target_repo}."
        )

        api.create_repo(
            repo_id=target_repo,
            repo_type="dataset",
            private=args.private,
            exist_ok=True,
        )
        commit_info = api.upload_folder(
            folder_path=str(stage_dir),
            repo_id=target_repo,
            repo_type="dataset",
            commit_message=args.commit_message,
            delete_patterns=["parquet/*.parquet", "csv/*.csv"],
        )
        print(f"Uploaded dataset to https://huggingface.co/datasets/{target_repo}")
        if getattr(commit_info, "commit_url", None):
            print(f"Commit URL: {commit_info.commit_url}")

        if args.tag:
            try:
                api.create_tag(
                    repo_id=target_repo,
                    repo_type="dataset",
                    tag=args.tag,
                    tag_message=args.commit_message,
                    exist_ok=True,
                )
                print(f"Tagged dataset revision: {args.tag}")
            except Exception as exc:
                print(f"Warning: could not apply tag {args.tag} ({exc})", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
