"""Read the pages of Ghana's FDA product register that were saved by hand.

Ghana's Food and Drugs Authority publishes its register only as a search page,
https://verifypermit.fdaghana.gov.gh/publicsearch. Its security certificate
had expired, so the scripts could not read it. The project owner searched the
pilot vaccine names in a browser on 11 December 2026 and printed each result
list and each detail view to PDF. Those files are saved unmodified under
sources/registers/GHA/<snapshot>/ and logged in sources/manifest.csv.

Two kinds of page are read:

  result list   the search term and one line per match (client, product name,
                category, expiry date, status), or "No matching records found"
  detail view   the list again with a "Product Details" box drawn over it. The
                box is a two-column table (field, value). Its text is separated
                from the list underneath by drawing order: everything after the
                box title and inside the box belongs to the box.

Outputs
  data/extracted/gha_register_<snapshot>.csv   one row per detail view
  data/checks/gha_register_searches.csv        one row per search result (or
                                               per empty search), and whether
                                               its detail view was saved

The detail view shows no registration number, so check_registers.py cannot
test Ghana's dates the way it tests the others; see scripts/README.md.

Needs pdfplumber (see requirements.txt).

Usage: python3 scripts/extract_gha_register.py [SNAPSHOT ...]   (default: all)
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import pathlib
import re
import sys

import pdfplumber
from pdfplumber.utils import extract_text, extract_words

from atlas_fetch import MANIFEST_FIELDS, _read_manifest, _write_manifest

REPO = pathlib.Path(__file__).resolve().parent.parent
RAW = REPO / "sources" / "registers" / "GHA"
REGISTER_URL = "https://verifypermit.fdaghana.gov.gh/publicsearch"
DETAIL_FIELDS = {
    "Client Name:": "client_name", "Product Category:": "product_category",
    "Product Sub Category:": "product_sub_category", "Product Name:": "product_name",
    "Generic Name:": "generic_name", "Strength:": "strength", "Active Ingredient:": "active_ingredient",
    "Classification:": "classification", "Dosage Form:": "dosage_form",
    "Representative Company:": "representative", "Manufacturer:": "manufacturer",
    "Registration Date:": "registration_date", "Expiry Date:": "expiry_date",
}
DETAIL_COLUMNS = ["source_file", "printed_at_utc", "search_term", *DETAIL_FIELDS.values(), "years_date_to_expiry"]
SEARCH_COLUMNS = ["source_file", "printed_at_utc", "search_term", "results", "sn", "client_name", "product_name",
                  "category", "expiry_date", "status", "detail_file"]


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def cell_text(chars: list[dict], top: float, bottom: float, x0: float, x1: float) -> str:
    inside = [c for c in chars if x0 <= (c["x0"] + c["x1"]) / 2 < x1 and top <= (c["top"] + c["bottom"]) / 2 < bottom]
    return squash(extract_text(inside)) if inside else ""


def log_in_manifest(path: pathlib.Path, printed_at: str) -> None:
    """Add the hand-saved file to sources/manifest.csv if it is not there yet."""
    rel = path.relative_to(REPO).as_posix()
    rows = _read_manifest()
    if any(r["path"] == rel for r in rows):
        return
    body = path.read_bytes()
    rows.append(dict(zip(MANIFEST_FIELDS, [rel, REGISTER_URL, printed_at, "manual upload", len(body),
                                           hashlib.sha256(body).hexdigest(), "application/pdf"])))
    _write_manifest(rows)


def read_page(path: pathlib.Path) -> dict:
    with pdfplumber.open(path) as pdf:
        if len(pdf.pages) != 1:
            raise SystemExit(f"{path.name}: expected one page, found {len(pdf.pages)}")
        page = pdf.pages[0]
        created = re.match(r"D:(\d{14})", pdf.metadata.get("CreationDate", ""))
        printed_at = (dt.datetime.strptime(created.group(1), "%Y%m%d%H%M%S").strftime("%Y-%m-%dT%H:%M:%SZ")
                      if created else "")
        chars, rects = page.chars, page.rects
        footer = squash(extract_text([c for c in chars if c["top"] > page.height - 40]))

    # The detail box: its title is the only text of that size ("Product Details").
    title = next((i for i, c in enumerate(chars) if 15.5 < c["size"] < 17), None)
    box = None
    if title is not None:
        t = chars[title]
        box = max((r for r in rects if r["x0"] < t["x0"] and r["x1"] > t["x1"] and r["top"] < t["top"]
                   and r["bottom"] > t["bottom"] and r["width"] < 500), key=lambda r: r["width"] * r["height"], default=None)
    in_box = (lambda c: box and box["x0"] <= c["x0"] and c["x1"] <= box["x1"] and box["top"] <= c["top"] <= box["bottom"])
    box_chars = [c for i, c in enumerate(chars) if title is not None and i >= title and in_box(c)]
    box_ids = {id(c) for c in box_chars}
    list_chars = [c for c in chars if id(c) not in box_ids]

    # The search term is what was typed in the box to the right of the "Search:" label.
    words = extract_words(list_chars)
    label = next((w for w in words if w["text"] == "Search:"), None)
    term = " ".join(w["text"] for w in words if label and w["x0"] > label["x1"]
                    and abs((w["top"] + w["bottom"]) / 2 - (label["top"] + label["bottom"]) / 2) < 6)
    if not term:
        raise SystemExit(f"{path.name}: search term not read")
    out = {"file": path.name, "printed_at": printed_at, "url_ok": REGISTER_URL in footer,
           "search_term": squash(term), "rows": [], "detail": None,
           "empty": "No matching records found" in extract_text(list_chars)}

    # Result list: body rows are runs of 7 cells with the same top and bottom.
    bands: dict[tuple[float, float], set[tuple[float, float]]] = {}
    for r in rects:
        if r["height"] > 15 and r["width"] > 20 and (not box or not (box["x0"] <= r["x0"] and r["x1"] <= box["x1"])
                                                     or r["top"] > box["bottom"]):
            bands.setdefault((round(r["top"], 1), round(r["bottom"], 1)), set()).add((round(r["x0"], 1), round(r["x1"], 1)))
    for (top, bottom), cells in sorted(bands.items()):
        cols = sorted(cells)
        # keep the seven cells that tile the row left to right
        tiled = [cols[0]] if cols else []
        for c in cols[1:]:
            if abs(c[0] - tiled[-1][1]) < 1:
                tiled.append(c)
        if len(tiled) != 7:
            continue
        values = [cell_text(list_chars, top, bottom, x0, x1) for x0, x1 in tiled]
        if not values[0].isdigit():
            continue
        out["rows"].append({"sn": values[0], "client_name": values[1], "product_name": values[2],
                            "category": values[3], "expiry_date": values[4].replace("- ", "-").replace(" ", ""),
                            "status": values[5]})

    # Detail box: pairs of cells (field, value) that share a top and bottom.
    if box_chars:
        pairs: dict[tuple[float, float], list[tuple[float, float]]] = {}
        for r in rects:
            if box["x0"] <= r["x0"] and r["x1"] <= box["x1"] and r["height"] > 15 and r["width"] > 50:
                pairs.setdefault((round(r["top"], 1), round(r["bottom"], 1)), []).append((round(r["x0"], 1), round(r["x1"], 1)))
        detail = {}
        for (top, bottom), cells in sorted(pairs.items()):
            cells = sorted(set(cells))
            if len(cells) != 2:
                continue
            field = cell_text(box_chars, top, bottom, *cells[0])
            if field in DETAIL_FIELDS:
                detail[DETAIL_FIELDS[field]] = cell_text(box_chars, top, bottom, *cells[1])
        missing = [f for f in DETAIL_FIELDS.values() if f not in detail]
        if missing:
            raise SystemExit(f"{path.name}: detail box fields not read: {', '.join(missing)}")
        out["detail"] = detail
    return out


def years_between(start: str, end: str) -> str:
    try:
        return f"{(dt.date.fromisoformat(end) - dt.date.fromisoformat(start)).days / 365.25:.2f}"
    except ValueError:
        return ""


def main() -> int:
    wanted = sys.argv[1:] or sorted(p.name for p in RAW.iterdir() if p.is_dir())
    all_searches = []
    for snap in wanted:
        pages = [read_page(p) for p in sorted((RAW / snap).glob("*.pdf"))]
        for page in pages:
            if not page["url_ok"]:
                raise SystemExit(f"{page['file']}: the page footer does not show {REGISTER_URL}")
            log_in_manifest(RAW / snap / page["file"], page["printed_at"])
        details = [p for p in pages if p["detail"]]
        lists = [p for p in pages if not p["detail"]]

        rows = []
        for p in details:
            d = p["detail"]
            rows.append({"source_file": p["file"], "printed_at_utc": p["printed_at"], "search_term": p["search_term"],
                         **d, "years_date_to_expiry": years_between(d["registration_date"], d["expiry_date"])})
        rows.sort(key=lambda r: (r["product_name"], r["registration_date"]))
        with (REPO / "data" / "extracted" / f"gha_register_{snap}.csv").open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=DETAIL_COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

        # One line per search result. A term searched more than once (list page and detail pages)
        # is taken from its list page; a term with detail pages only is taken from the first of them.
        by_term: dict[str, dict] = {}
        for p in lists + details:
            by_term.setdefault(p["search_term"].lower(), p)
        searches = []
        for p in sorted(by_term.values(), key=lambda p: p["search_term"].lower()):
            base = {"source_file": p["file"], "printed_at_utc": p["printed_at"], "search_term": p["search_term"],
                    "results": len(p["rows"])}
            if not p["rows"]:
                if not p["empty"]:
                    raise SystemExit(f"{p['file']}: no rows read and no 'No matching records found'")
                searches.append({**base, "detail_file": ""})
            for row in p["rows"]:
                match = [d["source_file"] for d in rows
                         if d["search_term"].lower() == p["search_term"].lower() and d["expiry_date"] == row["expiry_date"]
                         and re.sub(r"\s+", "", d["product_name"]).lower() == re.sub(r"\s+", "", row["product_name"]).lower()]
                searches.append({**base, **row, "detail_file": ";".join(match)})
        all_searches += [{"snapshot": snap, **s} for s in searches]
        bare = [s["product_name"] for s in searches if s.get("sn") and not s["detail_file"]]
        print(f"GHA {snap}: {len(pages)} pages, {len(by_term)} searches, {len(rows)} detail views; "
              f"{len(bare)} listed results have no saved detail view")
        for name in bare:
            print(f"     no detail view: {name[:70]}")

    with (REPO / "data" / "checks" / "gha_register_searches.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["snapshot", *SEARCH_COLUMNS], lineterminator="\n")
        writer.writeheader()
        writer.writerows(all_searches)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
