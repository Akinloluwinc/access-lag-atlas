"""Download the WHO immunization data portal's vaccine introduction export.

Source page: https://immunizationdata.who.int/global?topic=Vaccine-introduction
Saves sources/who_intro/<date>/vaccine-introduction-data.xlsx

Usage: python3 scripts/fetch_who_intro.py [--date YYYY-MM-DD] [--refresh]
"""
from __future__ import annotations

import argparse

from atlas_fetch import SOURCES, fetch, today

URL = ("https://srhdpeuwpubsa-geecgzbpd5h0fueu.z01.azurefd.net"
       "/whdh/WIISE/export/vaccine-introduction-data.xlsx")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", default=today(), help="snapshot folder name (default: today, UTC)")
    parser.add_argument("--refresh", action="store_true", help="download again even if the file exists")
    args = parser.parse_args()
    out = SOURCES / "who_intro" / args.date / "vaccine-introduction-data.xlsx"
    return 0 if fetch(URL, out, skip_existing=not args.refresh) else 1


if __name__ == "__main__":
    raise SystemExit(main())
