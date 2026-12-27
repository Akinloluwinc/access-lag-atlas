"""Checks of the Kenya, Ethiopia and Senegal register readers on the saved snapshots,
and of the product rule on entries copied from those registers.

Usage: python3 scripts/test_registers_ken_eth_sen.py
"""
from med_products import REGISTERS, classify, latest_snapshot
from registers_ken_eth_sen import _ken_date, _sen_date, load_eth, load_ken, load_sen

failed = 0


def check(label, got, want):
    global failed
    if got != want:
        failed += 1
        print(f"FAIL {label}: got {got!r}, expected {want!r}")


check("Kenya date", _ken_date("2026 September 29"), "2026-09-29")
check("Senegal date", _sen_date("7 avril 2026"), "2026-04-07")
check("Senegal date, first of month", _sen_date("1er août 2022"), "2022-08-01")
check("Senegal no date", _sen_date("Non renseignée"), "")

ken = {r["registration_no"]: r for r in load_ken(latest_snapshot(REGISTERS / "KEN"))}
r = ken["H2019/CTD7411/14564/R1"]  # renewed: only the year in the number is used
check("Kenya renewed entry", (r["date"], r["date_precision"], r["date_kind"]), ("2019", "year", "first_registration"))
check("Kenya renewed entry, search words", {"dolutegravir", "lamivudine", "tenofovir"} <= set(r["found_by_search"].split()), True)
check("Kenya renewed entry, product", classify(f"{r['inn']} {r['trade_name']} {r['found_by_search']}", "", r["form"])[0], "tld")
r = ken["H2026/CTD13162/28496"]  # not renewed: the day shown is the first registration
check("Kenya new entry", (r["date"], r["date_precision"], r["date_kind"]), ("2026-01-19", "day", "first_registration"))
check("Kenya new entry, product", classify(f"{r['inn']} {r['trade_name']} {r['found_by_search']}", "", r["form"])[0], "len_inj")
check("Kenya numbers are unique", len(ken), len(load_ken(latest_snapshot(REGISTERS / "KEN"))))

eth = {r["registration_no"]: r for r in load_eth(latest_snapshot(REGISTERS / "ETH"))}
r = eth["14942/NMR/2026"]
check("Ethiopia new registration", (r["date_kind"], r["approval_date"]), ("new_registration", "2026-10-09"))
check("Ethiopia new registration, product", classify(r["name"], "", r["form"])[0], "len_inj")
check("Ethiopia lenacapavir tablets are not the injection", classify(eth["14943/NMR/2026"]["name"], "", eth["14943/NMR/2026"]["form"])[0], None)
r = eth["10814/VAR/2026"]  # a variation: the licence began five years before its expiry
check("Ethiopia variation", (r["date_kind"], r["expiry"], r["licence_began"]), ("variation", "2029-04-07", "2024-04-07"))
check("Ethiopia renewal", eth["09697/REN/2025"]["date_kind"], "renewal")
check("Ethiopia Tivicay 10 mg film-coated", classify(eth["10581/NMR/2023"]["name"], "", eth["10581/NMR/2023"]["form"])[0], None)
check("Ethiopia children's dolutegravir", classify(eth["08472/NMR/2020"]["name"], "", eth["08472/NMR/2020"]["form"])[0], "dtg_ped")

sen = load_sen(latest_snapshot(REGISTERS / "SEN"))
tivicay = [r for r in sen if r["amm_number"] == "7826"][0]
check("Senegal entry", (tivicay["strength"], tivicay["form"], tivicay["last_renewal"]), ("50 mg", "Comprimé pelliculé", ""))
check("Senegal entry, product", classify(f"{tivicay['dci']} {tivicay['name']}", tivicay["strength"], tivicay["form"])[0], "dtg50")
rotarix = [r for r in sen if r["amm_number"] == "11258"][0]
check("Senegal renewal date", rotarix["last_renewal"], "2025-05-21")

print("all checks passed" if not failed else f"{failed} check(s) failed")
raise SystemExit(1 if failed else 0)
