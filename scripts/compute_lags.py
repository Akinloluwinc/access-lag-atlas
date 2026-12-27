"""Compute the access-lag segments for every pilot pair from data/milestones.csv.

Segments (methods doc):
  A      M1 to M2   time at WHO, including manufacturer response time
  B      M2 to M3   time at the national regulator
  C      M2 to M4   time to a funding decision (runs alongside B; never added to it)
  D      M4 to M5   time from funding to doses in the country
  E      M5 to M6   time from arrival to rollout
  Total  M1 to M6   the headline access lag
Four supplementary segments are also written:
  PQ_to_rollout      M2 to M6   usable where M1 is missing (R21)
  reg_to_rollout     M3 to M6   negative when a country rolled a product out before
                                registering it
  to_first_doses     M1 to M5   the access lag counted to the first doses of any kind
                                (demonstration, pilot, campaign or programme)
  PQ_to_first_doses  M2 to M5   segments C and D together; with A and E it adds up to
                                the Total, and it does not need the funding decision
                                (M4), which is rarely public to the day

Dates keep their precision. A day is itself; a month runs from its first to its
last day; a year from 1 January to 31 December. Each lag is therefore a range,
lag_low to lag_high in months (days / 30.4375), and the two are equal only when
both dates are exact days. No day is ever made up.

Pairs are labelled with their M6 role from data/extracted/m6_roles.csv
(build_m6.py). A product the country never used (other_brand) gets no lags. A
vaccine type the country has not introduced (not_introduced) gets open lags:
the time from the earlier milestone to the end of the WHO data, as a lower bound.

Some recorded dates are only the latest possible date of the event (for example
a registration number issued after the product was first registered). These are
listed in data/reference/milestone_caveats.csv. When the later milestone of a
segment is such a date, the lag is an upper bound; when the earlier one is, a
lower bound. Caveats marked "exclude" take a segment out of the figures. The
summary's medians use only lags without a bound; bounded lags are counted.

Outputs
  data/analysis/lags.csv          one row per pair and segment; "bound" says whether a
                                  caveat makes the lag an upper bound, a lower bound, an
                                  unknown bound, or excluded, and "caveats" gives why
  data/analysis/lag_summary.csv   per segment and role: count of lags without a bound,
                                  medians of their low and high ends, shortest and
                                  longest, and how many were left out as bounded

Usage: python3 scripts/compute_lags.py
"""
from __future__ import annotations

import calendar
import collections
import datetime as dt
import pathlib
import statistics

from build_m4_m5 import EXTRACTED, REPO, read_csv, write_csv

ANALYSIS = REPO / "data" / "analysis"
DAYS_PER_MONTH = 365.25 / 12
SEGMENTS = [
    ("A", "M1", "M2", "core"), ("B", "M2", "M3", "core"), ("C", "M2", "M4", "core"),
    ("D", "M4", "M5", "core"), ("E", "M5", "M6", "core"), ("Total", "M1", "M6", "core"),
    ("PQ_to_rollout", "M2", "M6", "supplementary"), ("reg_to_rollout", "M3", "M6", "supplementary"),
    ("to_first_doses", "M1", "M5", "supplementary"), ("PQ_to_first_doses", "M2", "M5", "supplementary"),
]
CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1, "": 0}
CAVEATS = REPO / "data" / "reference" / "milestone_caveats.csv"


def load_caveats() -> dict:
    """{(product_id, iso3, milestone_code): [(caveat, set of segments or None, reason)]}"""
    out: dict = {}
    names = {s[0] for s in SEGMENTS}
    for r in read_csv(CAVEATS) if CAVEATS.exists() else []:
        if r["caveat"] not in ("upper_bound", "exclude"):
            raise SystemExit(f"milestone_caveats.csv: unknown caveat {r['caveat']!r}")
        segs = {x.strip() for x in r["segments"].split(";") if x.strip()} or None
        if segs and segs - names:
            raise SystemExit(f"milestone_caveats.csv: unknown segment(s) {sorted(segs - names)}")
        if not r["reason"].strip():
            raise SystemExit(f"milestone_caveats.csv: no reason given for {r['product_id']} {r['iso3']} {r['milestone_code']}")
        out.setdefault((r["product_id"], r["iso3"], r["milestone_code"]), []).append((r["caveat"], segs, r["reason"]))
    return out


def interval(date: str, precision: str) -> tuple[dt.date, dt.date]:
    """First and last possible day of a milestone date."""
    parts = [int(p) for p in date.split("-")]
    if precision == "day":
        d = dt.date(*parts)
        return d, d
    if precision == "month":
        y, m = parts[:2]
        return dt.date(y, m, 1), dt.date(y, m, calendar.monthrange(y, m)[1])
    if precision == "year":
        return dt.date(parts[0], 1, 1), dt.date(parts[0], 12, 31)
    raise ValueError(f"unknown precision {precision!r} for {date}")


def months(days: int) -> float:
    return round(days / DAYS_PER_MONTH, 1)


def main() -> int:
    products = [r["product_id"] for r in read_csv(REPO / "data" / "products.csv")]
    countries = [r["iso3"] for r in read_csv(REPO / "data" / "countries.csv")]
    roles = {(r["product_id"], r["iso3"]): r for r in read_csv(EXTRACTED / "m6_roles.csv")}
    through = {r["iso3"]: r["data_through"] for r in read_csv(EXTRACTED / "who_intro_pilot.csv")}
    caveats = load_caveats()
    ms: dict = {}
    for r in read_csv(REPO / "data" / "milestones.csv"):
        ms[(r["product_id"], r["iso3"], r["milestone_code"])] = r
    for key in caveats:
        if key not in ms or ms[key]["status"] != "found":
            print(f"warning: milestone_caveats.csv names {' '.join(key)}, which has no found date in milestones.csv")

    def milestone(pid: str, iso3: str, code: str) -> dict | None:
        return ms.get((pid, "" if code in ("M1", "M2") else iso3, code))

    out = []
    for pid in products:
        for iso3 in countries:
            role = roles.get((pid, iso3), {}).get("role", "unknown")
            for seg, a, b, kind in SEGMENTS:
                ra, rb = milestone(pid, iso3, a), milestone(pid, iso3, b)
                row = {"product_id": pid, "iso3": iso3, "role": role, "segment": seg, "kind": kind,
                       "from_code": a, "to_code": b,
                       "from_date": ra["date"] if ra else "", "from_precision": ra["date_precision"] if ra else "",
                       "to_date": rb["date"] if rb else "", "to_precision": rb["date_precision"] if rb else "",
                       "lag_low_months": "", "lag_high_months": "", "status": "", "bound": "", "flags": "",
                       "min_confidence": "", "caveats": ""}
                found_a = ra is not None and ra["status"] == "found" and ra["date"]
                found_b = rb is not None and rb["status"] == "found" and rb["date"]
                if role == "other_brand":
                    row["status"] = "excluded_other_brand"
                elif found_a and found_b:
                    a0, a1 = interval(ra["date"], ra["date_precision"])
                    b0, b1 = interval(rb["date"], rb["date_precision"])
                    low, high = months((b0 - a1).days), months((b1 - a0).days)
                    flags = []
                    if high < 0:
                        flags.append("negative")
                    elif low < 0:
                        flags.append("order_uncertain")
                    if "year" in (ra["date_precision"], rb["date_precision"]):
                        flags.append("year_precision")
                    conf = min((ra["confidence"], rb["confidence"]), key=lambda c: CONFIDENCE_RANK.get(c, 0))
                    if conf == "low":
                        flags.append("low_confidence")
                    row.update(lag_low_months=low, lag_high_months=high, status="computed",
                               flags=";".join(flags), min_confidence=conf)
                    applies = {code: [c for c in caveats.get((pid, "" if code in ("M1", "M2") else iso3, code), [])
                                      if c[1] is None or seg in c[1]] for code in (a, b)}
                    kinds = {code: {c[0] for c in cs} for code, cs in applies.items()}
                    if "exclude" in kinds[a] | kinds[b]:
                        row["bound"] = "excluded"
                    elif "upper_bound" in kinds[a] and "upper_bound" in kinds[b]:
                        row["bound"] = "unknown_bound"
                    elif "upper_bound" in kinds[b]:
                        row["bound"] = "upper_bound"
                    elif "upper_bound" in kinds[a]:
                        row["bound"] = "lower_bound"
                    row["caveats"] = " ".join(f"{code}: {c[2]}" for code, cs in applies.items() for c in cs)
                elif found_a and b == "M6" and role == "not_introduced":
                    end = dt.date(int(through.get(iso3) or dt.date.today().year), 12, 31)
                    a0, a1 = interval(ra["date"], ra["date_precision"])
                    row.update(lag_low_months=months((end - a1).days), status="open",
                               flags=f"not_introduced_through_{end.year}", min_confidence=ra["confidence"])
                else:
                    missing = [c for c, f in ((a, found_a), (b, found_b)) if not f]
                    row["status"] = "missing_" + "_".join(missing)
                out.append(row)

    ANALYSIS.mkdir(parents=True, exist_ok=True)
    write_csv(ANALYSIS / "lags.csv", list(out[0]), out)

    summary = []
    groups = collections.defaultdict(list)
    for r in out:
        if r["status"] == "computed":
            groups[(r["segment"], r["role"])].append(r)
    for (seg, role), rows in sorted(groups.items(), key=lambda kv: ([s[0] for s in SEGMENTS].index(kv[0][0]), kv[0][1])):
        clean = [r for r in rows if not r["bound"]]
        lows = [r["lag_low_months"] for r in clean]
        highs = [r["lag_high_months"] for r in clean]
        summary.append({"segment": seg, "role": role, "pairs": len(clean),
                        "median_low_months": round(statistics.median(lows), 1) if clean else "",
                        "median_high_months": round(statistics.median(highs), 1) if clean else "",
                        "shortest_low_months": min(lows) if clean else "",
                        "longest_high_months": max(highs) if clean else "",
                        "negative": sum("negative" in r["flags"] for r in clean),
                        "year_precision": sum("year_precision" in r["flags"] for r in clean),
                        "bounded_or_excluded": len(rows) - len(clean)})
    write_csv(ANALYSIS / "lag_summary.csv", list(summary[0]), summary)

    counts = collections.Counter((r["segment"], r["status"]) for r in out)
    print(f"{len(out)} segment rows for {len(products) * len(countries)} pairs")
    for seg, *_ in SEGMENTS:
        print(f"  {seg:15}", ", ".join(f"{s} {n}" for (g, s), n in sorted(counts.items()) if g == seg))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
