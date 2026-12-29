"""Wave 3B national regulatory register loader & forensic checks (THA, LKA).

THA (Thai FDA Open Data CKAN — vaccine_spc-name_0.xlsx):
  - 98 currently active human vaccine SPC entries.
  - Registration number format: `<class> <serial>/<YY> [(flags)]`, where `<YY>` is the
    two-digit Buddhist Era (BE) year of original registration (`CE = 2500 + YY - 543 = 1957 + YY`).
  - Renewals retain the original `/YY` year suffix, but because `vaccine_spc-name` lists only
    currently active vaccines (`lapsed_dropped=true`), every M3 derived from it carries an
    `upper_bound` caveat (consistent with DEC-2026-12-28-07).
  - General drug search (`pertento.fda.moph.go.th/fda_search_drug/`) returned HTTP 403 Forbidden
    on 2026-12-29 (never bypassed).

LKA (NMRA — MEDICINE VALID REGISTRATIONS 16.12.2026.xls):
  - 6,653 currently valid 5-year registrations (`REG.DATE` 2021-12-16 to 2026-12-04).
  - Even `NP`-prefixed dossier numbers begin 2021-12-16 (e.g., GARDASIL NP4221M VAC dated
    2022-03-26 despite 2017 Gavi delivery), proving `REG.DATE` reflects the current 5-year
    licence cycle rather than guaranteed first registration. Evidence-only; never written as M3.
"""
from __future__ import annotations

import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parent.parent
REGISTERS = REPO / "sources" / "registers"
THA_VAX_XLSX = "vaccine_spc-name_0.xlsx"
LKA_MED_XLS = "nmra_valid_registrations_16_12_2026.xls"


def be_year_to_ce(reg_no: str) -> str:
    """Convert Thai FDA registration number '/YY' Buddhist Era suffix to 4-digit CE year."""
    cleaned = re.sub(r"[\u200b-\u200f\ufeff\xa0]", " ", str(reg_no or "")).strip()
    m = re.search(r"/(\d{2})(?:\s|$|\()", cleaned)
    if not m:
        return ""
    yy = int(m.group(1))
    ce = 1957 + yy  # (2500 + yy) - 543
    if 1960 <= ce <= 2026:
        return str(ce)
    return ""


def _clean(val: object) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\u200b-\u200f\ufeff\xa0]", " ", str(val or ""))).strip()


def load_tha_vaccines(snapshot_dir: pathlib.Path | None = None) -> list[dict[str, str]]:
    """Return normalized vaccine entries from Thai FDA vaccine_spc-name_0.xlsx."""
    import openpyxl

    if snapshot_dir is None:
        snaps = sorted(p for p in (REGISTERS / "THA").iterdir() if p.is_dir())
        snapshot_dir = snaps[-1]
    path = snapshot_dir / THA_VAX_XLSX
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb["DATA"]
    rows_iter = ws.iter_rows(values_only=True)
    next(rows_iter, None)  # skip header row
    out: list[dict[str, str]] = []
    for raw in rows_iter:
        if not raw or not any(raw):
            continue
        atc_code, atc_name, trade_name, reg_no, importer = [_clean(x) for x in raw[:5]]
        yr = be_year_to_ce(reg_no)
        out.append({
            "brand": trade_name,
            "ingredients": f"{atc_code} {atc_name}".strip(),
            "strength": "",
            "form": "vaccine",
            "registration_no": reg_no,
            "holder": importer,
            "date": yr,
            "date_precision": "year" if yr else "",
            "date_kind": "first_registration_year_in_number" if yr else "none",
            "date_shown": f"Thai FDA reg no {reg_no} -> BE 25{int(yr) - 1957:02d} ({yr})" if yr else f"reg no {reg_no}",
        })
    wb.close()
    return out


if __name__ == "__main__":
    rows = load_tha_vaccines()
    print(f"Loaded {len(rows)} Thai FDA vaccine SPC entries ({sum(1 for r in rows if r['date'])} with BE year).")
    for r in rows:
        if any(k in r["brand"].lower() for k in ("rotarix", "rotateq", "gardasil", "prevn", "preven", "synfl", "pneumosil", "rotavac", "typbar")):
            print(" ", r["brand"], "|", r["registration_no"], "|", r["date"], "|", r["holder"])
