"""Read the public registers of Kenya, Ethiopia and Senegal saved by fetch_registers.py.

What each register can and cannot date, as found on 2026-12-19:

  KEN  Pharmacy and Poisons Board, "Public View of Registered Products". Lists
       only products whose registration is in force (five years; no date before
       2022 in the snapshot). The registration number starts with the year it
       was issued (H2019/CTD7411/14564) and gains /R1, /R2 at each renewal.
       Without a renewal suffix the "Date of Registration" is the first
       registration, to the day: its year is the number's year or the year
       after for 1,137 of 1,142 such entries. With a suffix the date shown is
       the renewal, and only the year in the number is used. The list cuts
       long names; the page's own search still reads the full text, so each
       entry also carries the ingredient names whose search found it.
  ETH  Ethiopian Food and Drug Authority, eRIS public list of registered
       products (medicines, which include vaccines). Also in-force licences
       only (five years; nothing before 2021). The number says what the entry
       is: NMR a new registration, REN a renewal, VAR a variation. For NMR the
       "Approval Date" is the first approval of that version, to the day. For
       REN it is the renewal. For VAR it is the day the variation was approved,
       and the expiry date still belongs to the licence being varied; NMR and
       REN licences run exactly five years (3,439 of 3,446), so expiry minus
       five years is the day that licence began.
  SEN  Agence senegalaise de Reglementation pharmaceutique, list of medicines
       holding a marketing authorisation. Gives the authorisation number and,
       for some entries, the date of the last renewal. No first-authorisation
       date, so it is evidence that a product is authorised, never a date.

Standard library only.
"""
from __future__ import annotations

import datetime as dt
import gzip
import html
import json
import pathlib
import re

# Words searched on Kenya's page, one search each: the active ingredients the product rule
# tells apart (scripts/med_products.py), and "vaccin" for the vaccine check.
KEN_SEARCH_TERMS = [
    "dolutegravir", "lamivudine", "tenofovir", "alafenamide", "abacavir", "emtricitabine", "rilpivirine",
    "bictegravir", "cabotegravir", "lenacapavir", "bedaquiline", "pretomanid", "delamanid", "artesunate",
    "pyronaridine", "amodiaquine", "mefloquine", "sulfadoxine", "sulphadoxine", "pyrimethamine", "lumefantrine",
    "artemether", "piperaquine", "linezolid", "moxifloxacin", "vaccin",
]
# Words searched on Senegal's page. Its search is accent-sensitive, so both spellings are asked.
SEN_SEARCH_TERMS = [
    "dolutegravir", "dolutégravir", "cabotegravir", "cabotégravir", "lenacapavir", "lénacapavir",
    "bedaquiline", "bédaquiline", "delamanid", "délamanid", "pretomanid", "prétomanid",
    "artesunate", "artésunate", "pyronaridine",
]
MONTHS = {m: i for i, m in enumerate(("january february march april may june july august september october "
                                      "november december").split(), 1)}
MOIS = {m: i for i, m in enumerate(("janvier février mars avril mai juin juillet août septembre octobre "
                                    "novembre décembre").split(), 1)}
ETH_LICENCE_YEARS = 5


def _cells(row: str) -> list[str]:
    return [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
            for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)]


# ---------------------------------------------------------------- Kenya

def ken_page_rows(page: str) -> list[list[str]]:
    """The table rows of one saved page of Kenya's list (11 cells each)."""
    rows = [_cells(r) for r in re.findall(r'<tr class="xcrud-row[^"]*"[^>]*>(.*?)</tr>', page, re.S)]
    return [r for r in rows if len(r) == 11]


def _ken_date(text: str) -> str:
    m = re.match(r"(\d{4}) ([A-Za-z]+) (\d{1,2})$", text.strip())
    return f"{m.group(1)}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(3)):02d}" if m and m.group(2).lower() in MONTHS else ""


def load_ken(snap: pathlib.Path) -> list[dict]:
    """One row per register entry. date / date_precision / date_kind say what can be used:
    first_registration (day, or the year in the number) or current_licence."""
    found_by: dict[str, set[str]] = {}
    for path in sorted(snap.glob("search_*_start*.html")):
        term = re.match(r"search_(.+)_start\d+\.html$", path.name).group(1)
        for r in ken_page_rows(path.read_text(encoding="utf-8", errors="replace")):
            found_by.setdefault(re.sub(r"\s+", "", r[1]), set()).add(term)
    out, seen = [], set()
    for path in sorted(snap.glob("registered_products_start*.html")):
        for r in ken_page_rows(path.read_text(encoding="utf-8", errors="replace")):
            number = re.sub(r"\s+", "", r[1])
            if number in seen:
                continue
            seen.add(number)
            shown, expiry = _ken_date(r[9]), _ken_date(r[10])
            year = re.match(r"H(\d{4})/", number)
            renewed = re.search(r"/R\d+$", number)
            if year and not renewed and shown and 0 <= int(shown[:4]) - int(year.group(1)) <= 2:
                date, precision, kind = shown, "day", "first_registration"
                note = f"Date of Registration {shown}; number issued {year.group(1)}, no renewal suffix"
            elif year:
                date, precision, kind = year.group(1), "year", "first_registration"
                note = (f"year in the registration number; Date of Registration {shown} is "
                        f"{'the renewal' if renewed else 'years later than the number'}")
            elif shown and not renewed:
                date, precision, kind = shown, "day", "first_registration"
                note = f"Date of Registration {shown}; the number carries no year and no renewal suffix"
            else:
                date, precision, kind = shown, "day" if shown else "", "current_licence" if shown else "none"
                note = f"Date of Registration {shown}; renewed, and the number carries no year"
            out.append({"registration_no": number, "trade_name": r[2], "inn": r[3], "form": r[4], "origin": r[5],
                        "holder": r[7], "local_representative": r[8], "date_shown": shown, "expiry": expiry,
                        "found_by_search": " ".join(sorted(found_by.get(number, ()))),
                        "date": date, "date_precision": precision, "date_kind": kind, "date_note": note})
    return out


def ken_first_date_shown(rows: list[dict]) -> str:
    return min((r["date_shown"] for r in rows if r["date_shown"]), default="")


# ---------------------------------------------------------------- Ethiopia

def load_eth(snap: pathlib.Path) -> list[dict]:
    """One row per licence (the export repeats a licence once per pack or manufacturer)."""
    out, seen = [], set()
    for path in sorted(snap.glob("registered_medicines_start*.json")):
        for r in json.loads(path.read_text(encoding="utf-8"))["data"]:
            number = re.sub(r"\s+", "", r.get("ma_number") or "")
            if (number, r.get("product_id")) in seen:
                continue
            seen.add((number, r.get("product_id")))
            approved, expiry = (r.get("registration_date") or "")[:10], (r.get("expiry_date") or "")[:10]
            code = re.search(r"/([A-Z]+)/(\d{4})$", number)
            kind = {"NMR": "new_registration", "REN": "renewal", "VAR": "variation"}.get(code.group(1) if code else "", "none")
            began = ""
            if kind == "variation" and expiry:
                e = dt.date.fromisoformat(expiry)
                try:
                    began = e.replace(year=e.year - ETH_LICENCE_YEARS).isoformat()
                except ValueError:  # 29 February
                    began = e.replace(year=e.year - ETH_LICENCE_YEARS, day=28).isoformat()
            name = re.sub(r"\s+", " ", r.get("full_item_name") or "").strip()
            out.append({"registration_no": number, "product_id": r.get("product_id"), "name": name,
                        "brand": re.sub(r"\s+", " ", r.get("brand_name") or "").strip(),
                        "form": name.rsplit(" - ", 1)[-1] if " - " in name else "",
                        "holder": re.sub(r"\s+", " ", r.get("supplier_name") or "").strip(),
                        "manufacturer": re.sub(r"\s+", " ", r.get("manufacturer_name") or "").strip(),
                        "approval_date": approved, "expiry": expiry, "date_kind": kind if approved else "none",
                        "licence_began": began})
    return out


def eth_first_date_shown(rows: list[dict]) -> str:
    return min((r["approval_date"] for r in rows if r["approval_date"]), default="")


# ---------------------------------------------------------------- Senegal

def sen_page_rows(page: str) -> list[list[str]]:
    """Rows of one saved page of Senegal's list: name, DCI, laboratory, AMM number, last renewal, details."""
    rows = [_cells(r) for r in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S)]
    out = []
    for i, r in enumerate(rows):
        if len(r) == 5 and r[0] != "Nom commercial":
            details = rows[i + 1][0] if i + 1 < len(rows) and len(rows[i + 1]) == 1 else ""
            out.append(r + [details])
    return out


def sen_last_page(page: str) -> int:
    return max([int(n) for n in re.findall(r"[?&;]page=(\d+)", page)] or [1])


def _sen_date(text: str) -> str:
    m = re.match(r"(\d{1,2})(?:er)? (\S+) (\d{4})$", text.strip())
    return f"{m.group(3)}-{MOIS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}" if m and m.group(2).lower() in MOIS else ""


def load_sen(snap: pathlib.Path) -> list[dict]:
    """Entries found by the saved searches and the vaccine filter, one row per authorisation number and name."""
    out, seen = [], set()
    for path in sorted(snap.glob("amm_*_page*.html.gz")):
        query = re.match(r"amm_(.+)_page\d+\.html\.gz$", path.name).group(1)
        for name, dci, lab, number, renewed, details in sen_page_rows(gzip.decompress(path.read_bytes()).decode("utf-8")):
            name = name.replace("Détails ▾", "").strip()
            if (number, name) in seen:
                continue
            seen.add((number, name))

            def field(label: str, following: str) -> str:
                m = re.search(re.escape(label) + r"\s+(.*?)\s+(?:" + following + r")", details)
                return m.group(1).strip() if m else ""
            out.append({"amm_number": number, "name": name, "dci": dci, "laboratory": lab,
                        "strength": field("Dosage", "Date de dernier renouvellement"),
                        "form": field("Forme galénique", "Présentation|Voie d'administration|Prix public|Classe"),
                        "route": field("Voie d'administration", "Prix public|Classe thérapeutique|RCP|$"),
                        "last_renewal": _sen_date(renewed), "last_renewal_as_written": renewed, "found_by": query})
    return out
