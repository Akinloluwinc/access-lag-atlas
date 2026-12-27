"""Check downloaded national registers: do they give first-registration dates,
and which pilot vaccines are listed?

Input:  sources/registers/<ISO3>/<snapshot>/ (saved by fetch_registers.py)
Output: data/checks/register_check.csv           one line per register: what its date field means
        data/extracted/register_pilot_vaccines.csv  every register entry that matches a pilot vaccine

How "first registration or current cycle" is decided: both registers put the
year of first registration in the registration number. If the date field's
year agrees with that year for nearly all entries, the date is the original
registration date. If the dates cluster in the last five years while the
numbers go back decades, the date is the current licence cycle.

Uganda's register numbers carry no year, so its date is tested another way:
a first-registration date should not move between two editions of the
register. Uganda is read from the CSVs written by extract_uga_register.py
(run that first), not from raw files directly.

Nigeria's and Rwanda's numbers carry no year either, and there is one
snapshot of each, so their dates are tested against the serial part of the
number. Numbers are handed out in order, so if the date is the first
registration it must rise with the serial (rank correlation near 1). If the
date is a renewal it has nothing to do with the serial (correlation near 0).
An entry is then judged on its own: its date must lie within a year of the
typical date of the numbers next to it.

Ghana's register was saved by hand, search by search (extract_gha_register.py),
and its detail view shows no registration number, so none of these tests can
be run. Its dates are reported but never treated as first registrations.

Usage: python3 scripts/check_registers.py
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import html
import json
import pathlib
import re
import statistics
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from atlas.registry import vaccine_brand_patterns, vaccine_generic_by_maker

RAW = REPO / "sources" / "registers"

# Brand patterns and generic-by-maker rules loaded declaratively from registry/products.json.
BRANDS = vaccine_brand_patterns()
GENERIC_BY_MAKER = vaccine_generic_by_maker()


def is_product(pid: str, row: dict) -> bool:
    """Does a register entry belong to the pilot product pid?"""
    if re.search(BRANDS[pid], row["brand"], re.I):
        return True
    if pid in GENERIC_BY_MAKER:
        words, maker = GENERIC_BY_MAKER[pid]
        name = re.sub(r"\s+", "", row["brand"]).lower()
        return all(w in name for w in words) and bool(
            re.search(maker, f"{row.get('holder', '')} {row.get('manufacturer', '')}", re.I))
    return False


def latest(iso: str) -> pathlib.Path | None:
    folder = RAW / iso
    snaps = sorted(p for p in folder.iterdir() if p.is_dir()) if folder.exists() else []
    return snaps[-1] if snaps else None


def century(two_digits: str) -> str:
    return ("20" if int(two_digits) < 50 else "19") + two_digits


def load_zwe(snap: pathlib.Path) -> list[dict]:
    rows = json.loads((snap / "human_medicines.json").read_text(encoding="utf-8"))["Data"]
    out = []
    for r in rows:
        m = re.match(r"\s*(\d{4}|\d{2})/", r.get("Registration_No") or "")
        out.append({
            "brand": (r.get("Trade_Name") or "").strip(), "generic": (r.get("Generic_Name") or "").strip(),
            "registration_no": (r.get("Registration_No") or "").strip(),
            "date_field": (r.get("Date_Registered") or "")[:10], "expiry": (r.get("Expiry_Date") or "")[:10],
            "number_year": (m.group(1) if len(m.group(1)) == 4 else century(m.group(1))) if m else "",
            "holder": (r.get("PrincipalName") or "").strip(), "source_file": "human_medicines.json",
        })
    return out


def load_tza(snap: pathlib.Path) -> list[dict]:
    out = []
    for path in sorted(snap.glob("registered_medicines_skip*.json")):
        for r in json.loads(path.read_text(encoding="utf-8"))["data"]:
            number = re.sub(r"\s+", " ", r.get("certificate_no") or "").strip()
            m = re.match(r"(?:TAN|TZ)\s*(\d\d)", number)
            out.append({
                "brand": (r.get("brand_name") or "").strip(),
                "generic": str(r.get("generic_name") or r.get("common_name") or "").strip(),
                "registration_no": number,
                "date_field": (r.get("certificate_issue_date") or "")[:10],
                "expiry": (r.get("app_expiry_Date") or "")[:10],
                "number_year": century(m.group(1)) if m else "",
                "holder": (r.get("registrant") or "").strip(), "source_file": path.name,
            })
    return out


def spearman(pairs: list[tuple[float, float]]) -> float:
    """Rank correlation of (x, y) pairs, ties given their average rank. Standard library only."""
    def ranks(values: list[float]) -> list[float]:
        order = sorted(range(len(values)), key=values.__getitem__)
        out, i = [0.0] * len(values), 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                out[order[k]] = (i + j) / 2
            i = j + 1
        return out
    if len(pairs) < 3:
        return float("nan")
    rx, ry = ranks([p[0] for p in pairs]), ranks([p[1] for p in pairs])
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / den if den else float("nan")


def ordinal(date: str) -> int | None:
    try:
        return dt.date.fromisoformat(date).toordinal()
    except ValueError:
        return None


def judge_by_neighbours(rows: list[dict], window: int = 10, tolerance_days: int = 365) -> None:
    """For rows that carry a series and a serial, set near_neighbours: True when the row's date is
    within tolerance_days of the median date of the nearest numbers in the same series, False when
    it is not, None when there are too few neighbours to tell."""
    by_series = collections.defaultdict(list)
    for r in rows:
        if r.get("series") and r.get("serial") is not None and ordinal(r["date_field"]):
            by_series[r["series"]].append(r)
    for members in by_series.values():
        members.sort(key=lambda r: r["serial"])
        for i, r in enumerate(members):
            near = [ordinal(m["date_field"]) for m in members[max(0, i - window):i + window + 1] if m is not r]
            r["near_neighbours"] = (abs(ordinal(r["date_field"]) - statistics.median(near)) <= tolerance_days
                                    if len(near) >= 4 else None)


def series_rho(rows: list[dict], series: set[str]) -> tuple[float, int]:
    """Rank correlation of serial and date inside each series, averaged with each series weighted
    by its size (serials of different series cannot be compared). Returns it with the entry count."""
    by = collections.defaultdict(list)
    for r in rows:
        if r.get("series") in series and r.get("serial") is not None and ordinal(r["date_field"]):
            by[r["series"]].append((r["serial"], ordinal(r["date_field"])))
    usable = {k: v for k, v in by.items() if len(v) >= 3}
    n = sum(len(v) for v in usable.values())
    return (sum(spearman(v) * len(v) for v in usable.values()) / n if n else float("nan")), n


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(text or "")).strip()


def nga_manufacturers(snap: pathlib.Path) -> dict[int, str]:
    """Manufacturer and country from the saved detail pages (only pilot-vaccine entries have one)."""
    out = {}
    for path in sorted((snap / "details").glob("product_*.html")):
        page = path.read_text(encoding="utf-8", errors="replace")
        text = re.sub(r"\s*\|[\s|]*", " | ", html.unescape(re.sub(r"<[^>]+>", "|", page)))
        name = re.search(r"Manufacturer Name \| ([^|]*) \|", text)
        country = re.search(r"Manufacturer Country \| ([^|]*) \|", text)
        if name:
            out[int(path.stem.split("_")[1])] = clean(name.group(1)) + (f" ({clean(country.group(1)).title()})" if country else "")
    return out


def load_nga(snap: pathlib.Path) -> list[dict]:
    """NAFDAC Greenbook. Numbers look like 04-1234, A4-5678 (four-digit serial, the older style)
    or A4-100123 (six-digit serial, issued since late 2020). The part before the hyphen is the
    product class, so each class and serial length is its own series."""
    makers = nga_manufacturers(snap)
    out = []
    for path in sorted(snap.glob("register_products_start*.json")):
        for r in json.loads(path.read_text(encoding="utf-8"))["data"]:
            number = clean(r.get("NAFDAC"))
            m = re.match(r"^([A-Z]?\d{1,2})-(\d{4}|\d{6})$", number)
            out.append({
                # the site itself strips the * and # markers from names before showing them
                "brand": clean(r.get("product_name")).replace("*", "").replace("#", "").strip(),
                "generic": clean((r.get("ingredient") or {}).get("ingredient_name")),
                "registration_no": number,
                "date_field": (r.get("approval_date") or "")[:10], "expiry": (r.get("expiry_date") or "")[:10],
                "number_year": "", "holder": clean((r.get("applicant") or {}).get("name")),
                "manufacturer": makers.get(r["product_id"], ""), "source_file": path.name,
                "series": f"{m.group(1)}/{len(m.group(2))}" if m else "", "serial": int(m.group(2)) if m else None,
                "status": r.get("status") or "",
            })
    judge_by_neighbours(out)
    for r in out:
        if r["series"].endswith("/4"):
            r["date_is"] = "current licence cycle (four-digit number; first registration not shown)"
        elif r["series"].endswith("/6"):
            r["date_is"] = {True: "first issue of this registration number (six-digit number; date fits the numbers next to it)",
                            False: "current licence cycle (six-digit number, but the date is over a year from the numbers next to it)",
                            None: "unknown"}[r.get("near_neighbours")]
        else:
            r["date_is"] = "unknown"
    return out


def verdict_nga(rows: list[dict]) -> str:
    dated = [r for r in rows if ordinal(r["date_field"])]
    latest = max(r["date_field"] for r in dated)
    floor = f"{int(latest[:4]) - 6}{latest[4:]}"  # six years before the newest date
    before = sum(r["date_field"] < floor for r in dated)
    five = sum(1 for r in dated if ordinal(r["expiry"]) and 1795 <= ordinal(r["expiry"]) - ordinal(r["date_field"]) <= 1860)
    old = {r["series"] for r in rows if r["series"].endswith("/4")}
    new = {r["series"] for r in rows if r["series"].endswith("/6")}
    rho_old, n_old = series_rho(rows, old)
    rho_new, n_new = series_rho(rows, new)
    first = sum(r["date_is"].startswith("first issue") for r in rows)
    return (f"current licence cycle: all but {before} of {len(dated)} dates fall in the six years to {latest} although "
            f"NAFDAC has registered products since the 1990s, and {five} run for five years to the expiry date. For the {n_old} "
            f"four-digit numbers the date is barely related to the serial (rank correlation {rho_old:.2f}), so first "
            f"registration is not shown. For the {n_new} six-digit numbers, issued since late 2020, the date rises "
            f"with the serial (rank correlation {rho_new:.2f}): for {first} of them the date is the first issue of "
            f"that number. A product may still have held an earlier number")


def load_rwa(snap: pathlib.Path) -> list[dict]:
    """Rwanda FDA register page. Every entry is a table row whose data- attributes hold the fields.
    Most numbers are 'Rwanda FDA-HMP-MA-1234' (medicines) or 'Rwanda FDA-HBP-MA-0123' (biologicals);
    a number ending in -R1 is marked by the register itself as a renewal."""
    page = (snap / "human_medicines_register.html").read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r'<tr class="hm-reg-row[^"]*"(.*?)>\s*<td', page, re.S):
        a = {k: clean(v) for k, v in re.findall(r'data-([a-z-]+)="([^"]*)"', m.group(1))}
        number = a.get("regno", "")
        compact = re.sub(r"\s+", "", number).upper()
        s = re.match(r"^RWANDA-?FDA-(HMP|HBP)-MA-(?:MA-)?(\d+)$", compact)
        # numbers issued since June 2025 start with the year of the application: RWANDA-FDA25/HM/0163/0035
        y = re.match(r"^RWANDA-?FDA(\d\d)/H[MB]/\d+/\d+$", compact)

        def iso(value: str) -> str:
            d = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", value or "")
            return f"{d.group(3)}-{d.group(2)}-{d.group(1)}" if d else ""
        out.append({
            "brand": a.get("brand", ""), "generic": a.get("generic", ""), "registration_no": number,
            "date_field": iso(a.get("regdate")), "expiry": iso(a.get("expirydate")), "number_year": "",
            "holder": a.get("mah", ""), "manufacturer": a.get("mfr", "") + (f" ({a['country-full']})" if a.get("country-full") else ""),
            "source_file": "human_medicines_register.html",
            "series": s.group(1) if s else "", "serial": int(s.group(2)) if s else None,
            "renewal_mark": bool(re.search(r"-R\d+$", compact)),
            "application_year": century(y.group(1)) if y else "",
        })
    judge_by_neighbours(out)
    for r in out:
        if r["renewal_mark"]:
            r["date_is"] = "renewal (the number ends in -R1 or similar)"
        elif r["application_year"] and r["application_year"] <= r["date_field"][:4]:
            # No serial to test: these numbers carry an application number, not one handed out in
            # order of approval. All of them are dated June 2025 or later and none is marked as a renewal.
            r["date_is"] = (f"first registration by Rwanda FDA under the number form in use since June 2025 "
                            f"(the number starts with the application year, {r['application_year']}; no serial to test)")
        elif r["series"]:
            r["date_is"] = {True: "first registration by Rwanda FDA (date fits the numbers next to it)",
                            False: "unclear (date is over a year from the numbers next to it)",
                            None: "unknown"}[r.get("near_neighbours")]
        else:
            r["date_is"] = "unknown (number format without a usable serial)"
    return out


def verdict_rwa(rows: list[dict]) -> str:
    dated = [r for r in rows if r["date_field"]]
    rho, n = series_rho(rows, {"HMP", "HBP"})
    first = sum("date fits" in r["date_is"] for r in rows)
    marked = sum(r["renewal_mark"] for r in rows)
    return (f"first registration by Rwanda FDA: dates run from {min(r['date_field'] for r in dated)} (the authority "
            f"was set up in 2018), and for the {n} numbers of the form HMP-MA or HBP-MA the date rises with the serial "
            f"(rank correlation {rho:.2f}); {first} entries pass the neighbour check. {marked} numbers end in -R1 and "
            f"are renewals of registrations made before or just after the authority began. A product used before "
            f"then may have had an earlier approval that the register does not show")


GHA_TERMS = (3, 5)  # whole licence terms seen in the saved pages, in years


def load_gha(snap: pathlib.Path) -> list[dict]:
    """Ghana FDA register, from the detail views the owner printed to PDF (extract_gha_register.py).
    Only the searched names are here, not the whole register. The detail view shows no registration
    number, so a date cannot be tested against a serial. The one thing that can be read is the gap
    between the date and the expiry: a first registration, or a renewal granted on time, expires a
    whole term later; a gap that is not a whole term points to a renewal granted late."""
    path = REPO / "data" / "extracted" / f"gha_register_{snap.name}.csv"
    if not path.exists():
        raise SystemExit(f"{path} missing; run scripts/extract_gha_register.py first")
    out, seen = [], set()
    with path.open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            key = (re.sub(r"\s+", "", r["product_name"]).lower(), r["registration_date"], r["expiry_date"])
            if key in seen:  # the same entry reached through two search terms
                continue
            seen.add(key)
            gap = float(r["years_date_to_expiry"]) if r["years_date_to_expiry"] else None
            whole = gap is not None and any(abs(gap - t) <= 0.25 for t in GHA_TERMS)
            out.append({
                "brand": r["product_name"], "generic": r["generic_name"], "registration_no": "",
                "date_field": r["registration_date"], "expiry": r["expiry_date"], "number_year": "",
                "holder": r["client_name"], "manufacturer": r["manufacturer"], "source_file": r["source_file"],
                "gap_years": gap, "whole_term": whole,
                "date_is": (f"unclear: no registration number is shown, and the expiry is close to a whole term "
                            f"({gap:.1f} years) after the date, which fits a first registration and an on-time renewal "
                            "alike" if whole else
                            f"probably the current licence cycle: the expiry is {gap:.1f} years after the date, not a "
                            "whole term, which fits a renewal granted late" if gap is not None else "unknown"),
            })
    return out


def verdict_gha(rows: list[dict]) -> str:
    dated = [r for r in rows if r["date_field"]]
    gaps = sorted(r["gap_years"] for r in dated if r["gap_years"] is not None)
    first_of_month = sum(r["expiry"].endswith("-01") for r in dated)
    late = sum(not r["whole_term"] for r in dated)
    return (f"cannot be confirmed as first registration: only {len(rows)} entries were saved (the searched names, not the "
            f"whole register), the detail view shows no registration number, and the register lists only unexpired "
            f"registrations. Dates run from {min(r['date_field'] for r in dated)} to {max(r['date_field'] for r in dated)}; "
            f"{first_of_month} of {len(dated)} expiry dates fall on the first of a month, {gaps[0]:.1f} to {gaps[-1]:.1f} "
            f"years after the date. For {late} entries the gap is not a whole term of 3 or 5 years, which fits a "
            f"renewal granted late. No date is used as M3")


def load_uga(snap: pathlib.Path) -> list[dict]:
    path = REPO / "data" / "extracted" / f"uga_register_{snap.name}.csv"
    if not path.exists():
        raise SystemExit(f"{path} missing; run scripts/extract_uga_register.py first")
    out = []
    with path.open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            out.append({
                "brand": r["name"], "generic": r["generic"], "registration_no": r["reg_no"],
                "date_field": r["registration_date"], "expiry": "", "number_year": "",
                "holder": r["license_holder"], "source_file": path.name,
                "date_is": "first registration" + (" (year only)" if r["date_precision"] == "year" else ""),
            })
    return out


def verdict_uga(rows: list[dict]) -> str:
    path = REPO / "data" / "checks" / "uga_register_editions.csv"
    if not path.exists():
        return "unclear; run scripts/extract_uga_register.py on two editions"
    with path.open(newline="", encoding="utf-8") as fh:
        comp = list(csv.DictReader(fh))
    cols = [c for c in comp[0] if c.startswith("date_")]
    pairs = [(c[cols[0]], c[cols[1]]) for c in comp if c[cols[0]] and c[cols[1]]]
    same_year = sum(a[:4] == b[:4] for a, b in pairs)
    return (f"first registration date: same year in editions {cols[0][5:]} and {cols[1][5:]} for "
            f"{same_year} of {len(pairs)} numbers; up to 2017 most dates give the year only (printed as 1 July)")


REGISTERS = {
    "ZWE": ("Medicines Control Authority of Zimbabwe online register", "Date Registered", load_zwe, None),
    "TZA": ("Tanzania TMDA registered medicines portal", "certificate_issue_date", load_tza, None),
    "UGA": ("National Drug Register of Uganda, human medicines (PDF editions)", "REGISTRATION DATE",
            load_uga, verdict_uga),
    "NGA": ("NAFDAC Greenbook, Nigeria's registered product database", "approval_date", load_nga, verdict_nga),
    "RWA": ("Rwanda FDA list of registered pharmaceutical products", "Reg. Date", load_rwa, verdict_rwa),
    "GHA": ("Ghana FDA product register (search pages saved by hand; pilot vaccine names only)", "Registration Date",
            load_gha, verdict_gha),
}
MATCH_FIELDS = ["iso3", "product_id", "brand", "generic", "registration_no", "date_field", "expiry", "number_year",
                "holder", "source_file", "date_is", "snapshot", "manufacturer"]


def main() -> int:
    summary, matches = [], []
    for iso, (title, field, loader, verdict_of) in REGISTERS.items():
        snap = latest(iso)
        if snap is None:
            print(f"{iso}: no raw files; run scripts/fetch_registers.py {iso}")
            continue
        rows = loader(snap)
        comparable = [r for r in rows if r["number_year"] and r["date_field"]]
        same = sum(r["date_field"][:4] == r["number_year"] for r in comparable)
        later = sum(r["date_field"][:4] > r["number_year"] for r in comparable)
        years = sorted(r["date_field"][:4] for r in rows if r["date_field"])
        share = same / len(comparable) if comparable else 0
        if share >= 0.9:
            verdict = "first registration date"
        elif later / max(len(comparable), 1) >= 0.2:
            verdict = "current licence cycle; year of first registration is in the registration number"
        else:
            verdict = "unclear"
        if verdict_of is not None:
            verdict = verdict_of(rows)
        found = collections.defaultdict(list)
        for r in rows:
            for pid in BRANDS:
                if is_product(pid, r):
                    found[pid].append(r)
                    given = r.get("date_is")
                    entry = {k: v for k, v in r.items() if k in MATCH_FIELDS and k != "date_is"}
                    entry.setdefault("manufacturer", "")
                    matches.append({"iso3": iso, "product_id": pid, **entry,
                                    "date_is": given or ("first registration" if r["date_field"][:4] == r["number_year"]
                                    else "later than the year in the registration number (renewal)"
                                    if r["number_year"] and r["date_field"][:4] > r["number_year"] else "unknown"),
                                    "snapshot": snap.name})
        summary.append({
            "iso3": iso, "register": title, "snapshot": snap.name, "entries": len(rows), "date_field": field,
            "earliest_date": years[0] if years else "", "latest_date": years[-1] if years else "",
            "entries_with_year_in_number": len(comparable),
            "date_year_equals_number_year": same, "date_year_later_than_number_year": later,
            "verdict": verdict,
            "pilot_vaccines_listed": ";".join(sorted(found)),
            "pilot_vaccines_not_listed": ";".join(sorted(set(BRANDS) - set(found))),
        })
        print(f"{iso}: {len(rows)} entries, dates {years[0]} to {years[-1]}; {same} of {len(comparable)} "
              f"date years equal the year in the registration number -> {verdict}")
        print(f"     listed: {', '.join(sorted(found)) or 'none'}; not listed: {', '.join(sorted(set(BRANDS) - set(found)))}")

    def write(path: pathlib.Path, rows: list[dict], fields: list[str] | None = None) -> None:
        if not rows:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields or list(rows[0].keys()), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)

    write(REPO / "data" / "checks" / "register_check.csv", summary)
    matches.sort(key=lambda r: (r["iso3"], r["product_id"], r["number_year"], r["date_field"]))
    write(REPO / "data" / "extracted" / "register_pilot_vaccines.csv", matches, MATCH_FIELDS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
