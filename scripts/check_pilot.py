"""Quality check of the whole pilot dataset before any figure is quoted.

It reads data/milestones.csv and everything it leans on, and writes one row per
finding to data/checks/pilot_qc.csv. Nothing is changed.

Checks
  grid        every product has one M1 and one M2 row; every pair has one row each
              for M3 to M6; no row is doubled
  fields      status, precision and confidence are from the allowed lists; a found
              row has a valid date of the stated precision and quoted evidence; a row
              without a date has none
  sources     every source_id is in data/sources.csv; an archived copy that is named
              exists or, where the archive is not included, is in sources/manifest.csv;
              found rows whose source has no archived copy yet are listed
  roles       M6 is found for pairs the country introduced with this product,
              not_found where the brand is not known and not_applicable for the
              rest; the M6 date equals the curated event
  caveats     every row of milestone_caveats.csv points at a found date
  order       where two milestones of a pair are both found, the earlier one should
              not come after the later one; year and month dates are read as ranges
  shipments   a first delivery (M5) taken from the UNICEF reports equals the earliest
              delivery of that product to that country in pilot_shipments.csv, and
              no earlier delivery is on record for a pair with a later M5
  who_intro   the year of a first introduction (M6) is within one year of the first
              year WHO records for the vaccine type
  extracts    a row that differs from the script output in data/extracted/ is listed
              (hand edits are expected; each should say why in its notes)
  lags        data/analysis/lags.csv equals a fresh, independent calculation

Severity: "error" needs a fix; "review" is a real oddity in the data that a reader
should know about (most out-of-order pairs are findings, not mistakes); "note" is
for the record.

Usage: python3 scripts/check_pilot.py     (exit status 1 if any error)
"""
from __future__ import annotations

import calendar
import collections
import datetime as dt
import re

from build_m4_m5 import EXTRACTED, REPO, read_csv, write_csv

from atlas.build import archived_as, load_manifest_hashes

CHECKS = REPO / "data" / "checks"
STATUSES = {"found", "not_found", "not_applicable"}
PRECISIONS = {"day": r"\d{4}-\d{2}-\d{2}", "month": r"\d{4}-\d{2}", "year": r"\d{4}"}
CONFIDENCES = {"high", "medium", "low"}
ORDER_PAIRS = [("M1", "M2"), ("M2", "M3"), ("M2", "M4"), ("M2", "M5"), ("M2", "M6"), ("M3", "M5"),
               ("M3", "M6"), ("M4", "M5"), ("M4", "M6"), ("M5", "M6")]
SEGMENTS = {"A": ("M1", "M2"), "B": ("M2", "M3"), "C": ("M2", "M4"), "D": ("M4", "M5"), "E": ("M5", "M6"),
            "Total": ("M1", "M6"), "PQ_to_rollout": ("M2", "M6"), "reg_to_rollout": ("M3", "M6"),
            "to_first_doses": ("M1", "M5"), "PQ_to_first_doses": ("M2", "M5")}
USED_ROLES = {"first_introduction", "switch", "addition"}


def interval(date: str, precision: str) -> tuple[dt.date, dt.date]:
    parts = [int(p) for p in date.split("-")]
    if precision == "day":
        return dt.date(*parts), dt.date(*parts)
    if precision == "month":
        return dt.date(parts[0], parts[1], 1), dt.date(parts[0], parts[1], calendar.monthrange(*parts[:2])[1])
    return dt.date(parts[0], 1, 1), dt.date(parts[0], 12, 31)


def main() -> int:
    out: list[dict] = []

    def add(check, severity, detail, pid="", iso3="", code=""):
        out.append({"check": check, "severity": severity, "product_id": pid, "iso3": iso3,
                    "milestone_code": code, "detail": detail})

    products = [r["product_id"] for r in read_csv(REPO / "data" / "products.csv")]
    countries = [r["iso3"] for r in read_csv(REPO / "data" / "countries.csv")]
    rows = read_csv(REPO / "data" / "milestones.csv")
    sources = {r["source_id"]: r for r in read_csv(REPO / "data" / "sources.csv")}
    roles = {(r["product_id"], r["iso3"]): r for r in read_csv(EXTRACTED / "m6_roles.csv")}
    events = {(r["product_id"], r["iso3"]): r for r in read_csv(REPO / "data" / "reference" / "m6_events.csv")}
    caveats = read_csv(REPO / "data" / "reference" / "milestone_caveats.csv")
    bounded = {(r["product_id"], r["iso3"], r["milestone_code"]) for r in caveats}

    # grid
    seen = collections.Counter((r["product_id"], r["iso3"], r["milestone_code"]) for r in rows)
    expected = {(p, "", m) for p in products for m in ("M1", "M2")} | \
               {(p, c, m) for p in products for c in countries for m in ("M3", "M4", "M5", "M6")}
    for key in sorted(expected - set(seen)):
        add("grid", "error", "row missing", *key)
    for key in sorted(set(seen) - expected):
        add("grid", "error", "row not expected (unknown product, country or milestone)", *key)
    for key, n in sorted(seen.items()):
        if n > 1:
            add("grid", "error", f"{n} rows for the same milestone", *key)
    ms = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in rows}

    # fields
    for r in rows:
        key = (r["product_id"], r["iso3"], r["milestone_code"])
        if r["status"] not in STATUSES:
            add("fields", "error", f"unknown status {r['status']!r}", *key)
        if r["confidence"] not in CONFIDENCES:
            add("fields", "error", f"unknown confidence {r['confidence']!r}", *key)
        if r["status"] == "found":
            pattern = PRECISIONS.get(r["date_precision"])
            if not pattern or not re.fullmatch(pattern, r["date"]):
                add("fields", "error", f"date {r['date']!r} does not fit precision {r['date_precision']!r}", *key)
            else:
                try:
                    first, last = interval(r["date"], r["date_precision"])
                    if first > dt.date.today():
                        add("fields", "error", f"date {r['date']} is in the future", *key)
                except ValueError:
                    add("fields", "error", f"date {r['date']!r} is not a real date", *key)
            if not r["evidence"].strip():
                add("fields", "error", "found date without quoted evidence", *key)
        elif r["date"] or r["date_precision"]:
            add("fields", "error", f"status {r['status']} but a date or precision is filled in", *key)

    # sources
    no_copy = collections.defaultdict(list)
    for r in rows:
        key = (r["product_id"], r["iso3"], r["milestone_code"])
        src = sources.get(r["source_id"])
        if src is None:
            add("sources", "error", f"source_id {r['source_id']!r} is not in sources.csv", *key)
        elif r["status"] == "found" and src["archived_copy"].strip() in ("", "none yet"):
            no_copy[r["source_id"]].append("/".join(k for k in key if k))
    manifest_hashes = load_manifest_hashes()
    for sid, src in sources.items():
        copy = src["archived_copy"].strip()
        if copy and copy != "none yet" and archived_as(copy, manifest_hashes) == "missing":
            add("sources", "error", f"archived copy {copy} of {sid} is missing")
    for sid, keys in sorted(no_copy.items()):
        add("sources", "review", f"{sid} has no archived copy yet; it carries {len(keys)} found date(s): " + ", ".join(keys))

    # roles
    for p in products:
        for c in countries:
            role = roles.get((p, c), {}).get("role")
            m6 = ms.get((p, c, "M6"))
            if role is None:
                add("roles", "error", "pair has no role in m6_roles.csv", p, c, "M6")
            elif m6 is None:
                continue
            elif role in USED_ROLES:
                ev = events.get((p, c))
                if m6["status"] != "found":
                    add("roles", "error", f"role {role} but M6 is {m6['status']}", p, c, "M6")
                elif ev is None:
                    add("roles", "error", f"role {role} but no event in m6_events.csv", p, c, "M6")
                elif (ev["date"], ev["date_precision"], ev["event"]) != (m6["date"], m6["date_precision"], role):
                    add("roles", "error", f"M6 {m6['date']} ({role}) differs from the curated event "
                                          f"{ev['date']} ({ev['event']})", p, c, "M6")
            elif m6["status"] != ("not_found" if role == "brand_unknown" else "not_applicable"):
                add("roles", "error", f"role {role} but M6 is {m6['status']}", p, c, "M6")

    # caveats
    for r in caveats:
        key = (r["product_id"], r["iso3"], r["milestone_code"])
        if key not in ms or ms[key]["status"] != "found":
            add("caveats", "error", "caveat points at a milestone with no found date", *key)

    # order
    for p in products:
        for c in countries:
            role = roles.get((p, c), {}).get("role", "")
            for a, b in ORDER_PAIRS:
                ka, kb = (p, "" if a in ("M1", "M2") else c, a), (p, "" if b in ("M1", "M2") else c, b)
                ra, rb = ms.get(ka), ms.get(kb)
                if not ra or not rb or ra["status"] != "found" or rb["status"] != "found":
                    continue
                a0, a1 = interval(ra["date"], ra["date_precision"])
                b0, b1 = interval(rb["date"], rb["date_precision"])
                marks = [f"{m} is only a latest-possible date" for m, k in ((a, ka), (b, kb)) if k in bounded]
                tail = f" [{role}]" + (f" ({'; '.join(marks)})" if marks else "")
                if b1 < a0:
                    add("order", "review", f"{b} {rb['date']} comes before {a} {ra['date']}, by "
                                           f"{round((a0 - b1).days / 30.4375, 1)} to {round((a1 - b0).days / 30.4375, 1)} months" + tail,
                        p, c, f"{a}>{b}")
                elif b0 < a1 and (a0, a1) != (b0, b1) and not (a0 <= b0 and b1 <= a1) and not (b0 <= a0 and a1 <= b1):
                    add("order", "note", f"order of {a} {ra['date']} and {b} {rb['date']} cannot be told at this precision" + tail,
                        p, c, f"{a}?{b}")

    # shipments
    first_delivery: dict = {}
    for r in read_csv(EXTRACTED / "pilot_shipments.csv"):
        d = r["actual_delivery_date"]
        if d:
            k = (r["product_id"], r["iso3"])
            first_delivery[k] = min(first_delivery.get(k, d), d)
    for p in products:
        for c in countries:
            m5 = ms.get((p, c, "M5"))
            ship = first_delivery.get((p, c))
            if not m5:
                continue
            if m5["status"] == "found" and m5["source_id"].startswith("unicef_gavi"):
                if m5["date"] != ship:
                    add("shipments", "error", f"M5 {m5['date']} is not the earliest delivery in pilot_shipments.csv ({ship})", p, c, "M5")
            elif m5["status"] == "found" and ship and interval(m5["date"], m5["date_precision"])[0] > dt.date.fromisoformat(ship):
                add("shipments", "error", f"M5 {m5['date']} is later than a UNICEF delivery on {ship}", p, c, "M5")
            elif m5["status"] == "not_found" and ship and roles.get((p, c), {}).get("role") in USED_ROLES:
                m6 = ms.get((p, c, "M6"))
                when = m6["date"] if m6 and m6["status"] == "found" else "?"
                add("shipments", "note", f"M5 not found: introduced {when}, before the public shipment reports begin (earliest visible delivery {ship})", p, c, "M5")
            elif m5["status"] == "not_found" and ship:
                add("shipments", "review", f"M5 not found although a delivery on {ship} is in pilot_shipments.csv", p, c, "M5")

    # who_intro
    for (p, c), role in roles.items():
        m6 = ms.get((p, c, "M6"))
        if role["role"] != "first_introduction" or not m6 or m6["status"] != "found":
            continue
        who = role["who_first_year"]
        if who and abs(int(m6["date"][:4]) - int(who)) > 1:
            add("who_intro", "review", f"M6 {m6['date']} is more than a year from WHO's first year {who}", p, c, "M6")

    # extracts
    extracted: dict = {}
    for name in ("m3_from_registers.csv", "m4_m5_from_shipments.csv", "m6_from_intro.csv"):
        for r in read_csv(EXTRACTED / name):
            extracted[(r["product_id"], r["iso3"], r["milestone_code"])] = (name, r)
    for key, r in ms.items():
        if key not in extracted:
            if key[2] not in ("M1", "M2"):
                add("extracts", "note", "typed by hand: no script output holds this row; " +
                    ("its notes say why" if r["notes"].strip() else "NO NOTE SAYS WHY"), *key)
            continue
        name, e = extracted[key]
        diff = [f for f in ("date", "date_precision", "status", "source_id") if r[f] != e[f]]
        if diff:
            explained = "notes say why" if "rule change" in r["notes"] or "Before" in r["notes"] or r["notes"] != e["notes"] else "NO NOTE SAYS WHY"
            add("extracts", "note", f"differs from {name} in {', '.join(diff)} (script: {e['status']} {e['date'] or '-'}; "
                                    f"dataset: {r['status']} {r['date'] or '-'}); {explained}", *key)

    # lags
    lags = read_csv(REPO / "data" / "analysis" / "lags.csv")
    through = {r["iso3"]: r["data_through"] for r in read_csv(EXTRACTED / "who_intro_pilot.csv")}
    wrong = 0
    for r in lags:
        a, b = SEGMENTS[r["segment"]]
        ra = ms.get((r["product_id"], "" if a in ("M1", "M2") else r["iso3"], a))
        rb = ms.get((r["product_id"], "" if b in ("M1", "M2") else r["iso3"], b))
        fa = bool(ra and ra["status"] == "found")
        fb = bool(rb and rb["status"] == "found")
        want: tuple = ("", "")
        if r["role"] != "other_brand" and fa and fb:
            a0, a1 = interval(ra["date"], ra["date_precision"])
            b0, b1 = interval(rb["date"], rb["date_precision"])
            want = (str(round((b0 - a1).days / 30.4375, 1)), str(round((b1 - a0).days / 30.4375, 1)))
        elif r["role"] == "not_introduced" and fa and b == "M6":
            end = dt.date(int(through[r["iso3"]]), 12, 31)
            want = (str(round((end - interval(ra["date"], ra["date_precision"])[1]).days / 30.4375, 1)), "")
        if (r["lag_low_months"], r["lag_high_months"]) != want:
            wrong += 1
            add("lags", "error", f"lags.csv has {r['lag_low_months'] or '-'} to {r['lag_high_months'] or '-'}, "
                                 f"recalculated {want[0] or '-'} to {want[1] or '-'}", r["product_id"], r["iso3"], r["segment"])
    add("lags", "note", f"{len(lags) - wrong} of {len(lags)} rows of lags.csv match an independent recalculation")

    order = {"error": 0, "review": 1, "note": 2}
    out.sort(key=lambda r: (order[r["severity"]], r["check"], r["product_id"], r["iso3"], r["milestone_code"]))
    CHECKS.mkdir(parents=True, exist_ok=True)
    write_csv(CHECKS / "pilot_qc.csv", ["check", "severity", "product_id", "iso3", "milestone_code", "detail"], out)
    counts = collections.Counter((r["severity"], r["check"]) for r in out)
    print(f"{len(rows)} milestone rows checked; {len(out)} findings written to data/checks/pilot_qc.csv")
    for sev in ("error", "review", "note"):
        parts = [f"{chk} {n}" for (s, chk), n in sorted(counts.items()) if s == sev]
        print(f"  {sev:7}", ", ".join(parts) or "none")
    return 1 if any(r["severity"] == "error" for r in out) else 0


if __name__ == "__main__":
    raise SystemExit(main())
