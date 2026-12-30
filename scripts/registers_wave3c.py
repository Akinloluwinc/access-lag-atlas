"""Wave 3C national regulatory register loaders & forensic helpers (BEN, MLI, SLE).

BEN (ABMed — https://abmed.bj/homologation-produit/repertoire-actualise-des-produits-homologue):
  - Public paginated HTML register (530 pages, 8 rows/page) plus separate withdrawn/suspended
    list (18 pages, 174 rows; 0 tracked products hit on 2026-12-30).
  - Forensics across 14 spread-out pages (2026-12-30):
      * Modern `AMM_<YYYY>_<serial>` / `AC_<YYYY>_<serial>` (2016-2025, n=82):
        Spearman rho(serial, year) = 0.9908; `exp - year` in {2,5,6,7,8,9,10,11,12};
        34/82 expired (<2026) still listed.
      * Legacy `<serial>/<YY>` (1999-2015, n=47):
        Spearman rho(serial, year) = 0.9189; 26/47 expired (<2026) still listed.
  - Because expired entries remain listed and withdrawn entries are published separately,
    `lapsed_dropped=false` and year prefixes give the original registration year (precision=year).

MLI (DPM — https://www.dirpharma.ml/images/2026/11/Nomenclature_2024.csv):
  - Official semicolon-delimited CSV (2,758 product rows + header, Edition Fevrier 2025).
  - Forensics: `N° VISA` (`<YYYY>-<serial>`) preserves original issue year across renewals:
    `validity_year - visa_year` is 5y (1,288 rows), 10y (744 rows), or 15y (307 rows) = 99.2%
    exact multiples of 5 (e.g., NO-SPA `626/11-1994` valid `08/11/2025`).
  - Sparse counts in 2019 (32), 2022 (15), 2023 (17) and heavy weighting toward 2011-2024
    mean earlier lapsed registrations could be absent -> `lapsed_dropped=true`, so every M3 row
    carries an `upper_bound` caveat (consistent with DEC-2026-12-28-07).

SLE (PBSL — https://www.pharmacyboard.gov.sl/RegisteredProducts.html):
  - Official PDFs: `pb-regprods-biologicals.pdf` (4 pp, 17 PBSL numbers, all 2021-11-18),
    `pb-regprods-alleopathics.pdf` (47 pp, 223 PBSL numbers, 2021-2022 only: 99 in 2021, 124 in 2022),
    `pb-regprods-devices.pdf` (5 pp, 0 Xpert/OraQuick hits).
  - Truncated floor_year=2021 -> every M3 row carries `upper_bound`.
  - Excludes `Herceptin Trastuzumab - 600mg/5ml` SC (consistent with DEC-2026-12-28-01) and
    `TYPHIBEV` (Biological E Vi-CRM197, not Bharat Biotech `typbar_tcv`).

NER (ANRP — https://anrp.ne/nomenclature_des_medicaments):
  - `Nomenclature-2024.pdf` (74.2 MB, 86 pp) is scanned image-only (0 text chars via pypdf) and
    the wpDataTables web view exposes no downloadable CSV/JSON export. Unavailable without OCR.

AGO (ARMED — https://www.armed.gov.ao/):
  - React SPA backed by `https://armed-production-server.up.railway.app/`, where medicine
    endpoints return HTTP 401 Unauthorized without a bearer token (never bypassed).
"""
from __future__ import annotations

import csv
import html as hmod
import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parent.parent
REGISTERS = REPO / "sources" / "registers"

BEN_SNAPSHOT_FILES = (
    "abmed_search_rotarix.html",
    "abmed_search_synflorix.html",
    "abmed_search_menafri.html",
    "abmed_search_pneumosil.html",
    "abmed_search_mosquirix.html",
    "abmed_search_cervarix.html",
    "abmed_search_pyramax.html",
    "abmed_search_acriptega.html",
    "abmed_search_dolutegravir.html",
    "abmed_kw_dolutegravir_p2.html",
    "abmed_search_glargine.html",
    "abmed_kw_artesunate_p1.html",
    "abmed_kw_artesunate_p2.html",
    "abmed_kw_artesunate_p3.html",
    "abmed_kw_artesunate_p4.html",
    "abmed_kw_artesunate_p5.html",
    "abmed_kw_artesunate_p6.html",
    "abmed_kw_artesunate_p7.html",
    "abmed_kw_artesunate_p8.html",
    "abmed_kw_artesunate_p9.html",
    "abmed_kw_artesunate_p10.html",
)


def amm_year_ben(amm: str) -> str:
    """Extract 4-digit original registration year from Benin ABMed N°AMM."""
    s = (amm or "").strip()
    m1 = re.match(r"^(?:AMM|AC)_(\d{4})_\d+$", s)
    if m1:
        yr = int(m1.group(1))
        if 1990 <= yr <= 2026:
            return str(yr)
    m2 = re.match(r"^[A-Z]?\d+[./](\d{2})$", s)
    if m2:
        yy = int(m2.group(1))
        yr = 2000 + yy if yy <= 26 else 1900 + yy
        return str(yr)
    return ""


def visa_year_mli(visa: str) -> str:
    """Extract 4-digit original registration year from Mali DPM N° VISA."""
    s = (visa or "").strip()
    m1 = re.match(r"^((?:19|20)\d{2})-+\s*\d+", s)
    if m1:
        return m1.group(1)
    m2 = re.match(r"^\d+/\d{2}-((?:19|20)\d{2})$", s)
    if m2:
        return m2.group(1)
    m3 = re.match(r"^(\d{2})[-/]\d+$", s)
    if m3:
        yy = int(m3.group(1))
        yr = 2000 + yy if yy <= 26 else 1900 + yy
        return str(yr)
    return ""


def _parse_abmed_html(path: pathlib.Path) -> list[dict[str, str]]:
    txt = path.read_text(encoding="utf-8", errors="replace")
    out: list[dict[str, str]] = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", txt, re.I | re.S):
        cells = [
            re.sub(r"\s+", " ", hmod.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
            for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.I | re.S)
        ]
        if len(cells) < 7:
            continue
        brand, dci, holder, _country, _price, amm, exp = cells[:7]
        yr = amm_year_ben(amm)
        out.append({
            "brand": brand,
            "ingredients": dci,
            "strength": "",
            "form": "",
            "registration_no": amm,
            "holder": holder,
            "date": yr,
            "date_precision": "year" if yr else "",
            "date_kind": "first_registration_year_in_number" if yr else "none",
            "date_shown": f"{amm} (exp {exp})",
            "expiry": exp,
            "source_file": path.name,
        })
    return out


def load_ben(snapshot_dir: pathlib.Path | None = None) -> list[dict[str, str]]:
    """Load deduplicated Benin ABMed entries from archived keyword-search HTML snapshots."""
    if snapshot_dir is None:
        snaps = sorted(p for p in (REGISTERS / "BEN").iterdir() if p.is_dir())
        snapshot_dir = snaps[-1]
    seen: set[tuple[str, str]] = set()
    rows: list[dict[str, str]] = []
    for fn in BEN_SNAPSHOT_FILES:
        p = snapshot_dir / fn
        if not p.exists():
            continue
        for r in _parse_abmed_html(p):
            key = (r["registration_no"], r["brand"])
            if key in seen:
                continue
            seen.add(key)
            rows.append(r)
    return rows


def load_mli(snapshot_dir: pathlib.Path | None = None) -> list[dict[str, str]]:
    """Load normalized Mali DPM entries from Nomenclature_2024.csv."""
    if snapshot_dir is None:
        snaps = sorted(p for p in (REGISTERS / "MLI").iterdir() if p.is_dir())
        snapshot_dir = snaps[-1]
    p = snapshot_dir / "Nomenclature_2024.csv"
    raw = p.read_text(encoding="utf-8-sig", errors="replace")
    reader = csv.reader(raw.splitlines(), delimiter=";")
    next(reader, None)  # header
    rows: list[dict[str, str]] = []
    for r in reader:
        if len(r) < 7:
            continue
        _partie, designation, composition, titulaire, _fab, visa, validite = [c.strip() for c in r[:7]]
        yr = visa_year_mli(visa)
        rows.append({
            "brand": designation,
            "ingredients": composition,
            "strength": "",
            "form": "",
            "registration_no": visa,
            "holder": titulaire,
            "date": yr,
            "date_precision": "year" if yr else "",
            "date_kind": "first_registration_year_in_number" if yr else "none",
            "date_shown": f"visa {visa} (valid {validite})",
            "expiry": validite,
        })
    return rows


def load_sle(snapshot_dir: pathlib.Path | None = None) -> list[dict[str, str]]:
    """Return verified curated entries parsed from PBSL 2021-2022 PDFs (for build_m3.py compatibility).

    The raw PDFs live under sources/registers/SLE/<date>/ and are checked directly in tests and
    extract_wave3c.py (quoting exact PDF text).
    """
    if snapshot_dir is None:
        snaps = sorted(p for p in (REGISTERS / "SLE").iterdir() if p.is_dir())
        snapshot_dir = snaps[-1]
    from pypdf import PdfReader

    allopath = snapshot_dir / "pb-regprods-alleopathics.pdf"
    if not allopath.exists():
        return []
    full = "\n".join((pg.extract_text() or "") for pg in PdfReader(str(allopath)).pages)
    norm = re.sub(r"\s+", " ", full)
    entries: list[dict[str, str]] = []
    if "PBSL-04- 22/VAC/0001/GSK" in norm or "PBSL-04-22/VAC/0001/GSK" in norm:
        entries.append({
            "brand": "Rotarix Vaccine",
            "ingredients": "Rotarix R1X4414 Strain (Live Human Attenuated)",
            "strength": "1 dose",
            "form": "vaccine",
            "registration_no": "PBSL-04-22/VAC/0001/GSK",
            "holder": "Glaxo Smith Kline Biologicals Rixensart, Belgium",
            "date": "2022-04-08",
            "date_precision": "day",
            "date_kind": "first_registration_day",
            "date_shown": "8th April, 2022",
        })
    return entries


if __name__ == "__main__":
    print("BEN entries:", len(load_ben()))
    print("MLI entries:", len(load_mli()))
    print("SLE vaccine entries:", len(load_sle()))
