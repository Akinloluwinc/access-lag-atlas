"""Download UNICEF Supply Division's published vaccine price files for the pilot vaccines.

UNICEF publishes, per vaccine, the price per dose it was awarded by each
supplier for each calendar year (https://www.unicef.org/supply/vaccines-pricing-data).
The file names change with every update, so the current files are found on the
index pages instead of being hard-coded.

Saved under sources/unicef_prices/<date>/:
  pcv.pdf, rota.pdf, hpv.pdf, meningococcal.pdf, malaria.pdf
                        the current price files
  rota_2017_edition.pdf the rotavirus file as updated on 10 May 2017, from the
                        Portuguese web archive (arquivo.pt); the current file
                        starts in 2017 and no longer lists RotaTeq
  hpv_market_note_2020.pdf
                        UNICEF's HPV vaccine market note of October 2020, from
                        the same archive; its Table 2 gives the Gavi price of
                        the 2013 awards, which the current HPV price file
                        (2020 on) no longer shows

Usage: python3 scripts/fetch_unicef_prices.py [--date YYYY-MM-DD] [--refresh]
"""
from __future__ import annotations

import argparse
import re

from atlas_fetch import SOURCES, fetch, today

SITE = "https://www.unicef.org"
INDEX = f"{SITE}/supply/vaccines-pricing-data"
LINK = re.compile(r'href="(/supply/media/\d+/file/[^"]+\.pdf)"', re.I)
CURRENT = {  # saved name -> pattern in the file name on the index pages
    "pcv.pdf": r"/PCV-",
    "rota.pdf": r"/Rota-",
    "hpv.pdf": r"/HPV-",
    "meningococcal.pdf": r"/Mening",
    "malaria.pdf": r"/Malaria-",
    "typhoid.pdf": r"/Typhoid-",
}
ARCHIVED = {
    "rota_2017_edition.pdf":
        "https://arquivo.pt/wayback/20191121083223id_/https://www.unicef.org/supply/files/Rotavaccine.pdf",
    "hpv_market_note_2020.pdf":
        "https://arquivo.pt/wayback/20231107110411id_/https://www.unicef.org/supply/media/5406/file/"
        "Human-Papillomavirus-Vaccine-Market-Update-October2020.pdf",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", default=today(), help="snapshot folder name (default: today, UTC)")
    parser.add_argument("--refresh", action="store_true", help="download again even if the file exists")
    args = parser.parse_args()

    out = SOURCES / "unicef_prices" / args.date
    links = set()
    for page in range(3):  # the list runs over several pages
        index = fetch(f"{INDEX}?page={page}", out / f"index_{page}.html", skip_existing=not args.refresh)
        if index is not None:
            links.update(LINK.findall(index.read_text(encoding="utf-8", errors="replace")))
    failed = 0
    for name, pattern in CURRENT.items():
        hits = sorted(link for link in links if re.search(pattern, link, re.I))
        if len(hits) != 1:
            print(f"  FAILED {name}: {len(hits)} links on the index pages match {pattern!r}; the page layout may have changed")
            failed += 1
            continue
        failed += fetch(SITE + hits[0], out / name, skip_existing=not args.refresh) is None
    for name, url in ARCHIVED.items():
        failed += fetch(url, out / name, timeout=180, skip_existing=not args.refresh) is None
    print(f"{failed} download(s) failed" if failed else "all downloads succeeded")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
