"""Add a price layer to the vaccine pilot from UNICEF's published vaccine prices.

UNICEF Supply Division publishes the price per dose it was awarded by each
supplier for each calendar year, by market segment. These are the prices at
which UNICEF buys for Gavi-supported countries, so they are one price per
vaccine and year for all six pilot countries, not what each country paid.
They are FCA prices (freight not included), in US dollars or euros as
published; nothing is converted.

What the script does
  1. Reads the main table of each saved price file (sources/unicef_prices/<date>/)
     into data/extracted/unicef_vaccine_prices.csv: one row per presentation,
     supplier, market segment and year, with the cell exactly as written and its
     lowest and highest figure.
  2. Keeps the rows that are a pilot vaccine at the Gavi price
     (data/reference/unicef_price_products.csv says which and why) and adds the
     few prices entered by hand from another UNICEF document
     (data/reference/vaccine_price_extra.csv, each checked against the saved copy)
     -> data/analysis/vaccine_price_by_year.csv
  3. Sets the price of the year beside each product and country: the year of the
     first doses (M5), the year of the programme introduction (M6), and the latest
     published year, next to the headline lag
     -> data/analysis/pilot_lag_prices.csv

Rules
  * A file's forecast years (after the year it was last updated) are kept in the
    extracted table, marked, and not used. The update date is read from the file,
    or from the date in its original file name where the file does not state it.
  * From an older edition of a file only the years up to that edition's date are
    used, and only where the current file has no row for the product that year.
  * Where the dataset records that the first doses were donated (M4 is
    not_applicable), no price is set beside them.
  * Rows that spill onto a file's second page are not read (one row of the
    rotavirus file in December 2026, not a pilot vaccine).

`python3 -m atlas build` runs step 3 again (join_lags), so the lags and dates in
pilot_lag_prices.csv always match the milestones. Steps 1 and 2 need the archived files.

Usage: python3 scripts/build_vaccine_prices.py
"""
from __future__ import annotations

import collections
import re

from build_m4_m5 import EXTRACTED, REPO, read_csv, write_csv

RAW = REPO / "sources" / "unicef_prices"
REFERENCE = REPO / "data" / "reference"
ANALYSIS = REPO / "data" / "analysis"
YEAR = re.compile(r"^(19|20)\d\d$")
NUMBER = re.compile(r"\d+\.\d{4}|\d+\.\d{1,3}")
MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december".split(), 1)}


def tidy(cell) -> str:
    return re.sub(r"\s+", " ", cell or "").strip()


def last_updated(text: str) -> str:
    m = re.search(r"Last updated\s+(\d{1,2})\s+([A-Za-z]+)\.?\s+(\d{4})", text)
    if not m:
        return ""
    month = next((n for name, n in MONTHS.items() if name.startswith(m.group(2).lower()[:3])), 0)
    return f"{m.group(3)}-{month:02d}-{int(m.group(1)):02d}" if month else ""


def date_in_name(path) -> str:
    """UNICEF puts the update date in the file name (...-13102026.pdf); the manifest keeps the original URL."""
    rel = path.relative_to(REPO).as_posix()
    for row in read_csv(REPO / "sources" / "manifest.csv"):
        m = re.search(r"(\d{2})(\d{2})(20\d{2})[a-z]?\.pdf", row["url"]) if row["path"] == rel else None
        if m:
            return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return ""


def read_file(path) -> list[dict]:
    """The main price table of one file, one row per presentation, supplier, segment and year."""
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        page = pdf.pages[0]
        first_text = page.extract_text() or ""
        tables = [t for t in page.extract_tables() if t and len(t[0]) >= 4]
    if not tables:
        raise SystemExit(f"{path.name}: no price table found on page 1")
    table = max(tables, key=len)
    updated = last_updated(text) or date_in_name(path)
    if not updated:
        raise SystemExit(f"{path.name}: no update date in the file or its name, so forecast years cannot be told apart")
    years, start = [], 0
    for i, row in enumerate(table):
        found = [tidy(c) for c in row if YEAR.match(tidy(c))]
        if len(found) >= 3:
            years, start = found, i + 1
            break
    if not years:  # some files draw the year row outside the table
        for line in first_text.splitlines():
            parts = line.split()
            if len(parts) >= 3 and all(YEAR.match(p) for p in parts):
                years = parts
                break
        start = next(i for i, row in enumerate(table) if any(NUMBER.search(tidy(c)) for c in row))
    if not years:
        raise SystemExit(f"{path.name}: no row of years found")
    labels = len(table[0]) - len(years)
    if labels not in (2, 3):
        raise SystemExit(f"{path.name}: expected 2 or 3 label columns, found {labels}")
    out, presentation, supplier = [], "", ""
    for row in table[start:]:
        cells = [tidy(c) for c in row]
        if not any(NUMBER.search(c) for c in cells[labels:]):
            continue  # notes under the table
        presentation = cells[0] or presentation
        supplier = cells[1] or supplier
        stars = re.search(r"\*+", supplier)
        segment = cells[2] if labels == 3 else (stars.group(0) if stars else "")
        for year, cell in zip(years, cells[labels:]):
            if not cell:
                continue
            figures = [float(n) for n in NUMBER.findall(cell)]
            if not figures:
                continue
            out.append({"file": path.name, "file_last_updated": updated, "presentation": presentation,
                        "supplier": re.sub(r"\s*\*+\s*", " ", supplier).strip(), "market_segment": segment, "year": year,
                        "as_published": cell, "currency": "EUR" if ("€" in cell or "EUR" in cell) else "USD",
                        "price_low": min(figures), "price_high": max(figures),
                        "forecast_year": "yes" if updated and year > updated[:4] else ""})
    return out


def main() -> int:
    import pdfplumber

    snaps = sorted(p for p in RAW.iterdir() if p.is_dir()) if RAW.exists() else []
    if not snaps:
        raise SystemExit(f"no snapshot under {RAW}; run fetch_unicef_prices.py first")
    snap = snaps[-1]
    rel = snap.relative_to(REPO).as_posix()
    mapping = read_csv(REFERENCE / "unicef_price_products.csv")
    extracted = []
    for name in sorted({m["file"] for m in mapping}):
        rows = read_file(snap / name)
        print(f"  {name}: {len(rows)} prices, last updated {rows[0]['file_last_updated'] or 'not stated'}")
        extracted += rows
    write_csv(EXTRACTED / "unicef_vaccine_prices.csv", list(extracted[0]), extracted)

    # ---- pilot vaccines at the Gavi price
    current_files = {m["file"] for m in mapping if "edition" not in m["file"]}
    picked = []
    for m in mapping:
        hits = [r for r in extracted if r["file"] == m["file"] and not r["forecast_year"]
                and re.search(m["presentation_pattern"], r["presentation"], re.I)
                and re.search(m["supplier_pattern"], r["supplier"], re.I)
                and (not m["segment_pattern"] or re.search(m["segment_pattern"], r["market_segment"]))]
        if not hits:
            raise SystemExit(f"unicef_price_products.csv: nothing in {m['file']} matches the row for {m['product_id']}")
        for r in hits:
            picked.append({"product_id": m["product_id"], **{k: r[k] for k in (
                "year", "presentation", "supplier", "market_segment", "currency", "price_low", "price_high", "as_published")},
                "source": f"{rel}/{r['file']}", "file_last_updated": r["file_last_updated"], "basis": m["basis"]})
    # an older edition only fills years the current file does not cover for that product
    covered = {(r["product_id"], r["year"]) for r in picked if r["source"].rsplit("/", 1)[-1] in current_files}
    picked = [r for r in picked if r["source"].rsplit("/", 1)[-1] in current_files
              or ((r["product_id"], r["year"]) not in covered and r["year"] <= r["file_last_updated"][:4])]
    pages = {}
    for e in read_csv(REFERENCE / "vaccine_price_extra.csv"):
        key = (e["file"], int(e["page"]))
        if key not in pages:
            with pdfplumber.open(snap / e["file"]) as pdf:
                pages[key] = tidy(pdf.pages[int(e["page"]) - 1].extract_text())
        if tidy(e["quote"]) not in pages[key]:
            raise SystemExit(f"vaccine_price_extra.csv: quote for {e['product_id']} not found on page {e['page']} of {e['file']}")
        for year in range(int(e["year_from"]), int(e["year_to"]) + 1):
            if (e["product_id"], str(year)) in {(r["product_id"], r["year"]) for r in picked}:
                continue
            picked.append({"product_id": e["product_id"], "year": str(year), "presentation": e["presentation"],
                           "supplier": e["supplier"], "market_segment": e["market_segment"], "currency": e["currency"],
                           "price_low": float(e["price"]), "price_high": float(e["price"]),
                           "as_published": f"{e['quote']} (p. {e['page']})", "source": f"{rel}/{e['file']}",
                           "file_last_updated": "", "basis": e["note"]})
    picked.sort(key=lambda r: (r["product_id"], r["year"], r["presentation"]))
    write_csv(ANALYSIS / "vaccine_price_by_year.csv", list(picked[0]), picked)
    out = join_lags()
    print(f"  {len(picked)} product-year prices for {len({r['product_id'] for r in picked})} pilot vaccines; "
          f"{sum(1 for r in out if r.get('introduction_price_low', '') != '')} pairs priced at introduction, "
          f"{sum(1 for r in out if r.get('first_doses_price_low', '') != '')} at first doses")
    return 0


def join_lags() -> list[dict]:
    """Set the price of the year beside each product and country, next to the current headline lag."""
    picked = [{**r, "price_low": float(r["price_low"]), "price_high": float(r["price_high"])}
              for r in read_csv(ANALYSIS / "vaccine_price_by_year.csv")]
    by_year = collections.defaultdict(list)
    for r in picked:
        by_year[(r["product_id"], r["year"])].append(r)
    span = {}
    for (pid, year) in by_year:
        lo, hi = span.get(pid, (year, year))
        span[pid] = (min(lo, year), max(hi, year))

    def price(pid: str, year: str, prefix: str) -> dict:
        rows = by_year.get((pid, year), [])
        if not rows:
            return {}
        currencies = sorted({r["currency"] for r in rows})
        return {f"{prefix}_currency": "; ".join(currencies),
                f"{prefix}_price_low": min(r["price_low"] for r in rows) if len(currencies) == 1 else "",
                f"{prefix}_price_high": max(r["price_high"] for r in rows) if len(currencies) == 1 else "",
                f"{prefix}_as_published": " | ".join(f"{r['presentation']}: {r['as_published']}" for r in rows)}

    ms = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in read_csv(REPO / "data" / "milestones.csv")}
    lags = {(r["product_id"], r["iso3"]): r for r in read_csv(ANALYSIS / "lags.csv") if r["segment"] == "Total"}
    fields = ["product_id", "iso3", "role", "approval_to_introduction_months_low", "approval_to_introduction_months_high",
              "approval_to_introduction_status", "approval_to_introduction_bound"]
    for prefix in ("first_doses", "introduction", "latest"):
        fields += [f"{prefix}_{'year' if prefix == 'latest' else 'date'}", f"{prefix}_currency", f"{prefix}_price_low",
                   f"{prefix}_price_high", f"{prefix}_as_published"]
    fields.append("price_note")
    out = []
    for p in read_csv(REPO / "data" / "products.csv"):
        pid = p["product_id"]
        for c in read_csv(REPO / "data" / "countries.csv"):
            iso = c["iso3"]
            lag = lags.get((pid, iso), {})
            line = {"product_id": pid, "iso3": iso, "role": lag.get("role", ""),
                    "approval_to_introduction_months_low": lag.get("lag_low_months", ""),
                    "approval_to_introduction_months_high": lag.get("lag_high_months", ""),
                    "approval_to_introduction_status": lag.get("status", ""), "approval_to_introduction_bound": lag.get("bound", "")}
            notes = []
            if pid not in span:
                notes.append("No published UNICEF price matched to this vaccine.")
            else:
                for prefix, code, label in (("first_doses", "M5", "first doses"), ("introduction", "M6", "the introduction")):
                    m = ms.get((pid, iso, code), {})
                    if m.get("status") != "found" or not m.get("date"):
                        continue
                    line[f"{prefix}_date"] = m["date"]
                    if code == "M5" and ms.get((pid, iso, "M4"), {}).get("status") == "not_applicable":
                        notes.append("The first doses were donated by the maker, so no price applies to them.")
                        continue
                    got = price(pid, m["date"][:4], prefix)
                    if got:
                        line.update(got)
                    else:
                        notes.append(f"No price published for {m['date'][:4]}, the year of {label} "
                                     f"(published prices run {span[pid][0]} to {span[pid][1]}).")
                line["latest_year"] = span[pid][1]
                line.update(price(pid, span[pid][1], "latest"))
            line["price_note"] = " ".join(notes)
            out.append(line)
    write_csv(ANALYSIS / "pilot_lag_prices.csv", fields, out)
    return out


if __name__ == "__main__":
    raise SystemExit(main())
