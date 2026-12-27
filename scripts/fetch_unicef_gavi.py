"""Download the UNICEF Supply Division "Gavi shipment reports" (PDF, 2016 on).

The index page lists one PDF per reporting period. This script saves the
index page and every PDF it links to under sources/unicef_gavi/<date>/.

Usage: python3 scripts/fetch_unicef_gavi.py [--date YYYY-MM-DD] [--refresh]
"""
from __future__ import annotations

import argparse
import re

from atlas_fetch import SOURCES, fetch, today

SITE = "https://www.unicef.org"
INDEX = f"{SITE}/supply/documents/gavi-shipment-reports"
LINK = re.compile(r'href="(/supply/[^"]*shipments?[^"]*\.pdf)"', re.I)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", default=today(), help="snapshot folder name (default: today, UTC)")
    parser.add_argument("--refresh", action="store_true", help="download again even if the file exists")
    args = parser.parse_args()

    out = SOURCES / "unicef_gavi" / args.date
    index = fetch(INDEX, out / "index.html", skip_existing=not args.refresh)
    if index is None:
        print("could not read the index page")
        return 1
    links = sorted(set(LINK.findall(index.read_text(encoding="utf-8", errors="replace"))))
    if not links:
        print("no shipment PDFs found on the index page; the page layout may have changed")
        return 1
    failed = 0
    for link in links:
        name = link.rsplit("/", 1)[-1].replace(".pdf.pdf", ".pdf")
        failed += fetch(SITE + link, out / name, skip_existing=not args.refresh) is None
    print(f"{len(links)} report(s) listed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
