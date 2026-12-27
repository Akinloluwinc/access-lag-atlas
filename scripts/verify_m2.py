"""Check every WHO prequalification date (M2) in data/milestones.csv against
the raw WHO files saved by fetch_who_pq.py.

Three independent raw sources are read for each product:
  fvp    finished_vaccine_products.csv  (matched on WHO Product ID)
  list   prequalified_vaccines.csv      (matched on commercial name)
  pages  product_pages/*.html           ("Effective Date" on each product page)

For each source the earliest date across the product's presentations is
compared with the dataset date. Verdicts:
  confirmed  at least one raw source agrees and none disagrees
  conflict   at least one raw source gives a different earliest date
  unchecked  no raw source had the product

Writes data/checks/m2_verification.csv. With --apply it also updates the
confidence and notes of the M2 rows in data/milestones.csv (dates, evidence
and source ids are never changed) and registers the raw files in
data/sources.csv.

With --only, --apply touches the M2 rows of the named products alone; every
product is still checked and written to the check file. Use it when products are
added, so that rows checked against an earlier snapshot keep their notes.

Usage: python3 scripts/verify_m2.py [--snapshot YYYY-MM-DD] [--apply]
           [--only PRODUCT_ID ...] [--milestones PATH] [--sources-csv PATH]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import io
import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from atlas.registry import vaccine_who_pq_list_names
from fetch_who_pq import PRODUCT_PAGES

RAW_ROOT = REPO / "sources" / "who_pq"
CHECK_FILE = REPO / "data" / "checks" / "m2_verification.csv"

# Commercial names as they appear in prequalified_vaccines.csv (from registry/products.json).
LIST_NAMES = vaccine_who_pq_list_names()
RAW_SOURCE_IDS = {
    "fvp": "who_pq_fvp_raw",
    "list": "who_pq_list_raw",
    "pages": "who_pq_pages_raw",
}
NOTE_MARK = "Raw check"


def parse_date(text: str) -> dt.date:
    text = text.strip()
    for fmt in ("%b %d, %Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unrecognised date: {text!r}")


def read_csv(path: pathlib.Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(fh)]


def fvp_presentations(snapshot: pathlib.Path, product_ids: list[str]):
    """(found, missing_ids): found is a list of (date, label) from the FVP export."""
    found, seen = [], set()
    for row in read_csv(snapshot / "finished_vaccine_products.csv"):
        pid = row["WHO Product ID"]
        if pid in product_ids and pid not in seen:  # export repeats a row per attached file
            seen.add(pid)
            label = f"{pid} {row['Commercial Name']} {row['Presentation']} x{row['No. of doses']}"
            found.append((parse_date(row["Date of Prequalification"]), label))
    return found, [p for p in product_ids if p not in seen]


def list_presentations(snapshot: pathlib.Path, names: list[str]):
    found = []
    for row in read_csv(snapshot / "prequalified_vaccines.csv"):
        if row["Commercial Name"] in names:
            label = f"{row['Commercial Name']} {row['Presentation']} x{row['No. of doses']}"
            found.append((parse_date(row["Date of Prequalification"]), label))
    return found


def page_fields(path: pathlib.Path) -> dict:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", text, flags=re.S)
    lines = [ln.strip() for ln in html.unescape(re.sub(r"<[^>]+>", "\n", text)).split("\n")]
    lines = [ln for ln in lines if ln]
    fields = {}
    for label in ("Commercial Name", "Manufacturer", "Responsible NRA", "Prequalification Status",
                  "Effective Date", "Presentation", "Number of Doses"):
        if label in lines:
            fields[label] = lines[lines.index(label) + 1]
    return fields


def page_presentations(snapshot: pathlib.Path, slugs: list[str]):
    found = []
    for slug in slugs:
        path = snapshot / "product_pages" / f"{slug}.html"
        if not path.exists():
            continue
        f = page_fields(path)
        if "Effective Date" in f:
            label = f"{slug}: {f.get('Commercial Name', '?')} {f.get('Presentation', '?')} x{f.get('Number of Doses', '?')}"
            found.append((parse_date(f["Effective Date"]), label))
    return found


def check(snapshot: pathlib.Path, milestones: list[dict], products: dict) -> list[dict]:
    results = []
    for row in milestones:
        if row["milestone_code"] != "M2" or not row["date"]:
            continue
        pid = row["product_id"]
        dataset_date = parse_date(row["date"])
        who_ids = [x for x in products[pid]["who_product_ids"].split(";") if x]
        fvp, fvp_missing = fvp_presentations(snapshot, who_ids)
        per_source = {
            "fvp": fvp,
            "list": list_presentations(snapshot, LIST_NAMES.get(pid, [])),
            "pages": page_presentations(snapshot, PRODUCT_PAGES.get(pid, [])),
        }
        out = {"product_id": pid, "dataset_date": row["date"], "snapshot": snapshot.name}
        agree, disagree = [], []
        for key, found in per_source.items():
            if not found:
                out[f"{key}_earliest"], out[f"{key}_match"], out[f"{key}_row"] = "", "absent", ""
                continue
            earliest, label = min(found)
            out[f"{key}_earliest"], out[f"{key}_row"] = earliest.isoformat(), label
            if earliest == dataset_date:
                out[f"{key}_match"] = "yes"
                agree.append(key)
            elif key == "fvp" and fvp_missing and earliest > dataset_date:
                # the export lacks one of the product's WHO IDs, so it cannot show the earliest date
                out[f"{key}_match"] = "incomplete"
            else:
                out[f"{key}_match"] = "no"
                disagree.append(key)
        out["fvp_missing_ids"] = ";".join(fvp_missing)
        out["verdict"] = "conflict" if disagree else ("confirmed" if agree else "unchecked")
        names = {"fvp": "finished-products CSV export", "list": "prequalified-vaccines list CSV export",
                 "pages": "product pages"}
        parts = []
        for key in ("fvp", "list", "pages"):
            if out[f"{key}_match"] == "absent":
                parts.append(f"{names[key]}: not listed")
            elif out[f"{key}_match"] == "incomplete":
                parts.append(f"{names[key]}: {out['fvp_missing_ids']} not listed")
            else:
                parts.append(f"{names[key]}: {out[f'{key}_earliest']} ({out[f'{key}_row']})")
        out["summary"] = "; ".join(parts)
        results.append(out)
    return results


def write_check_file(results: list[dict]) -> None:
    CHECK_FILE.parent.mkdir(parents=True, exist_ok=True)
    fields = ["product_id", "dataset_date", "verdict", "fvp_earliest", "fvp_match", "fvp_row",
              "fvp_missing_ids", "list_earliest", "list_match", "list_row", "pages_earliest",
              "pages_match", "pages_row", "snapshot", "summary"]
    with CHECK_FILE.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)


def split_at_field(line: str, index: int) -> int:
    """Offset in a CSV line where field number `index` (0-based) starts."""
    in_quotes, field = False, 0
    for pos, ch in enumerate(line):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == "," and not in_quotes:
            field += 1
            if field == index:
                return pos + 1
    raise ValueError("line has too few fields")


def csv_line(values: list[str]) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow(values)
    return buf.getvalue()


def apply(results: list[dict], milestones_path: pathlib.Path, sources_path: pathlib.Path,
          snapshot: pathlib.Path) -> None:
    """Update confidence and notes of M2 rows only.

    The file is re-read just before writing. Every other line, and the first
    eight fields of the M2 lines, are kept byte for byte, so rows that someone
    else is editing are never rewritten.
    """
    by_product = {r["product_id"]: r for r in results}
    text = milestones_path.read_text(encoding="utf-8")
    lines = text.split("\n")
    header = next(csv.reader([lines[0]]))
    i_conf, i_notes = header.index("confidence"), header.index("notes")
    if (i_conf, i_notes) != (len(header) - 2, len(header) - 1):
        raise SystemExit("confidence and notes must be the last two columns")
    for n, line in enumerate(lines[1:], start=1):
        if not line.strip():
            continue
        row = dict(zip(header, next(csv.reader([line]))))
        r = by_product.get(row["product_id"])
        if row["milestone_code"] != "M2" or r is None:
            continue
        notes = re.sub(rf"\s*{NOTE_MARK} .*$", "", row["notes"])           # drop an earlier check note
        notes = re.sub(r"\s*Verify against raw CSV\.?", "", notes).strip()
        confidence = row["confidence"]
        if r["verdict"] == "confirmed":
            confidence = "high"
            check_note = f"{NOTE_MARK} {r['snapshot']}: confirmed in raw WHO files ({r['summary']})."
        elif r["verdict"] == "conflict":
            confidence = "medium"
            check_note = (f"{NOTE_MARK} {r['snapshot']}: CONFLICT between raw WHO files ({r['summary']}). "
                          "The method takes the earliest presentation; date left unchanged pending a decision.")
        else:
            check_note = f"{NOTE_MARK} {r['snapshot']}: product not found in raw WHO files."
        keep = line[:split_at_field(line, i_conf)]
        lines[n] = keep + csv_line([confidence, f"{notes} {check_note}".strip()])
    milestones_path.write_text("\n".join(lines), encoding="utf-8")

    base = "https://extranet.who.int/prequal/vaccines"
    rel = snapshot.relative_to(REPO).as_posix()
    raw_rows = [
        (RAW_SOURCE_IDS["fvp"], "Finished vaccine products: raw CSV export",
         f"{base}/prequalified/finished-vaccine-products/export?page&_format=csv",
         f"{rel}/finished_vaccine_products.csv"),
        (RAW_SOURCE_IDS["list"], "Prequalified vaccines: raw CSV export",
         f"{base}/prequalified/export?page&_format=csv", f"{rel}/prequalified_vaccines.csv"),
        (RAW_SOURCE_IDS["pages"], "Product pages of the pilot vaccines: raw HTML",
         f"{base}/p/<slug>", f"{rel}/product_pages/"),
    ]
    s_text = sources_path.read_text(encoding="utf-8")
    have = {r["source_id"] for r in csv.DictReader(s_text.splitlines())}
    s_header = next(csv.reader([s_text.split("\n")[0]]))
    additions = ""
    for sid, title, url, copy in raw_rows:
        if sid in have:
            continue
        new = {"source_id": sid, "publisher": "WHO", "title": title, "url": url,
               "retrieved_on": snapshot.name,
               "access_method": "direct download (scripts/fetch_who_pq.py)", "archived_copy": copy}
        additions += csv_line([new[h] for h in s_header]) + "\n"
    if additions:
        if not s_text.endswith("\n"):
            s_text += "\n"
        sources_path.write_text(s_text + additions, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--snapshot", help="snapshot folder under sources/who_pq (default: latest)")
    parser.add_argument("--apply", action="store_true", help="update confidence and notes in milestones.csv")
    parser.add_argument("--only", nargs="+", metavar="PRODUCT_ID",
                        help="with --apply, update only the M2 rows of these products")
    parser.add_argument("--milestones", type=pathlib.Path, default=REPO / "data" / "milestones.csv")
    parser.add_argument("--sources-csv", type=pathlib.Path, default=REPO / "data" / "sources.csv")
    args = parser.parse_args()

    snapshots = sorted(p for p in RAW_ROOT.iterdir() if p.is_dir()) if RAW_ROOT.exists() else []
    if not snapshots:
        print("No raw WHO files found. Run scripts/fetch_who_pq.py first.")
        return 2
    snapshot = RAW_ROOT / args.snapshot if args.snapshot else snapshots[-1]

    products = {r["product_id"]: r for r in read_csv(REPO / "data" / "products.csv")}
    results = check(snapshot, read_csv(args.milestones), products)
    write_check_file(results)
    for r in results:
        print(f"{r['product_id']:<11} {r['dataset_date']}  {r['verdict']:<9}  {r['summary']}")
    if args.apply:
        chosen = [r for r in results if not args.only or r["product_id"] in args.only]
        apply(chosen, args.milestones, args.sources_csv, snapshot)
        print(f"updated {args.milestones} and {args.sources_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
