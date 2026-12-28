"""Compute the lag segments for the medicines slice from data/medicines/milestones.csv.

Same arithmetic as compute_lags.py for the vaccine pilot: dates keep their
precision, so each lag is a range in months, and no day is made up.

Segments
  A      M1 to M2   first stringent approval to WHO prequalification (or FDA tentative approval)
  B      M2 to M3   to first national registration
  C      M2 to M4   to first Global Fund purchase order
  D      M4 to M5   order to first delivery
  E      M5 to M6   delivery to first use in the national programme (M6: TB medicines only so far)
  Total  M1 to M6
and, because many medicines were bought on the strength of a stringent approval
long before any version was prequalified, three that do not pass through M2:
  approval_to_registration   M1 to M3
  approval_to_delivery       M1 to M5
  registration_to_delivery   M3 to M5   negative when a country received the medicine
                                        before registering any version

data/medicines/milestone_caveats.csv marks dates that are only the latest
possible date of the event (upper_bound). A lag that ends on such a date is an
upper bound ("at most"); one that starts on it is a lower bound ("at least");
with both, the bound is unknown. A date marked exclude is kept but not counted:
its lags get the bound "excluded". The summary keeps the kinds apart.

Outputs
  data/medicines/analysis/lags.csv          one row per product, country and segment
  data/medicines/analysis/lag_summary.csv   per segment: how many lags, medians by kind of bound

Usage: python3 scripts/compute_med_lags.py
"""
from __future__ import annotations

import collections
import statistics

from compute_lags import CONFIDENCE_RANK, interval, months
from med_products import MED, countries, products, read_csv, write_csv

SEGMENTS = [
    ("A", "M1", "M2"), ("B", "M2", "M3"), ("C", "M2", "M4"), ("D", "M4", "M5"), ("E", "M5", "M6"), ("Total", "M1", "M6"),
    ("approval_to_registration", "M1", "M3"), ("approval_to_delivery", "M1", "M5"), ("registration_to_delivery", "M3", "M5"),
]


def main() -> int:
    ms = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in read_csv(MED / "milestones.csv")}
    caveats = collections.defaultdict(list)
    for r in read_csv(MED / "milestone_caveats.csv"):
        if r["caveat"] not in ("upper_bound", "exclude"):
            raise SystemExit(f"milestone_caveats.csv: unknown caveat {r['caveat']!r}")
        caveats[(r["product_id"], r["iso3"], r["milestone_code"])].append((r["caveat"], r["reason"]))

    def key(pid, iso, code):
        return pid, "" if code in ("M1", "M2") else iso, code

    out = []
    for p in products():
        for c in countries():
            pid, iso = p["product_id"], c["iso3"]
            for seg, a, b in SEGMENTS:
                ra, rb = ms.get(key(pid, iso, a)), ms.get(key(pid, iso, b))
                row = {"product_id": pid, "iso3": iso, "segment": seg, "from_code": a, "to_code": b,
                       "from_date": ra["date"] if ra else "", "to_date": rb["date"] if rb else "",
                       "lag_low_months": "", "lag_high_months": "", "status": "", "bound": "", "flags": "",
                       "min_confidence": "", "caveats": ""}
                found_a = ra is not None and ra["status"] == "found"
                found_b = rb is not None and rb["status"] == "found"
                if not (found_a and found_b):
                    row["status"] = "missing_" + "_".join(code for code, f in ((a, found_a), (b, found_b)) if not f)
                    out.append(row)
                    continue
                a0, a1 = interval(ra["date"], ra["date_precision"])
                b0, b1 = interval(rb["date"], rb["date_precision"])
                low, high = months((b0 - a1).days), months((b1 - a0).days)
                flags = ["negative"] if high < 0 else (["order_uncertain"] if low < 0 else [])
                if "day" != ra["date_precision"] or "day" != rb["date_precision"]:
                    flags.append("coarse_precision")
                ca, cb = caveats.get(key(pid, iso, a), []), caveats.get(key(pid, iso, b), [])
                excluded = "exclude" in {kind for kind, _ in ca + cb}
                row.update(lag_low_months=low, lag_high_months=high, status="computed", flags=";".join(flags),
                           min_confidence=min((ra["confidence"], rb["confidence"]), key=lambda x: CONFIDENCE_RANK.get(x, 0)),
                           bound=("excluded" if excluded else "unknown_bound" if ca and cb else
                                  "upper_bound" if cb else "lower_bound" if ca else ""),
                           caveats=" ".join([f"{a}: {x}" for _, x in ca] + [f"{b}: {x}" for _, x in cb]))
                out.append(row)
    write_csv(MED / "analysis" / "lags.csv", list(out[0]), out)

    summary = []
    for seg, a, b in SEGMENTS:
        rows = [r for r in out if r["segment"] == seg]
        done = [r for r in rows if r["status"] == "computed"]
        line = {"segment": seg, "from_code": a, "to_code": b, "pairs": len(rows), "computed": len(done),
                "negative": sum("negative" in r["flags"] for r in done)}
        for kind in ("", "upper_bound", "lower_bound", "unknown_bound"):
            part = [r for r in done if r["bound"] == kind]
            name = kind or "no_bound"
            line[name] = len(part)
            line[f"{name}_median_low"] = round(statistics.median(r["lag_low_months"] for r in part), 1) if part else ""
            line[f"{name}_median_high"] = round(statistics.median(r["lag_high_months"] for r in part), 1) if part else ""
        line["excluded"] = sum(r["bound"] == "excluded" for r in done)
        summary.append(line)
    write_csv(MED / "analysis" / "lag_summary.csv", list(summary[0]), summary)
    for s in summary:
        print(f"  {s['segment']:26} computed {s['computed']:3} of {s['pairs']}  negative {s['negative']:2}  "
              f"no bound {s['no_bound']:2}  at most {s['upper_bound']:2}  at least {s['lower_bound']:2}  "
              f"unknown {s['unknown_bound']:2}  excluded {s['excluded']:2}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
