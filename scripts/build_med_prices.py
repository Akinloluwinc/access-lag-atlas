"""Add a price layer to the medicines slice from the Global Fund transaction file.

The Global Fund's Price & Quality Reporting file (already saved for M4 and M5)
gives, for every transaction, the number of packs, the price of one pack in US
dollars and how many tablets, vials or sachets a pack holds. This script turns
that into a price per unit and sets it beside each lag.

  unit price = price of one pack (USD) / units in the pack

so a bottle of 30 tablets and a bottle of 90 can be compared. Prices are the
dollars of the day (not adjusted for inflation). Where the file says freight
was "Reported separately" the price is for the goods only; where it says
"Embedded in unit cost" freight is inside the price (the freight column of
transactions.csv says which).

Nothing is corrected. A transaction whose unit price is more than four times,
or less than a quarter of, the worldwide median for the same product, strength
and form delivered in the same year is flagged "far_from_typical" (it may be an
originator's price, a donation recorded at a token price, or an entry error
such as the price of one vial typed as the price of a pack of five). Flagged
transactions stay in transactions.csv but are left out of every median, mean,
minimum and maximum. The flag is only set where at least five transactions
make up the comparison. Four is wide enough to keep the two price tiers some
makers set (bedaquiline was 900 or 3,000 dollars a course in 2015) and narrow
enough to catch a pack-of-five slip.

The same limit applies as for M4 and M5: the file holds only what the Global
Fund financed. The "first delivery" priced here is the first Global Fund
delivery, and other buyers may have paid other prices.

Outputs
  data/medicines/prices/transactions.csv       every transaction for the slice's products
                                               and countries, with its unit price
  data/medicines/prices/reference_by_year.csv  worldwide: per product, strength and form and
                                               delivery year, the typical price across every
                                               country in the Global Fund file
  data/medicines/prices/by_year.csv            the same per country of the slice, beside the
                                               worldwide median of that year
  data/medicines/analysis/lag_prices.csv       one row per product and country: the headline
                                               lags, the price at the first Global Fund
                                               delivery, the worldwide median that year, the
                                               worldwide median in the first year anyone
                                               received the product, the latest price, and the cost per person where a
                                               standard dose exists (reference/price_units.csv)
  data/medicines/analysis/price_summary.csv    one row per product: how the worldwide price
                                               moved, and what the slice's countries paid at
                                               their first delivery

Run after build_medicines.py and compute_med_lags.py. `python3 -m atlas build`
refreshes the lag columns of lag_prices.csv (refresh_lags) and price_summary.csv
(refresh_summary) by itself.

Usage: python3 scripts/build_med_prices.py
"""
from __future__ import annotations

import collections
import csv
import gzip
import re
import statistics

from med_products import MED, RAW, classify, countries, products, read_csv, write_csv

PRICES = MED / "prices"
FAR = 4.0          # flag a unit price this many times above or below the year's worldwide median
MIN_GROUP = 5      # ...but only where the median rests on at least this many transactions
LAG_SEGMENTS = ["approval_to_registration", "approval_to_delivery", "registration_to_delivery", "Total"]
OTHER_DELIVERY = re.compile(r"^The dataset's first delivery \([^)]*\) comes from another source; the price is that of the "
                            r"first Global Fund delivery\.\s*")


def number(text: str) -> float | None:
    try:
        return float((text or "").replace(",", ""))
    except ValueError:
        return None


def iso_date(value: str) -> str:
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", value or "")
    return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}" if m else ""


def presentation(description: str) -> str:
    """The file's strength and form, tidied: '60mg+180mg | Tablet.' -> '60mg+180mg | tablet'."""
    strength, _, form = description.partition("|")
    form = re.sub(r"\s+", " ", form).strip(" .").lower()
    form = {"tab": "tablet", "dispers tab": "dispersible tablet"}.get(form, form)
    return f"{strength.strip()} | {form}"


def unit_of(form: str) -> str:
    return "vial" if "inj" in form else "sachet" if "granule" in form else "tablet"


def snapshot():
    """Newest snapshot folder that holds the Global Fund file."""
    folders = sorted(p for p in RAW.iterdir() if (p / "gf_pqr_transactions.csv.gz").exists()) if RAW.exists() else []
    if not folders:
        raise SystemExit(f"no Global Fund file under {RAW}; run fetch_medicine_sources.py gf first")
    return folders[-1]


def load(snap) -> list[dict]:
    """Every transaction of the ten products, worldwide, with its three measures on one row."""
    iso_of = {c["global_fund_name"]: c["iso3"] for c in countries()}
    found: dict[str, dict | None] = {}
    with gzip.open(snap / "gf_pqr_transactions.csv.gz", "rt", encoding="utf-8-sig", errors="replace", newline="") as fh:
        for r in csv.DictReader(fh):
            key = r["Primary Key"]
            if key not in found:
                strength, _, form = r["Description "].partition("|")
                pid, basis = classify(r["Product"], strength.strip(), form.strip())
                found[key] = None if not pid else {
                    "product_id": pid, "iso3": iso_of.get(r["Country/Teritorry"], ""), "country": r["Country/Teritorry"],
                    "transaction": key, "match_basis": basis, "presentation": presentation(r["Description "]),
                    "pack": r["Product Pack"].strip(), "units_per_pack": r["Nb of Suom in Pack"].strip(),
                    "manufacturer": r["Manufacturer  "].strip(),
                    "supplier": r["Supplier/Agent/Manufacturer/Intermediatry  "].strip(), "grant": r["Grant Name"],
                    "purchase_order_date": iso_date(r["Purchase Order Date"]),
                    "actual_delivery_date": iso_date(r["Actual Delivery Date"]),
                    "freight": r["Freight Cost "].strip(), "invoice_currency": r["Invoice Currency Name"].strip(),
                    "status": r["Status"], "measures": {}}
            if found[key] is not None:
                # the export repeats each transaction once per measure
                found[key]["measures"][r["Measure Names"]] = r["Measure Values"]
    rows = []
    for t in found.values():
        if t is None:
            continue
        m = t.pop("measures")
        packs, pack_price, total = (number(m.get(k, "")) for k in ("Pack quantity", "Product pack (USD)", "Total Product Cost (USD)"))
        per_pack = number(t["units_per_pack"])
        usable = bool(packs and pack_price and per_pack and packs > 0 and pack_price > 0 and per_pack > 0)
        t.update(packs=m.get("Pack quantity", "").replace(",", ""), pack_price_usd=m.get("Product pack (USD)", "").replace(",", ""),
                 total_cost_usd=m.get("Total Product Cost (USD)", "").replace(",", ""),
                 unit=unit_of(t["presentation"].partition("|")[2]),
                 unit_price_usd=round(pack_price / per_pack, 5) if usable else "",
                 units=int(round(packs * per_pack)) if usable else "", flag="" if usable else "no_price")
        if usable and total and abs(packs * pack_price - total) > max(1.0, 0.02 * total):
            t["flag"] = "total_does_not_match"
        rows.append(t)
    return sorted(rows, key=lambda t: (t["product_id"], t["country"], t["actual_delivery_date"] or "9", int(t["transaction"])))


def stats(rows: list[dict]) -> dict:
    """Typical price of a group of transactions; flagged ones are counted but not used."""
    good = [t for t in rows if not t["flag"]]
    out = {"transactions": len(rows), "flagged": len(rows) - len(good), "units": sum(t["units"] for t in good) if good else "",
           "median_unit_price_usd": "", "lowest_unit_price_usd": "", "highest_unit_price_usd": "", "volume_weighted_unit_price_usd": ""}
    if good:
        prices = [t["unit_price_usd"] for t in good]
        out.update(median_unit_price_usd=round(statistics.median(prices), 5), lowest_unit_price_usd=min(prices),
                   highest_unit_price_usd=max(prices),
                   volume_weighted_unit_price_usd=round(sum(t["unit_price_usd"] * t["units"] for t in good) / out["units"], 5))
    return out


def price_line(pid: str, iso: str, mine: list[dict], ref_median: dict, per_person: dict) -> dict:
    """One row of lag_prices.csv: the prices of a product in a country at its first delivery and in its latest year.

    `mine` holds the country's deliveries without those before the first approval. The script of a new wave calls
    this too, so every country follows one rule: where several presentations arrive on the first day, the one with
    the most units is priced, weighted by volume; a flagged first price stays, with a note, so the first delivery
    keeps its date; a change needs two different years."""
    line = {"product_id": pid, "iso3": iso}
    if not mine:
        line["price_note"] = "No Global Fund delivery of this product to this country in the file, so no price."
        return line
    first_date = min(t["actual_delivery_date"] for t in mine)
    first = [t for t in mine if t["actual_delivery_date"] == first_date]
    pres = max(sorted({t["presentation"] for t in first}), key=lambda q: sum(t["units"] or 0 for t in first if t["presentation"] == q))
    first = [t for t in first if t["presentation"] == pres]
    clean = [t for t in first if not t["flag"]]
    use = clean or [t for t in first if t["unit_price_usd"] != ""]
    price = round(sum(t["unit_price_usd"] * t["units"] for t in use) / sum(t["units"] for t in use), 5) if use else ""
    if use and not clean:
        line["price_note"] = ("The first delivery's price is flagged (" + ", ".join(sorted({t["flag"] for t in first}))
                              + "); read it with care.")
    year = first_date[:4]
    world_median = ref_median.get((pid, pres, year), "")
    first_year = min((y for (q, r, y), v in ref_median.items() if q == pid and r == pres and v != ""), default="")
    first_year_median = ref_median.get((pid, pres, first_year), "")
    later = [t for t in mine if t["presentation"] == pres and not t["flag"]]
    last_year = max(t["actual_delivery_date"][:4] for t in later) if later else ""
    latest = round(statistics.median(t["unit_price_usd"] for t in later if t["actual_delivery_date"][:4] == last_year), 5) if later else ""
    line.update(
        first_global_fund_delivery=first_date, presentation=pres, unit=first[0]["unit"],
        pack="; ".join(sorted({t["pack"] for t in first})), manufacturer="; ".join(sorted({t["manufacturer"] for t in first})),
        transactions_in_first_delivery=len(first), unit_price_first_delivery_usd=price,
        worldwide_median_that_year_usd=world_median,
        ratio_to_worldwide_median=round(price / world_median, 2) if price != "" and world_median else "",
        first_year_anywhere=first_year, worldwide_median_first_year_usd=first_year_median,
        price_change_since_first_year_pct=(round(100 * (price / first_year_median - 1), 1)
                                           if first_year_median != "" and price != "" and first_year != year else ""),
        latest_year=last_year, latest_unit_price_usd=latest,
        price_change_first_to_latest_pct=round(100 * (latest / price - 1), 1) if latest != "" and price != "" and last_year != year else "")
    dose = per_person.get(pid, {})
    if dose.get("units_per_person"):
        n = float(dose["units_per_person"])
        line.update(cost_per_person_first_delivery_usd=round(price * n, 2) if price != "" else "",
                    cost_per_person_latest_usd=round(latest * n, 2) if latest != "" else "",
                    cost_per_person_basis=f"{dose['period']}: {dose['basis']}")
    return line


def join_lags(pair_rows: list[dict], ms: dict) -> None:
    """Fill the lag and first-delivery columns, and say where the first delivery is not the priced one."""
    lags = {(r["product_id"], r["iso3"], r["segment"]): r for r in read_csv(MED / "analysis" / "lags.csv")}
    for line in pair_rows:
        pid, iso = line["product_id"], line["iso3"]
        for seg in LAG_SEGMENTS:
            lag = lags.get((pid, iso, seg), {})
            name = "approval_to_first_use" if seg == "Total" else seg
            line[f"{name}_months_low"] = lag.get("lag_low_months", "")
            line[f"{name}_months_high"] = lag.get("lag_high_months", "")
            line[f"{name}_bound"] = lag.get("bound", "")
        m5 = ms.get((pid, iso, "M5"), {})
        line["first_delivery_in_dataset"] = m5.get("date", "")
        note = OTHER_DELIVERY.sub("", line.get("price_note", ""))
        if line.get("first_global_fund_delivery") and m5.get("date") and not m5["source_id"].startswith("med_gf_pqr"):
            note = (f"The dataset's first delivery ({m5['date']}) comes from another source; the price is that of the "
                    f"first Global Fund delivery. {note}")
        line["price_note"] = note.strip()


def refresh_lags() -> None:
    """Bring lag_prices.csv up to date with the current dates (run by `python3 -m atlas build`)."""
    path = MED / "analysis" / "lag_prices.csv"
    pair_rows = read_csv(path)
    ms = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in read_csv(MED / "milestones.csv")}
    join_lags(pair_rows, ms)
    write_csv(path, list(pair_rows[0]), pair_rows)


def write_summary(reference: list[dict], pair_rows: list[dict]) -> None:
    """price_summary.csv: one row per product, from the worldwide prices by year and the rows of lag_prices.csv."""
    summary = []
    for p in products():
        pid = p["product_id"]
        pairs = [r for r in pair_rows if r["product_id"] == pid and r.get("unit_price_first_delivery_usd", "") != ""]
        refs = [r for r in reference if r["product_id"] == pid and r["median_unit_price_usd"] != ""]
        line = {"product_id": pid, "pairs_with_price": len(pairs)}
        if refs:
            # the presentation most bought worldwide carries the product's price history
            main = max(sorted({r["presentation"] for r in refs}),
                       key=lambda q: sum(int(r["transactions"]) for r in refs if r["presentation"] == q))
            series = sorted((r for r in refs if r["presentation"] == main), key=lambda r: r["year"])
            before, now = float(series[0]["median_unit_price_usd"]), float(series[-1]["median_unit_price_usd"])
            line.update(main_presentation=main, unit=series[0]["unit"], first_year=series[0]["year"], first_year_median_usd=before,
                        latest_year=series[-1]["year"], latest_year_median_usd=now, change_pct=round(100 * (now / before - 1), 1))
            same = sorted((r for r in pairs if r["presentation"] == main), key=lambda r: r["first_global_fund_delivery"])
            if same:
                prices = [float(r["unit_price_first_delivery_usd"]) for r in same]
                line.update(pairs_main_presentation=len(same), first_delivery_price_median_usd=round(statistics.median(prices), 5),
                            first_delivery_price_lowest_usd=min(prices), first_delivery_price_highest_usd=max(prices),
                            earliest_country=same[0]["iso3"], earliest_country_date=same[0]["first_global_fund_delivery"],
                            earliest_country_price_usd=prices[0],
                            latest_country=same[-1]["iso3"], latest_country_date=same[-1]["first_global_fund_delivery"],
                            latest_country_price_usd=prices[-1])
        summary.append(line)
    write_csv(MED / "analysis" / "price_summary.csv",
              ["product_id", "main_presentation", "unit", "first_year", "first_year_median_usd", "latest_year", "latest_year_median_usd",
               "change_pct", "pairs_with_price", "pairs_main_presentation", "first_delivery_price_median_usd",
               "first_delivery_price_lowest_usd", "first_delivery_price_highest_usd", "earliest_country", "earliest_country_date",
               "earliest_country_price_usd", "latest_country", "latest_country_date", "latest_country_price_usd"], summary)


def refresh_summary() -> None:
    """Bring price_summary.csv up to date with every country in lag_prices.csv (run by `python3 -m atlas build`)."""
    write_summary(read_csv(PRICES / "reference_by_year.csv"), read_csv(MED / "analysis" / "lag_prices.csv"))


def main() -> int:
    snap = snapshot()
    ms = {(r["product_id"], r["iso3"], r["milestone_code"]): r for r in read_csv(MED / "milestones.csv")}
    floors = {}
    for p in products():
        dates = [ms[(p["product_id"], "", code)]["date"] for code in ("M1", "M2")
                 if (p["product_id"], "", code) in ms and ms[(p["product_id"], "", code)]["date"]]
        floors[p["product_id"]] = min(dates) if dates else ""

    rows = load(snap)
    for t in rows:
        # build_medicines.py leaves these out of M5 as entry errors; do the same here
        if t["actual_delivery_date"] and floors[t["product_id"]] and t["actual_delivery_date"] < floors[t["product_id"]] and not t["flag"]:
            t["flag"] = "before_first_approval"

    # worldwide groups: product, presentation, delivery year
    world = collections.defaultdict(list)
    for t in rows:
        if t["actual_delivery_date"]:
            world[(t["product_id"], t["presentation"], t["actual_delivery_date"][:4])].append(t)
    for group in world.values():
        usable = [t["unit_price_usd"] for t in group if not t["flag"]]
        if len(usable) < MIN_GROUP:
            continue
        middle = statistics.median(usable)
        for t in group:
            if not t["flag"] and not (middle / FAR <= t["unit_price_usd"] <= middle * FAR):
                t["flag"] = "far_from_typical"

    ours = [t for t in rows if t["iso3"]]
    fields = ["product_id", "iso3", "transaction", "presentation", "pack", "units_per_pack", "unit", "packs", "pack_price_usd",
              "unit_price_usd", "total_cost_usd", "units", "purchase_order_date", "actual_delivery_date", "manufacturer", "supplier",
              "grant", "freight", "invoice_currency", "status", "flag"]
    write_csv(PRICES / "transactions.csv", fields,
              sorted(ours, key=lambda t: (t["product_id"], t["iso3"], t["actual_delivery_date"] or "9", int(t["transaction"]))))

    reference, ref_median = [], {}
    for (pid, pres, year), group in sorted(world.items()):
        line = {"product_id": pid, "presentation": pres, "year": year, "unit": group[0]["unit"],
                "countries": len({t["country"] for t in group if not t["flag"]}), **stats(group)}
        reference.append(line)
        ref_median[(pid, pres, year)] = line["median_unit_price_usd"]
    ref_fields = ["product_id", "presentation", "year", "unit", "countries", "transactions", "flagged", "units", "median_unit_price_usd",
                  "lowest_unit_price_usd", "highest_unit_price_usd", "volume_weighted_unit_price_usd"]
    write_csv(PRICES / "reference_by_year.csv", ref_fields, reference)

    by_year, country_year = [], collections.defaultdict(list)
    for t in ours:
        if t["actual_delivery_date"]:
            country_year[(t["product_id"], t["iso3"], t["presentation"], t["actual_delivery_date"][:4])].append(t)
    for (pid, iso, pres, year), group in sorted(country_year.items()):
        line = {"product_id": pid, "iso3": iso, "presentation": pres, "year": year, "unit": group[0]["unit"], **stats(group)}
        world_median = ref_median.get((pid, pres, year), "")
        line["worldwide_median_unit_price_usd"] = world_median
        line["ratio_to_worldwide_median"] = (round(line["median_unit_price_usd"] / world_median, 2)
                                             if line["median_unit_price_usd"] != "" and world_median else "")
        by_year.append(line)
    write_csv(PRICES / "by_year.csv", ["product_id", "iso3", *ref_fields[1:4], *ref_fields[5:], "worldwide_median_unit_price_usd",
                                       "ratio_to_worldwide_median"], by_year)

    # ---- one row per product and country, beside the lags
    per_person = {r["product_id"]: r for r in read_csv(MED / "reference" / "price_units.csv")}
    pair_rows, mismatches = [], []
    for p in products():
        pid = p["product_id"]
        priced = [t for t in rows if t["product_id"] == pid and t["actual_delivery_date"] and t["flag"] != "before_first_approval"]
        for c in countries():
            iso = c["iso3"]
            m5 = ms.get((pid, iso, "M5"), {})
            line = price_line(pid, iso, [t for t in priced if t["iso3"] == iso], ref_median, per_person)
            first_date = line.get("first_global_fund_delivery", "")
            if first_date and m5.get("source_id", "").startswith("med_gf_pqr") and m5.get("date") != first_date:
                mismatches.append(f"{pid} {iso}: M5 {m5.get('date')} but first priced delivery {first_date}")
            pair_rows.append(line)
    if mismatches:
        raise SystemExit("first deliveries disagree with milestones.csv (rerun build_medicines.py first?):\n  " + "\n  ".join(mismatches))
    join_lags(pair_rows, ms)
    pair_fields = ["product_id", "iso3"]
    for seg in ("approval_to_registration", "approval_to_delivery", "registration_to_delivery", "approval_to_first_use"):
        pair_fields += [f"{seg}_months_low", f"{seg}_months_high", f"{seg}_bound"]
    pair_fields += ["first_delivery_in_dataset", "first_global_fund_delivery", "presentation", "unit", "pack", "manufacturer",
                    "transactions_in_first_delivery", "unit_price_first_delivery_usd", "worldwide_median_that_year_usd",
                    "ratio_to_worldwide_median", "first_year_anywhere", "worldwide_median_first_year_usd",
                    "price_change_since_first_year_pct", "latest_year", "latest_unit_price_usd", "price_change_first_to_latest_pct",
                    "cost_per_person_first_delivery_usd", "cost_per_person_latest_usd", "cost_per_person_basis", "price_note"]
    write_csv(MED / "analysis" / "lag_prices.csv", pair_fields, pair_rows)

    # ---- one row per product
    write_summary(reference, pair_rows)

    flags = collections.Counter(t["flag"] or "used" for t in rows)
    print(f"  Global Fund file: {snap.name}; {len(rows)} transactions of the slice's products worldwide, {len(ours)} in its countries")
    print("  " + ", ".join(f"{k} {v}" for k, v in sorted(flags.items())))
    print(f"  {sum(1 for r in pair_rows if r.get('unit_price_first_delivery_usd', '') != '')} of {len(pair_rows)} pairs have a price at first delivery")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
