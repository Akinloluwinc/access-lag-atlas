"""Read the National Drug Register of Uganda (human medicines) from its PDF
editions into one CSV per edition, and compare editions.

Uganda's National Drug Authority (NDA) publishes the register only as PDF
files exported from Excel, behind a browser check that blocks scripts, so the
PDFs were downloaded by hand and saved unmodified under
sources/registers/UGA/<edition>/ (see sources/manifest.csv).

Two layouts are handled:

  2022-02  one page holds every column; the registration date is printed in
           M/D/YYYY on the same line as the registration number.
  2024-04  Excel printed the first 9 columns on pages 1-724 and PACK SIZE plus
           REGISTRATION DATE on pages 725-1448, in the same row order and at
           the same row heights. A row on page k is matched to the date on
           page k + 724 at the same height. Dates are mostly DD/MM/YYYY, with
           some M/D/YYYY (for example 12/13/2023).

Dates of 1 July (7/1/YYYY in 2022, 01/07/YYYY in 2024) are kept as the year
only. They cover 57% of entries (2,452 of 4,292 in 2024), almost all registered
in 2017 or earlier, and are a placeholder for records where only the year is
known (1 July is also the start of Uganda's July-June financial year). From
2018 the register gives real days.

Outputs
  data/extracted/uga_register_<edition>.csv   one row per registration number
  data/checks/uga_register_editions.csv       per number in both editions:
                                               same date or not

Needs pdfplumber (see requirements.txt). Takes about 90 seconds for both editions.

Usage: python3 scripts/extract_uga_register.py [EDITION ...]   (default: all)
"""
from __future__ import annotations

import csv
import pathlib
import re
import sys

import pdfplumber

REPO = pathlib.Path(__file__).resolve().parent.parent
RAW = REPO / "sources" / "registers" / "UGA"
OUT = REPO / "data" / "extracted"
CHECKS = REPO / "data" / "checks"

REG_RE = re.compile(r"^NDA/MAL/HDP/\d+$")
DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")

FIELDS = ["reg_no", "license_holder", "local_technical_representative", "name", "generic", "strength",
          "manufacturer", "country", "dosage_form", "pack_size", "registration_date_raw",
          "registration_date", "date_precision", "date_note", "page"]

# Column left edges in points, read from each layout's header row.
COLS_2024_A = [("reg_no", 0), ("license_holder", 135), ("local_technical_representative", 206), ("name", 272),
               ("generic", 319), ("strength", 392), ("manufacturer", 449), ("country", 524),
               ("dosage_form", 594)]
COLS_2024_B = [("pack_size", 0), ("registration_date_raw", 135)]
COLS_2022 = [("sn", 0), ("reg_no", 60), ("license_holder", 139), ("local_technical_representative", 205),
             ("name", 274), ("generic", 331), ("strength", 394), ("manufacturer", 444), ("country", 527),
             ("dosage_form", 575), ("pack_size", 641), ("registration_date_raw", 690)]


def column(x0: float, cols: list[tuple[str, float]]) -> str:
    name = cols[0][0]
    for col, edge in cols:
        if x0 >= edge - 0.5:
            name = col
    return name


def is_header(words: list[dict]) -> float:
    """Return the bottom of the column header block on this page, or 0."""
    tops = [w["top"] for w in words if w["text"] in ("REGISTRATION", "NUMBER", "DATE", "REPRESENTATIVE")
            and w["top"] < 160]
    labels = {w["text"] for w in words if w["top"] < 160}
    if {"REGISTRATION", "HOLDER"} <= labels or {"PACK", "SIZE", "REGISTRATION"} <= labels:
        return max(tops) + 6
    return 0.0


def column_words(page, cols: list[tuple[str, float]], top_min: float) -> list[dict]:
    """Words of each column band, read separately so that text in touching cells
    is not run together (for example a brand name and the generic name)."""
    out = []
    edges = [edge for _, edge in cols] + [page.width + 1]
    for i, (name, edge) in enumerate(cols):
        band = (max(0.0, edge - 0.5), 0, min(float(page.width), edges[i + 1] - 0.5), page.height)
        for w in page.within_bbox(band).extract_words():
            if w["top"] >= top_min:
                w["col"] = name
                out.append(w)
    return out


def rows_on_page(words: list[dict], anchors: list[float]) -> list[dict]:
    """Split a page's words into rows that start at each anchor height."""
    out = []
    for i, top in enumerate(anchors):
        bottom = anchors[i + 1] if i + 1 < len(anchors) else 10_000
        cells: dict[str, list[tuple[float, float, str]]] = {}
        for w in words:
            if top - 1.5 <= w["top"] < bottom - 1.5:
                cells.setdefault(w["col"], []).append((round(w["top"]), w["x0"], w["text"]))
        out.append({k: " ".join(t for _, _, t in sorted(v)).replace("|", " ").strip() for k, v in cells.items()})
    for row in out:
        for k, v in row.items():
            row[k] = re.sub(r"\s+", " ", v)
    return out


def parse_date(raw: str, edition: str) -> tuple[str, str, str]:
    """Return (iso date or year, precision, note)."""
    m = DATE_RE.match(raw.strip())
    if not m:
        return "", "", "no date printed" if not raw.strip() else f"unreadable date {raw!r}"
    a, b, year = int(m.group(1)), int(m.group(2)), m.group(3)
    if not 1960 <= int(year) <= int(edition[:4]):
        return "", "", f"implausible year {year} as printed; probably a typo in the register"
    if edition.startswith("2022"):
        month, day, note = a, b, ""
    elif a > 12:
        day, month, note = a, b, ""
    elif b > 12:
        month, day, note = a, b, "printed month first"
    else:
        day, month, note = a, b, "day and month both 12 or less; read as DD/MM, the file's usual order"
    if (month, day) == (7, 1):
        return year, "year", "1 July placeholder; year only"
    return f"{year}-{month:02d}-{day:02d}", "day", note


def extract_2024(pdf_path: pathlib.Path) -> list[dict]:
    out = []
    with pdfplumber.open(pdf_path) as pdf:
        half = len(pdf.pages) // 2
        for k in range(half):
            left_page, right_page = pdf.pages[k], pdf.pages[k + half]
            left = column_words(left_page, COLS_2024_A, is_header(left_page.extract_words()))
            right = column_words(right_page, COLS_2024_B, is_header(right_page.extract_words()))
            anchors = sorted(w["top"] for w in left if w["col"] == "reg_no" and REG_RE.match(w["text"]))
            for a, b in zip(rows_on_page(left, anchors), rows_on_page(right, anchors)):
                out.append({**a, **b, "page": f"{k + 1}+{k + 1 + half}"})
    return out


def extract_2022(pdf_path: pathlib.Path) -> list[dict]:
    out = []
    with pdfplumber.open(pdf_path) as pdf:
        for k, page in enumerate(pdf.pages):
            # drop the repeated title line (top < 40) and, on page 1, the column header
            cut = max(40.0, is_header([w for w in page.extract_words() if w["top"] > 40]))
            words = column_words(page, COLS_2022, cut)
            anchors = sorted(w["top"] for w in words if w["col"] == "reg_no" and REG_RE.match(w["text"]))
            for row in rows_on_page(words, anchors):
                row.pop("sn", None)
                out.append({**row, "page": str(k + 1)})
    return out


def finish(rows: list[dict], edition: str) -> list[dict]:
    done = []
    for r in rows:
        raw = r.get("registration_date_raw", "")
        # the date column can also catch the tail of a wrapped pack size; keep the date token only
        dates = [t for t in raw.split() if DATE_RE.match(t)]
        if dates:
            extra = " ".join(t for t in raw.split() if not DATE_RE.match(t))
            if extra:
                r["pack_size"] = (r.get("pack_size", "") + " " + extra).strip()
            raw = dates[0]
        iso, precision, note = parse_date(raw if dates else "", edition)
        r.update(registration_date_raw=raw if dates else raw.strip(), registration_date=iso,
                 date_precision=precision, date_note=note)
        done.append({f: r.get(f, "") for f in FIELDS})
    return done


def write(path: pathlib.Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(argv: list[str]) -> int:
    editions = argv or sorted(p.name for p in RAW.iterdir() if p.is_dir())
    for edition in editions:
        pdfs = sorted((RAW / edition).glob("*.pdf"))
        if len(pdfs) != 1:
            print(f"{edition}: expected one PDF, found {len(pdfs)}")
            return 1
        rows = finish(extract_2022(pdfs[0]) if edition.startswith("2022") else extract_2024(pdfs[0]), edition)
        write(OUT / f"uga_register_{edition}.csv", rows, FIELDS)
        dated = sum(bool(r["registration_date"]) for r in rows)
        year_only = sum(r["date_precision"] == "year" for r in rows)
        print(f"{edition}: {len(rows)} entries, {dated} with a date ({year_only} year only), "
              f"{len({r['reg_no'] for r in rows})} distinct numbers")

    # Compare editions: a fixed first-registration date should not move between editions.
    eds = sorted(p.stem.replace("uga_register_", "") for p in OUT.glob("uga_register_*.csv"))
    if len(eds) >= 2:
        old, new = ({r["reg_no"]: r for r in csv.DictReader((OUT / f"uga_register_{e}.csv").open(encoding="utf-8"))}
                    for e in (eds[0], eds[-1]))
        both = sorted(set(old) & set(new))
        comp = [{"reg_no": n, "name_" + eds[0]: old[n]["name"], "date_" + eds[0]: old[n]["registration_date"],
                 "name_" + eds[-1]: new[n]["name"], "date_" + eds[-1]: new[n]["registration_date"],
                 "same_date": "yes" if old[n]["registration_date"] == new[n]["registration_date"] else "no"}
                for n in both]
        write(CHECKS / "uga_register_editions.csv", comp, list(comp[0].keys()))
        same = sum(c["same_date"] == "yes" for c in comp)
        print(f"editions {eds[0]} and {eds[-1]}: {len(both)} numbers in both, same date for {same}; "
              f"{len(set(old) - set(new))} only in {eds[0]}, {len(set(new) - set(old))} only in {eds[-1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
