"""Read every table row out of the UNICEF Gavi shipment report PDFs.

Input:  sources/unicef_gavi/<snapshot>/*.pdf (saved by fetch_unicef_gavi.py)
Output: data/extracted/unicef_gavi_shipments.csv, one row per shipment line
        of every report, all countries and products, with the report file and
        page it came from. Nothing is de-duplicated: the reports overlap, and
        later steps take that into account.

The reports come in three layouts (2016 and 2023 onwards; 2017-2020; 2019-2022).
Columns are recognised from each table's own header row, not from positions.

Needs pdfplumber (see requirements.txt).

Usage: python3 scripts/parse_unicef_gavi.py [--snapshot YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
RAW_ROOT = REPO / "sources" / "unicef_gavi"
OUT = REPO / "data" / "extracted" / "unicef_gavi_shipments.csv"

FIELDS = [
    "report_file", "page", "country", "product_raw", "vaccine_group", "gavi_approval_year",
    "approval_code", "funding", "po_status", "actual_delivery_date", "planned_delivery_month",
    "quantity_doses", "po_create_date", "order_status", "activity_type", "date_column_label",
    "parse_note",
]


def clean(cell) -> str:
    return re.sub(r"\s+", " ", cell or "").strip()


def classify(header: str) -> str | None:
    """Map a header cell to a canonical field name."""
    h = header.lower()
    if not h:
        return None
    if "actual" in h:
        return "actual_delivery_date"
    if "planned" in h:
        return "planned_delivery_month"
    if "po create" in h:
        return "po_create_date"
    if "country" in h:
        return "country"
    if h == "month":
        return "month_label"
    if "approval year" in h:
        return "gavi_approval_year"
    if "approval code" in h or "business key" in h:
        return "approval_code"
    if "non gavi" in h or "funding channel" in h:
        return "funding"
    if "forecast" in h:
        return "po_status"
    if "order line status" in h:
        return "order_status"
    if "activity" in h:
        return "activity_type"
    if "vaccine group" in h:
        return "vaccine_group"
    if "product" in h or "material" in h:
        return "product_raw"
    if "wbs" in h:
        return "wbs"
    if "quantity" in h or h == "total":
        return "quantity_doses"
    return None


def iso_date(text: str) -> tuple[str, str]:
    """Return (ISO date, note). Raises ValueError when the text is not a date."""
    text = text.replace(" ", "")
    if not text:
        return "", ""
    note = ""
    if re.fullmatch(r"4\d{4}", text):
        # an Excel day number left unformatted in the report (e.g. 44092 = 2020-09-18)
        value = dt.date(1899, 12, 30) + dt.timedelta(days=int(text))
        note = f"date read from Excel day number {text}"
    else:
        for fmt in ("%d/%m/%Y", "%d.%m.%Y"):
            try:
                value = dt.datetime.strptime(text, fmt).date()
                break
            except ValueError:
                pass
        else:
            raise ValueError(text)
    if not 2015 <= value.year <= dt.date.today().year + 1:
        raise ValueError(text)  # e.g. a mistyped year
    return value.isoformat(), note


def parse_pdf(path: pathlib.Path) -> tuple[list[dict], list[str]]:
    import pdfplumber  # imported here so --help works without it

    rows, problems = [], []
    colmap: list[str | None] | None = None
    date_label = ""
    with pdfplumber.open(path) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            for table in page.extract_tables():
                for raw in table:
                    cells = [clean(c) for c in raw]
                    if any(c.lower() in ("country", "receiving country") for c in cells):
                        new_map = [classify(c) for c in cells]
                        # A page can repeat the main header above a table that has its own,
                        # wider header (2016 report, India section). Keep the better fit.
                        keeps_current = (colmap is not None and len(new_map) == len(colmap)
                                         and sum(f is not None for f in new_map) < sum(f is not None for f in colmap))
                        if not keeps_current:
                            colmap = new_map
                            date_label = next(c for c, f in zip(cells, colmap) if f == "actual_delivery_date")
                        continue
                    filled = [c for c in cells if c]
                    if len(filled) <= 1:
                        continue  # title or blank line
                    if colmap is None or len(cells) != len(colmap):
                        problems.append(f"{path.name} p{page_no}: unexpected row shape {cells}")
                        continue
                    rec = {f: c for f, c in zip(colmap, cells) if f}
                    if any(c.endswith("Total") for c in cells[:3]):
                        continue  # subtotal line
                    if not rec.get("country") or not rec.get("product_raw"):
                        problems.append(f"{path.name} p{page_no}: no country or product {cells}")
                        continue
                    notes = []
                    for field in ("actual_delivery_date", "po_create_date"):
                        try:
                            rec[field], note = iso_date(rec.get(field, ""))
                            if note:
                                notes.append(note)
                        except ValueError:
                            # a typo in the report itself: keep the row, leave the date empty
                            notes.append(f"unreadable {field} in report: {rec[field]!r}")
                            rec[field] = ""
                    qty = re.sub(r"[ ,]", "", rec.get("quantity_doses", ""))
                    if qty.isdigit():
                        rec["quantity_doses"] = qty
                    else:
                        if qty not in ("", "-"):
                            notes.append(f"unreadable quantity in report: {rec['quantity_doses']!r}")
                        rec["quantity_doses"] = ""
                    rec["parse_note"] = "; ".join(notes)
                    code = rec.get("approval_code", "")
                    if not rec.get("gavi_approval_year"):
                        # 2017-2022 layouts carry the approval year after a slash in the code
                        m = re.search(r"/(20\d\d)$", code)
                        rec["gavi_approval_year"] = m.group(1) if m else ""
                    rec["report_file"], rec["page"], rec["date_column_label"] = path.name, page_no, date_label
                    rows.append({f: rec.get(f, "") for f in FIELDS})
    return rows, problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--snapshot", help="snapshot folder under sources/unicef_gavi (default: latest)")
    args = parser.parse_args()
    # A wave can save the list page alone, so a folder counts only if it holds the PDFs.
    snapshots = sorted(p for p in RAW_ROOT.iterdir() if any(p.glob("*.pdf"))) if RAW_ROOT.exists() else []
    if not snapshots:
        print("No shipment PDFs found. Run scripts/fetch_unicef_gavi.py first.")
        return 2
    snapshot = RAW_ROOT / args.snapshot if args.snapshot else snapshots[-1]

    all_rows, all_problems = [], []
    for pdf_path in sorted(snapshot.glob("*.pdf")):
        rows, problems = parse_pdf(pdf_path)
        dated = sum(1 for r in rows if r["actual_delivery_date"])
        print(f"{pdf_path.name:<36} {len(rows):>5} rows, {dated:>5} with a delivery date, {len(problems)} problem(s)")
        all_rows += rows
        all_problems += problems
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"wrote {len(all_rows)} rows to {OUT.relative_to(REPO)}")
    for p in all_problems:
        print("PROBLEM", p, file=sys.stderr)
    for r in all_rows:
        if r["parse_note"]:
            print(f"NOTE {r['report_file']} p{r['page']} {r['country']} {r['product_raw']}: {r['parse_note']}")
    return 1 if all_problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
