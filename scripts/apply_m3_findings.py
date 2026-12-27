"""Check the public-source findings on national registration (M3) and apply them.

Where a register shows only the current licence (Nigeria, Ghana), other public
documents can still narrow down the first registration: an authorisation
announced by WHO, an older edition of a register, a regulator's dated list, or
a journal article. Those findings are curated by hand in
data/reference/m3_public_findings.csv, one row per source, each with the exact
words relied on. Kinds:
  date         the registration date itself (possibly only a month or a year)
  upper_bound  first registration is no later than this date
  lower_bound  no valid registration existed at this date
  context      supports or qualifies another row
  control      shows a source is what it is taken to be (title, edition, that it
               lists comparable products)
Checks: "quote" (the words are in the source), "absent" (none of the terms,
separated by |, is in the source), and two for old editions of Ghana's register,
which print a licence expiry date but no registration date:
  term              the text gives the order of the dates (mdy or dmy) and a
                    month; the last month in which at least 20 licences expire
                    must be that month. Each edition's licences run out up to
                    three years after it, which is how the three-year term is known.
  expiry_less_term  a quoted register line ending in the expiry date (day/month/
                    year); the finding's date must be that month less the
                    three-year term.

This script
  1. reads the archived copy of every cited source (data/sources.csv) and checks
     that each quoted text is in it, or that each "absent" term is not;
     writes data/checks/m3_public_findings_check.csv and stops if a check fails;
  2. writes data/checks/m3_bounds.csv: for every pair of the countries covered,
     the earliest and latest possible first-registration date now known, and
     whether the regulator's own records are still needed;
  3. with --apply, updates data/milestones.csv: a "date" finding fills the M3
     row; bounds are added to the notes of a row that stays not_found. It also
     resets that pair's lines in data/reference/milestone_caveats.csv.
     Rerunning changes nothing.

A date finding with confidence "low" (set in LOW_CONFIDENCE) is written to the
M3 row but kept out of the lag figures by an "exclude" caveat until the
regulator's records confirm it. A date finding that only shows the product was
registered by then (set in REGISTERED_BY) is written with an "upper_bound" caveat.

Usage: python3 scripts/apply_m3_findings.py [--apply]
"""
from __future__ import annotations

import argparse
import html
import re

from build_m4_m5 import REPO, read_csv, write_csv

FINDINGS = REPO / "data" / "reference" / "m3_public_findings.csv"
CAVEATS = REPO / "data" / "reference" / "milestone_caveats.csv"
MILESTONES = REPO / "data" / "milestones.csv"
CHECK = REPO / "data" / "checks" / "m3_public_findings_check.csv"
BOUNDS = REPO / "data" / "checks" / "m3_bounds.csv"
SEARCH_DATE = "2026-12-12"
NOTE_MARK = " Public-source search, "
# Pairs whose date finding rests on secondary sources only.
LOW_CONFIDENCE = {
    ("gardasil4", "NGA"): "Year taken from journal articles that cite no regulatory record and disagree "
                          "(2008 or 2009); kept out of the figures until NAFDAC's records confirm it.",
}
# Pairs whose date finding is the edition of a register in which the product first appears.
REGISTERED_BY = {
    ("prevenar13", "GHA"): "Edition of the Food and Drugs Board's register in which Prevenar 13 first appears "
                           "(January 2012). It was registered between about December 2010 and then; its licence "
                           "expiry does not fit the three-year term, so the exact date needs FDA Ghana's records.",
}
LICENCE_TERM_MONTHS = 36  # Ghana Food and Drugs Board, editions of 2008, 2011 and 2012 ("term" checks)
SHORT_NAMES = {
    "gha_fdb_register_2008_10": "FDB register, October 2008", "gha_fdb_register_2011_03": "FDB register, 1 March 2011",
    "gha_fdb_register_2012_01": "FDB register, January 2012",
    "who_mvip_qa": "WHO MVIP Q&A", "gsk_mosquirix_rmp_v8": "GSK EU risk management plan v8.0",
    "who_2019_gha_rtss_brief": "WHO Ghana brief, April 2019", "nmj_2015_nga_hpv": "Niger Med J 2015",
    "jegh_2012_nga_hpv": "J Epidemiol Glob Health 2012", "cera_2016_nga_hpv": "Cost Eff Resour Alloc 2016",
    "gavi_2023_nga_hpv_application": "Nigeria's HPV application to Gavi",
    "gavi_2023_nga_hpv_decision_letter": "Gavi decision letter",
}


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def source_text(path) -> str:
    """Plain text of an archived source, whitespace collapsed."""
    if path.suffix == ".pdf":
        import pdfplumber

        with pdfplumber.open(path) as pdf:
            text = " ".join(page.extract_text() or "" for page in pdf.pages)
        return squash(re.sub(r"\(cid:\d+\)", " ", text))  # unprintable cell separators
    raw = path.read_text(encoding="utf-8", errors="replace")
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    return squash(html.unescape(re.sub(r"<[^>]+>", " ", raw)))


def last_busy_month(text: str, order: str) -> str:
    """Last month (yyyy-mm) in which at least 20 of the dates printed in a register fall."""
    counts: dict[str, int] = {}
    for a, b, year in re.findall(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text):
        month = int(a) if order == "mdy" else int(b)
        if 1 <= month <= 12:
            counts[f"{year}-{month:02d}"] = counts.get(f"{year}-{month:02d}", 0) + 1
    return max((m for m, n in counts.items() if n >= 20), default="")


def less_term(quote: str) -> str:
    """Month (yyyy-mm) one licence term before the day/month/year date that ends a quoted register line."""
    hit = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})$", quote.strip())
    if not hit:
        return ""
    index = int(hit.group(3)) * 12 + int(hit.group(2)) - 1 - LICENCE_TERM_MONTHS
    return f"{index // 12}-{index % 12 + 1:02d}"


def check_findings(findings: list[dict]) -> list[dict]:
    copies = {s["source_id"]: s["archived_copy"] for s in read_csv(REPO / "data" / "sources.csv")}
    texts, out = {}, []
    for f in findings:
        copy = copies.get(f["source_id"], "")
        path = REPO / copy
        if not copy or copy == "none yet" or not path.is_file():
            result = "FAILED: no archived copy"
        else:
            if copy not in texts:
                texts[copy] = source_text(path)
            text = texts[copy]
            if f["check"] == "quote":
                result = "ok" if squash(f["text"]).lower() in text.lower() else "FAILED: quote not in source"
            elif f["check"] == "absent":
                hits = [t for t in f["text"].split("|") if t.strip().lower() in text.lower()]
                result = "ok" if not hits else f"FAILED: found {', '.join(hits)}"
            elif f["check"] == "term":
                order, expected = f["text"].split()
                found = last_busy_month(text, order)
                result = "ok" if found == expected else f"FAILED: last busy expiry month is {found}"
            elif f["check"] == "expiry_less_term":
                if squash(f["text"]).lower() not in text.lower():
                    result = "FAILED: quote not in source"
                elif less_term(f["text"]) != f["date"]:
                    result = f"FAILED: expiry less {LICENCE_TERM_MONTHS} months is {less_term(f['text'])}"
                else:
                    result = "ok"
            else:
                result = f"FAILED: unknown check {f['check']!r}"
        out.append({**{k: f[k] for k in ("product_id", "iso3", "kind", "date", "source_id", "check", "text")},
                    "archived_copy": copy, "result": result})
    return out


def end_of(date: str) -> str:
    """Sortable form of a date of any precision (a month or year sorts by its start)."""
    return (date + "-01-01")[:10]


def bounds_table(findings: list[dict], milestones: list[dict], caveats: list[dict]) -> list[dict]:
    countries = sorted({f["iso3"] for f in findings})
    capped = {(c["product_id"], c["iso3"]) for c in caveats if c["milestone_code"] == "M3"}
    out = []
    for m in milestones:
        if m["milestone_code"] != "M3" or m["iso3"] not in countries:
            continue
        key = (m["product_id"], m["iso3"])
        mine = [f for f in findings if (f["product_id"], f["iso3"]) == key]
        lower = max((f for f in mine if f["kind"] == "lower_bound"), key=lambda f: end_of(f["date"]), default=None)
        uppers = [(f["date"], f["source_id"]) for f in mine if f["kind"] == "upper_bound"]
        note = m["notes"].split(NOTE_MARK)[0]
        for hit in re.finditer(r"(?:no later than|earlier than) (\d{4}-\d{2}-\d{2})", note):
            uppers.append((hit.group(1), m["source_id"]))
        if m["status"] == "found" and key in capped and key not in LOW_CONFIDENCE:
            uppers.append((m["date"], m["source_id"]))
        upper = min(uppers, key=lambda u: end_of(u[0]), default=None)
        settled = m["status"] == "found" and key not in capped and m["confidence"] != "low"
        derived = any(f["kind"] == "date" and f["check"] == "expiry_less_term" for f in mine)
        if settled and not derived:
            need = "no"
        elif m["status"] == "found":
            need = "yes: confirm the date" if key in LOW_CONFIDENCE or settled else "yes: first registration date"
        elif lower or upper or m["evidence"]:
            need = "yes: first registration date"
        else:
            need = "yes: whether it was ever registered, and when"
        out.append({
            "product_id": m["product_id"], "iso3": m["iso3"], "m3_status": m["status"], "m3_date": m["date"],
            "m3_confidence": m["confidence"],
            "earliest_possible": lower["date"] if lower else "", "earliest_source": lower["source_id"] if lower else "",
            "latest_possible": upper[0] if upper else "", "latest_source": upper[1] if upper else "",
            "records_needed": need,
        })
    return out


def apply(findings: list[dict], milestones: list[dict], caveats: list[dict]) -> tuple[int, list[dict]]:
    changed = 0
    by_pair: dict[tuple, list[dict]] = {}
    for f in findings:
        if f["kind"] != "control":
            by_pair.setdefault((f["product_id"], f["iso3"]), []).append(f)
    for key, mine in by_pair.items():
        row = next(m for m in milestones if (m["product_id"], m["iso3"], m["milestone_code"]) == (*key, "M3"))
        before = dict(row)
        dated = [f for f in mine if f["kind"] == "date"]
        readings = " ".join(f["reading"] for f in mine if f["reading"])
        if dated:
            d = dated[0]
            quoted = []
            for f in mine:  # a quote already inside an earlier one from the same source adds nothing
                if f["check"] in ("quote", "expiry_less_term") and not any(
                        q["source_id"] == f["source_id"] and f["text"] in q["text"] for q in quoted):
                    quoted.append(f)
            row.update(
                date=d["date"], date_precision=d["date_precision"], status="found", source_id=d["source_id"],
                evidence="; ".join(f'{SHORT_NAMES.get(f["source_id"], f["source_id"])}: "{f["text"]}"' for f in quoted),
                confidence="low" if key in LOW_CONFIDENCE else "medium",
                notes=f"{readings} Found in the public-source search of {SEARCH_DATE} (scripts/apply_m3_findings.py).",
            )
            kept = [c for c in caveats if (c["product_id"], c["iso3"], c["milestone_code"]) != (*key, "M3")]
            if key in LOW_CONFIDENCE:
                kept.append({"product_id": key[0], "iso3": key[1], "milestone_code": "M3", "caveat": "exclude",
                             "segments": "", "reason": LOW_CONFIDENCE[key]})
            elif key in REGISTERED_BY:
                kept.append({"product_id": key[0], "iso3": key[1], "milestone_code": "M3", "caveat": "upper_bound",
                             "segments": "", "reason": REGISTERED_BY[key]})
            if kept != caveats:
                caveats[:] = kept
        else:
            row["notes"] = f"{row['notes'].split(NOTE_MARK)[0]}{NOTE_MARK}{SEARCH_DATE}: {readings}"
        changed += row != before
    return changed, caveats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="update data/milestones.csv and milestone_caveats.csv")
    args = ap.parse_args()

    findings = read_csv(FINDINGS)
    checks = check_findings(findings)
    write_csv(CHECK, list(checks[0].keys()), checks)
    failed = [c for c in checks if c["result"] != "ok"]
    print(f"{len(checks) - len(failed)} of {len(checks)} findings confirmed in the archived sources")
    for c in failed:
        print(f"  {c['product_id']} {c['iso3']} {c['source_id']}: {c['result']}")
    if failed:
        return 1

    milestones, caveats = read_csv(MILESTONES), read_csv(CAVEATS)
    if args.apply:
        changed, caveats = apply(findings, milestones, caveats)
        write_csv(MILESTONES, list(milestones[0].keys()), milestones)
        write_csv(CAVEATS, list(caveats[0].keys()), caveats)
        print(f"{changed} M3 rows changed in data/milestones.csv")
    table = bounds_table(findings, milestones, caveats)
    write_csv(BOUNDS, list(table[0].keys()), table)
    needed = sum(r["records_needed"] != "no" for r in table)
    print(f"{len(table)} pairs in data/checks/m3_bounds.csv; {needed} still need the regulator's records")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
