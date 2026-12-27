"""What the registers of Kenya, Ethiopia and Senegal show for the vaccines of the pilot.

The three countries left the vaccine pilot on 2026-12-10 because no dated public
register was found. Their regulators' lists can now be read by script
(fetch_registers.py KEN ETH SEN), so this check records what those lists hold
for the pilot vaccines. It changes nothing in the pilot's files.

  KEN  none of the pilot's vaccines is on the register of registrations in force.
  ETH  most entries are renewals or variations of licences in force. A new
       registration shows its approval day, which is a latest-possible date
       because the list drops lapsed licences (an earlier presentation may have
       been registered before), unless the vaccine was first approved anywhere
       after the list's earliest date. A renewal shows
       only that the vaccine was registered at least one licence period ago. A
       variation shows the day the licence being varied began (expiry minus five
       years); where the vaccine was first licensed anywhere less than five years
       before that day, the licence cannot be a renewal, so that day is the first
       registration (R21, listed as CYVAC).
  SEN  the list gives an authorisation number and sometimes the last renewal.

Writes data/checks/vaccine_registers_ken_eth_sen.csv.

Usage: python3 scripts/check_vaccine_registers_ken_eth_sen.py
"""
from __future__ import annotations

import csv
import datetime as dt
import re

from check_registers import BRANDS
from med_products import REGISTERS, REPO, latest_snapshot, read_csv, write_csv
from registers_ken_eth_sen import ETH_LICENCE_YEARS, eth_first_date_shown, load_eth, load_ken, load_sen

# Spellings these three registers use that the pilot's brand patterns do not cover.
ALSO = {"menafrivac": r"men\s*afri\s*vac|meningococ+al a conj"}
# Gardasil 9 is another product; Senegal's entry gives the valency only in its ingredient text.
NINE_VALENT = re.compile(r"9 types|9-?valent|nonavalent", re.I)

FIELDS = ["product_id", "iso3", "snapshot", "registration_no", "name", "holder", "entry_kind", "date_shown", "expiry",
          "licence_began", "first_registration", "latest_possible_registration", "reading"]


def main() -> int:
    first_approval = {r["product_id"]: r["date"] for r in read_csv(REPO / "data" / "milestones.csv")
                      if r["milestone_code"] == "M1" and r["status"] == "found"}
    out = []
    snaps = {iso: latest_snapshot(REGISTERS / iso) for iso in ("KEN", "ETH", "SEN")}
    ken, eth, sen = load_ken(snaps["KEN"]), load_eth(snaps["ETH"]), load_sen(snaps["SEN"])
    eth_start = eth_first_date_shown(eth)
    for pid, pattern in BRANDS.items():
        brand = re.compile(pattern + ("|" + ALSO[pid] if pid in ALSO else ""), re.I)

        hits = [r for r in ken if brand.search(f"{r['trade_name']} {r['inn']}")]
        for r in hits:
            out.append({"product_id": pid, "iso3": "KEN", "snapshot": snaps["KEN"].name, "registration_no": r["registration_no"],
                        "name": r["trade_name"], "holder": r["holder"], "entry_kind": r["date_kind"], "date_shown": r["date_shown"],
                        "expiry": r["expiry"], "first_registration": r["date"] if r["date_kind"] == "first_registration" else "",
                        "reading": r["date_note"]})
        if not hits:
            out.append({"product_id": pid, "iso3": "KEN", "snapshot": snaps["KEN"].name, "entry_kind": "not_listed",
                        "reading": "Not on Kenya's register of registrations in force (the page's search for 'vaccin' finds "
                                   "three vaccines, none of them in the pilot)."})

        hits = [r for r in eth if brand.search(r["name"])]
        for r in hits:
            first, latest, reading = "", "", ""
            m1 = first_approval.get(pid, "")
            if r["date_kind"] == "new_registration" and m1 and m1 >= eth_start:
                first, reading = r["approval_date"], ("Approval of a new registration. The vaccine was first approved anywhere "
                                                      "after the list's earliest date, so no earlier licence can have lapsed.")
            elif r["date_kind"] == "new_registration":
                latest = r["approval_date"]
                reading = (f"Approval of a new registration of this presentation. A latest-possible date: the list shows only licences "
                           f"in force (earliest date {eth_start}), so an earlier registration that lapsed, or of another presentation, "
                           "cannot be seen.")
            elif r["date_kind"] == "renewal":
                reading = (f"Renewal approved {r['approval_date']}: the vaccine was registered at least one licence period "
                           "earlier; the first registration is not shown.")
            elif r["date_kind"] == "variation":
                began = dt.date.fromisoformat(r["licence_began"])
                if m1 and (began - dt.date.fromisoformat(m1[:10] if len(m1) >= 10 else m1[:4] + "-01-01")).days < ETH_LICENCE_YEARS * 365:
                    first = r["licence_began"]
                    reading = (f"Variation approved {r['approval_date']}. The licence being varied expires {r['expiry']}, so it began "
                               f"{r['licence_began']} (licences run five years). The vaccine's first approval anywhere on file is {m1}, "
                               "less than five years before, so that licence is the first registration. A derived date.")
                else:
                    reading = (f"Variation approved {r['approval_date']}. The licence being varied began {r['licence_began']}; "
                               "whether that was the first licence or a renewal is not shown.")
            out.append({"product_id": pid, "iso3": "ETH", "snapshot": snaps["ETH"].name, "registration_no": r["registration_no"],
                        "name": r["name"], "holder": r["holder"], "entry_kind": r["date_kind"], "date_shown": r["approval_date"],
                        "expiry": r["expiry"], "licence_began": r["licence_began"], "first_registration": first,
                        "latest_possible_registration": latest, "reading": reading})
        if not hits:
            out.append({"product_id": pid, "iso3": "ETH", "snapshot": snaps["ETH"].name, "entry_kind": "not_listed",
                        "reading": "Not on Ethiopia's list of licences in force."})

        hits = [r for r in sen if brand.search(f"{r['name']} {r['dci']}")
                and not (pid == "gardasil4" and NINE_VALENT.search(r["dci"]))]
        for r in hits:
            out.append({"product_id": pid, "iso3": "SEN", "snapshot": snaps["SEN"].name, "registration_no": r["amm_number"],
                        "name": f"{r['name']} ({r['dci']})", "holder": r["laboratory"], "entry_kind": "authorised",
                        "date_shown": r["last_renewal"],
                        "reading": ("Authorised; last renewal " + r["last_renewal"] if r["last_renewal"] else
                                    "Authorised; no renewal date given") + ". The list gives no first-authorisation date."})
        if not hits:
            out.append({"product_id": pid, "iso3": "SEN", "snapshot": snaps["SEN"].name, "entry_kind": "not_listed",
                        "reading": "Not among the vaccines on Senegal's list of authorised medicines."})
    write_csv(REPO / "data" / "checks" / "vaccine_registers_ken_eth_sen.csv", FIELDS, out)
    for iso in ("KEN", "ETH", "SEN"):
        listed = {r["product_id"] for r in out if r["iso3"] == iso and r["entry_kind"] != "not_listed"}
        dated = {r["product_id"] for r in out if r["iso3"] == iso and r.get("first_registration")}
        latest = {r["product_id"] for r in out if r["iso3"] == iso and r.get("latest_possible_registration")}
        print(f"{iso}: {len(listed)} of {len(BRANDS)} pilot vaccines listed, {len(dated)} with a first-registration date, "
              f"{len(latest - dated)} with a latest-possible date only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
