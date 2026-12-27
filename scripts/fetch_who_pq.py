"""Download the raw WHO prequalified-vaccine files.

Saves, under sources/who_pq/<date>/:
  finished_vaccine_products.csv  WHO export with WHO Product IDs (FVP-P-nnn)
  prequalified_vaccines.csv      WHO export of the current product list
  product_pages/<slug>.html      the WHO product page of each pilot presentation

Usage: python3 scripts/fetch_who_pq.py [--date YYYY-MM-DD] [--refresh]
"""
from __future__ import annotations

import argparse
import pathlib
import sys

_REPO = pathlib.Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from atlas.registry import vaccine_who_pq_pages
from atlas_fetch import SOURCES, fetch, today

BASE = "https://extranet.who.int/prequal/vaccines"
EXPORTS = {
    "finished_vaccine_products.csv": f"{BASE}/prequalified/finished-vaccine-products/export?page&_format=csv",
    "prequalified_vaccines.csv": f"{BASE}/prequalified/export?page&_format=csv",
}
# WHO product-page slugs loaded declaratively from registry/products.json.
PRODUCT_PAGES = vaccine_who_pq_pages()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", default=today(), help="snapshot folder name (default: today, UTC)")
    parser.add_argument("--refresh", action="store_true", help="download again even if the file exists")
    args = parser.parse_args()

    out = SOURCES / "who_pq" / args.date
    failed = 0
    for name, url in EXPORTS.items():
        failed += fetch(url, out / name, skip_existing=not args.refresh) is None
    for slugs in PRODUCT_PAGES.values():
        for slug in slugs:
            failed += fetch(f"{BASE}/p/{slug}", out / "product_pages" / f"{slug}.html",
                            skip_existing=not args.refresh) is None
    print(f"{failed} download(s) failed" if failed else "all downloads succeeded")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
