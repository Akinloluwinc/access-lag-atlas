"""Tables behind the pilot findings, so that no figure in the write-up is typed in.

Reads data/analysis/lags.csv (compute_lags.py) and writes

  data/analysis/pair_lags.csv   one row per pair the country can be timed on (not
                                other_brand): every segment as "low..high" months, with
                                "<=" / ">=" where a caveat makes it only a bound, ">" for
                                a lag that is still open, "x" where it is excluded
  data/analysis/findings.csv    the grouped figures quoted in the findings: the total
                                lag by product, by country, by year of first approval
                                and overall; the share of the
                                total that falls after WHO prequalification; the time
                                from prequalification to rollout by product; and the
                                registration and first-dose segments

Medians use only lags that are computed and carry no bound, as in lag_summary.csv.
A group median is the median of the low ends and of the high ends.

Usage: python3 scripts/build_findings.py   (after compute_lags.py)
"""
from __future__ import annotations

import collections
import statistics

from build_m4_m5 import REPO, read_csv, write_csv

ANALYSIS = REPO / "data" / "analysis"
SEGMENTS = ["A", "B", "C", "D", "E", "Total", "PQ_to_rollout", "reg_to_rollout", "to_first_doses", "PQ_to_first_doses"]
MARK = {"upper_bound": "<=", "lower_bound": ">=", "unknown_bound": "~", "excluded": "x", "": ""}


def cell(r: dict) -> str:
    if r["status"] == "computed":
        lo, hi = r["lag_low_months"], r["lag_high_months"]
        return MARK[r["bound"]] + (lo if lo == hi else f"{lo}..{hi}")
    if r["status"] == "open":
        return ">" + r["lag_low_months"]
    return ""


def main() -> int:
    lags = read_csv(ANALYSIS / "lags.csv")
    names = {r["product_id"]: r["brand_name"] for r in read_csv(REPO / "data" / "products.csv")}
    countries = {r["iso3"]: r["name"] for r in read_csv(REPO / "data" / "countries.csv")}
    pairs: dict = collections.defaultdict(dict)
    for r in lags:
        pairs[(r["product_id"], r["iso3"], r["role"])][r["segment"]] = r

    wide = [{"product_id": p, "iso3": c, "role": role, **{s: cell(segs[s]) for s in SEGMENTS}}
            for (p, c, role), segs in pairs.items() if role != "other_brand"]
    write_csv(ANALYSIS / "pair_lags.csv", ["product_id", "iso3", "role"] + SEGMENTS, wide)

    def clean(segment: str, roles=("first_introduction",), where=lambda p, c: True) -> list[dict]:
        return [r for r in lags if r["segment"] == segment and r["role"] in roles
                and r["status"] == "computed" and not r["bound"] and where(r["product_id"], r["iso3"])]

    out: list[dict] = []

    def add(figure: str, group: str, rows: list[dict], note: str = "") -> None:
        if not rows:
            out.append({"figure": figure, "group": group, "pairs": 0, "note": note})
            return
        lows = [float(r["lag_low_months"]) for r in rows]
        highs = [float(r["lag_high_months"]) for r in rows]
        out.append({"figure": figure, "group": group, "pairs": len(rows),
                    "median_low_months": round(statistics.median(lows), 1),
                    "median_high_months": round(statistics.median(highs), 1),
                    "shortest_months": min(lows), "longest_months": max(highs),
                    "which": "; ".join(f"{r['product_id']} {r['iso3']}" for r in rows), "note": note})

    first = ("first_introduction",)
    used = ("first_introduction", "switch", "addition")
    add("total_M1_to_M6", "all first introductions", clean("Total"),
        "R21 left out: its start date is only an upper bound")
    for p, brand in names.items():
        add("total_M1_to_M6", f"product: {brand}", clean("Total", first, lambda a, b, p=p: a == p))
    for c, name in countries.items():
        add("total_M1_to_M6", f"country: {name}", clean("Total", first, lambda a, b, c=c: b == c))
    add("PQ_to_rollout_M2_to_M6", "all first introductions", clean("PQ_to_rollout"))
    for p, brand in names.items():
        add("PQ_to_rollout_M2_to_M6", f"product: {brand}", clean("PQ_to_rollout", used, lambda a, b, p=p: a == p),
            "first introductions, switches and additions")
    # cohorts: by the year of first approval (M1), and by the period of introduction (M6)
    approved = {r["product_id"]: r["from_date"][:4] for r in lags if r["segment"] == "A" and r["from_date"]}
    launched = {(r["product_id"], r["iso3"]): int(r["to_date"][:4]) for r in lags if r["segment"] == "Total" and r["to_date"]}
    for year in sorted(set(approved.values())):
        brands = ", ".join(names[p] for p in names if approved.get(p) == year)
        add("total_M1_to_M6", f"first approved {year}", clean("Total", first, lambda a, b, y=year: approved.get(a) == y), brands)
        add("PQ_to_rollout_M2_to_M6", f"first approved {year}",
            clean("PQ_to_rollout", first, lambda a, b, y=year: approved.get(a) == y), brands)
    for label, lo, hi in (("2011 to 2015", 2011, 2015), ("2016 to 2020", 2016, 2020), ("2021 to 2025", 2021, 2025)):
        add("PQ_to_rollout_M2_to_M6", f"introduced {label}",
            clean("PQ_to_rollout", first, lambda a, b, lo=lo, hi=hi: lo <= launched.get((a, b), 0) <= hi),
            "grouped by the year of programme introduction, not of approval")
    add("A_M1_to_M2", "all first introductions", clean("A"), "one value per product, repeated for each country that used it")
    add("B_M2_to_M3", "all first introductions", clean("B"))
    add("reg_to_rollout_M3_to_M6", "all first introductions", clean("reg_to_rollout"))
    both = {(r["product_id"], r["iso3"]) for r in clean("B")} & {(r["product_id"], r["iso3"]) for r in clean("reg_to_rollout")} \
        & {(r["product_id"], r["iso3"]) for r in clean("Total")}
    for seg, label in (("A", "A_M1_to_M2"), ("B", "B_M2_to_M3"), ("reg_to_rollout", "reg_to_rollout_M3_to_M6"), ("Total", "total_M1_to_M6")):
        add(label, "pairs with every date from approval to rollout", clean(seg, first, lambda a, b: (a, b) in both),
            "the same pairs in each of the four rows, so the three steps add up to the total")
    add("E_M5_to_M6", "all first introductions", clean("E"))
    add("PQ_to_first_doses_M2_to_M5", "all pairs used", clean("PQ_to_first_doses", used))
    add("to_first_doses_M1_to_M5", "all pairs used", clean("to_first_doses", used))

    # share of the total lag that falls after WHO prequalification
    shares_low, shares_high, which = [], [], []
    for (p, c, role), segs in pairs.items():
        t, a = segs["Total"], segs["A"]
        if role != "first_introduction" or t["status"] != "computed" or t["bound"] or a["bound"]:
            continue
        a_months = float(a["lag_low_months"])
        shares_low.append(1 - a_months / float(t["lag_low_months"]))
        shares_high.append(1 - a_months / float(t["lag_high_months"]))
        which.append(f"{p} {c}")
    out.append({"figure": "share_of_total_after_PQ", "group": "all first introductions", "pairs": len(which),
                "median_low_months": "", "median_high_months": "",
                "median_share_low": round(statistics.median(shares_low), 2),
                "median_share_high": round(statistics.median(shares_high), 2),
                "smallest_share": round(min(shares_low), 2), "largest_share": round(max(shares_high), 2),
                "which": "; ".join(which), "note": "1 minus (M1 to M2) / (M1 to M6), per pair"})

    counts = collections.Counter(role for (_, _, role) in pairs)
    for role, n in sorted(counts.items()):
        out.append({"figure": "pairs_by_role", "group": role, "pairs": n})
    open_lags = [r for r in lags if r["segment"] == "Total" and r["status"] == "open"]
    for p, brand in names.items():
        rows = [r for r in open_lags if r["product_id"] == p]
        if rows:
            out.append({"figure": "open_total_lag", "group": f"product: {brand}", "pairs": len(rows),
                        "shortest_months": min(float(r["lag_low_months"]) for r in rows),
                        "which": "; ".join(f"{r['product_id']} {r['iso3']}" for r in rows),
                        "note": "months from first approval to the end of the WHO introduction data, still counting"})

    for year in sorted(set(approved.values())):
        waiting = [r for r in open_lags if approved.get(r["product_id"]) == year]
        out.append({"figure": "open_total_lag", "group": f"first approved {year}", "pairs": len(waiting),
                    "which": "; ".join(f"{r['product_id']} {r['iso3']}" for r in waiting),
                    "note": "pairs of this cohort whose vaccine type the country has not introduced"})

    fields = ["figure", "group", "pairs", "median_low_months", "median_high_months", "shortest_months", "longest_months",
              "median_share_low", "median_share_high", "smallest_share", "largest_share", "which", "note"]
    write_csv(ANALYSIS / "findings.csv", fields, [{f: r.get(f, "") for f in fields} for r in out])
    print(f"{len(wide)} pairs in pair_lags.csv; {len(out)} figures in findings.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
