"""Save archived copies of the web pages and articles cited in data/sources.csv.

A source first read through a web reader has archived_copy "none yet". This
script downloads each such URL into sources/web/<date>/<source_id>.<ext>, logs
it in sources/manifest.csv, and fills in that row's archived_copy and
access_method in data/sources.csv. Every other line of the file is kept byte
for byte.

Run it from an environment that can reach the sites (the "Lag Atlas" cloud
environment; the built-in one is blocked). A page that refuses scripts is
reported and left as "none yet"; do not work around the refusal.

Usage: python3 scripts/fetch_web_sources.py [--dry-run] [source_id ...]
"""
from __future__ import annotations

import argparse
import csv
import io

from atlas_fetch import REPO, SOURCES, _read_manifest, _write_manifest, fetch, today

SOURCES_CSV = REPO / "data" / "sources.csv"
# Text of the "please wait" pages that bot checks serve instead of the real page,
# sometimes with a success status (PubMed answers 203).
CHALLENGE_MARKERS = ("<title>just a moment", "checking your browser", "verify you are human",
                     "enable javascript and cookies to continue")


def refused(dest) -> str:
    """Why a saved download is not the page itself, or '' if it looks real."""
    rel = dest.relative_to(REPO).as_posix()
    status = next((m["http_status"] for m in _read_manifest() if m["path"] == rel), "")
    if str(status) != "200":
        return f"HTTP {status}"
    head = dest.read_bytes()[:20000].decode("utf-8", "ignore").lower()
    marker = next((m for m in CHALLENGE_MARKERS if m in head), "")
    return f"bot check page ({marker!r})" if marker else ""


def discard(dest) -> None:
    """Delete a refused download and its manifest entry."""
    rel = dest.relative_to(REPO).as_posix()
    _write_manifest([m for m in _read_manifest() if m["path"] != rel])
    dest.unlink(missing_ok=True)


def as_pdf(dest):
    """Rename a download that is a PDF but came from an address without .pdf (Gavi's
    document library answers with the file itself). Returns the path to use."""
    if dest.suffix == ".pdf" or dest.read_bytes()[:5] != b"%PDF-":
        return dest
    new = dest.with_suffix(".pdf")
    old_rel, new_rel = dest.relative_to(REPO).as_posix(), new.relative_to(REPO).as_posix()
    dest.replace(new)
    manifest = _read_manifest()
    for m in manifest:
        if m["path"] == old_rel:
            m["path"] = new_rel
    _write_manifest(manifest)
    return new


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ids", nargs="*", help="only these source_ids (default: every source without a copy)")
    ap.add_argument("--dry-run", action="store_true", help="list what would be downloaded")
    args = ap.parse_args()

    lines = SOURCES_CSV.read_text(encoding="utf-8").split("\n")
    header = next(csv.reader([lines[0]]))
    records = [(i, dict(zip(header, next(csv.reader([line]))))) for i, line in enumerate(lines[1:], 1) if line]
    todo = [(i, r) for i, r in records
            if r["archived_copy"].strip() in ("", "none yet") and r["url"].startswith("http")
            and (not args.ids or r["source_id"] in args.ids)]
    print(f"{len(todo)} sources without an archived copy")
    if args.dry_run:
        for _, r in todo:
            print(f"  {r['source_id']}: {r['url']}")
        return 0

    date, saved = today(), 0
    for i, r in todo:
        ext = "pdf" if r["url"].lower().split("?")[0].endswith(".pdf") else "html"
        dest = SOURCES / "web" / date / f"{r['source_id']}.{ext}"
        if fetch(r["url"], dest, skip_existing=False) is None:
            continue
        refusal = refused(dest)
        if refusal:
            discard(dest)
            print(f"  REFUSED {r['source_id']}: {refusal}; left as none yet")
            continue
        dest = as_pdf(dest)
        r["archived_copy"] = dest.relative_to(REPO).as_posix()
        r["access_method"] = f"{r['access_method'].split(';')[0]}; raw copy saved {date} (scripts/fetch_web_sources.py)"
        buf = io.StringIO()
        csv.writer(buf, lineterminator="").writerow([r[h] for h in header])
        lines[i] = buf.getvalue()
        saved += 1
        SOURCES_CSV.write_text("\n".join(lines), encoding="utf-8")  # after each file, so a crash loses nothing
    print(f"saved {saved} of {len(todo)}")
    return 0 if saved == len(todo) else 1


if __name__ == "__main__":
    raise SystemExit(main())
