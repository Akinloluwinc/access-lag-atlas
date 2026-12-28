"""Read and normalize archived Wave 3A national regulatory register: Mexico COFEPRIS.

Forensic date semantics (verified 2026-12-28 against archived raw PDFs under
`sources/registers/MEX/2026-12-28/`):

  MEX  COFEPRIS — Registros Sanitarios de Medicamentos Alopáticos Expedidos (2001-2026)
       plus `Vacunas.pdf` and COFEPRIS index listing for `087M2009` (Synflorix).
       Each annual `Alop_ticos` PDF lists NEW sanitary registrations ISSUED (`EXPEDIDOS`)
       in that year (renewals/prórrogas are published separately on gob.mx and are NOT
       loaded here).
       Across 4,415 dated rows spanning 2014-2026, `Vigencia` year minus registration
       number year `M<YYYY>` equals **5** for 4,406 rows (99.8%), confirming Mexico's
       5-year initial sanitary registration term (Art. 376 LGS).
       - Where `Vigencia` is printed (`DD-mmm-YYYY`) AND `vig_year - reg_year == 5`,
         the issue date `YYYY-MM-DD` = `(vig_year - 5)-MM-DD` (`date_precision="day"`).
         (Note: leap-day Feb 29 maps to Feb 28 safely if needed.)
       - Otherwise (2001-2013 PDFs without `Vigencia` column, or the 0.2% of rows
         where `vig_year - reg_year != 5`), ONLY the year from `M<YYYY>` is emitted
         (`date_precision="year"`).
       - Because the annual PDF archive begins in **2001** (`floor_year=2001`), any
         product whose global M1 approval preceded 2001 (`trastuzumab`, `rituximab`,
         `insulin_glargine`) MUST carry an `upper_bound` caveat on M3.
       - Indication/formulation exclusions:
         * `VOCABRIA` (182M2022) is HIV treatment cabotegravir, excluded from `cab_la`
           PrEP matching (`DEC-2026-12-12-03`); `APRETUDE` (177M2025, Suspensión) is kept.
         * `HERCEPTIN SC 600` (514M2015) is excluded as subcutaneous hyaluronidase combo.
         * `KADCYLA`, `ENHERTU`, `PHESGO`, `SOLIQUA` are excluded by biologic rules.

Running this module directly (with `pdfplumber`) writes the deterministic extracted cache
`data/extracted/mex_cofepris_2001_2026.csv`. `load_mex()` reads that cache using pure stdlib
so `atlas build`, `build_medicines.py`, and `build_biologics.py` stay fast and dependency-free.

Usage:
  uv run --no-project --with pdfplumber python3 scripts/registers_wave3a.py
"""
from __future__ import annotations

import calendar
import csv
import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parent.parent
MEX_CACHE = REPO / "data" / "extracted" / "mex_cofepris_2001_2026.csv"
MEX_SNAP = REPO / "sources" / "registers" / "MEX" / "2026-12-28"

ES_MONTHS = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dic": 12,
}

ES_TO_EN = [
    (r"\bbedaquinilina\b", "bedaquiline"),  # typo observed in Alop_ticos_2019.pdf
    (r"\bbedaquilina\b", "bedaquiline"),
    (r"\bdelamanida\b", "delamanid"),
    (r"\bpretomanida\b", "pretomanid"),
    (r"\bpironaridina\b", "pyronaridine"),
    (r"\bartesunato\b", "artesunate"),
    (r"\blamivudina\b", "lamivudine"),
    (r"\btenofovir\s+disoproxil\s+fumarato\b", "tenofovir disoproxil fumarate"),
    (r"\binsulina\s+glargina\b", "insulin glargine"),
    (r"\bvacuna\s+conjugada\s+neumoc[oó]cc?ica\s+13[\-\s]?valente\b", "pneumococcal 13-valent conjugate vaccine"),
    (r"\bvacuna\s+antineumoc[oó]cc?ica\s+conjugada\s+20[\-\s]?valente\b", "pneumococcal 20-valent conjugate vaccine"),
    (r"\bvacuna\s+contra\s+el\s+virus\s+del\s+papiloma\s+humano\b", "human papillomavirus vaccine"),
    (r"\bvacuna\s+recombinante\s+nonavalente\s+contra\s+el\s+virus\s+del\s+papiloma\s+humano\b", "human papillomavirus 9-valent vaccine"),
    (r"\brotavirus\s+vivo\s+atenuado\s+humano\b", "human rotavirus vaccine"),
    (r"\brotavirus\s+vivo\s+recombinante\s+\(humano[\-\s]bovino\)\s+pentavalente\b", "pentavalent rotavirus vaccine"),
    (r"\bsuspensi[oó]n\b", "suspension"),
    (r"\bsoluci[oó]n\b", "solution"),
    (r"\btabletas?\b", "tablet"),
    (r"\bcomprimidos?\b", "tablet"),
    (r"\binyectable\b", "injection"),
]

# Keywords to retain rows relevant to tracked vaccines, medicines, and biologics.
KEEP_RE = re.compile(
    r"prevenar|prevnar|synflorix|rotarix|rotateq|gardasil|menafrivac|mosquirix|pneumosil|rotavac|typbar|r21|cyvac|"
    r"dolutegravir|tivicay|cabotegravir|apretude|vocabria|lenacapavir|yeztugo|sunlenca|"
    r"bedaquilin|bedaquinil|sirturo|delamanid|deltyba|pretomanid|artesunat|pironaridin|pyramax|"
    r"trastuzumab|herceptin|trazimera|kanjinti|herzuma|ontruzant|ogivri|"
    r"rituximab|mabthera|rituxan|truxima|rixathon|ruxience|kikuzubam|"
    r"glargina|glargine|lantus|abasaglar|basaglar|semglee|toujeo|"
    r"tocilizumab|actemra|roactemra",
    re.I,
)


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _normalize_es(text: str) -> str:
    out = _clean(text)
    for pat, repl in ES_TO_EN:
        out = re.sub(pat, repl, out, flags=re.I)
    return out


def _issue_from_vigencia(reg_no: str, vig_raw: str) -> tuple[str, str, str]:
    """Return (iso_date, precision, date_shown) from COFEPRIS reg_no + Vigencia."""
    m_no = re.search(r"[A-Z](\d{4})", reg_no.upper())
    reg_yr = int(m_no.group(1)) if m_no else None
    m_vg = re.search(r"\b(\d{2})-([a-z]{3,4})-(\d{4})\b", vig_raw.lower())
    if m_vg and reg_yr and m_vg.group(2) in ES_MONTHS:
        day = int(m_vg.group(1))
        mon = ES_MONTHS[m_vg.group(2)]
        vig_yr = int(m_vg.group(3))
        if vig_yr - reg_yr == 5:
            max_d = calendar.monthrange(reg_yr, mon)[1]
            issue_d = f"{reg_yr:04d}-{mon:02d}-{min(day, max_d):02d}"
            return issue_d, "day", f"Vigencia {m_vg.group(0)} (5-yr term -> issued {issue_d})"
    if reg_yr and 1990 <= reg_yr <= 2026:
        return f"{reg_yr:04d}", "year", f"year {reg_yr} in reg_no {reg_no}" + (f" (Vigencia {vig_raw})" if vig_raw else "")
    return "", "", "no date"


def extract_cofepris_pdfs(snap: pathlib.Path = MEX_SNAP, out_csv: pathlib.Path = MEX_CACHE) -> list[dict[str, str]]:
    import pdfplumber

    rows: list[dict[str, str]] = []
    seen: set[str] = set()

    pdfs = sorted(
        p for p in snap.glob("*.pdf")
        if re.search(r"^(?:regalopa|alop)", p.name, re.I)
    )
    for p in pdfs:
        m_pdf_yr = re.search(r"(20\d{2})", p.name)
        pdf_yr = m_pdf_yr.group(1) if m_pdf_yr else ""
        with pdfplumber.open(p) as pdf:
            for pi, page in enumerate(pdf.pages, 1):
                for tbl in (page.extract_tables() or []):
                    if not tbl:
                        continue
                    # Detect column positions from header rows
                    hdr_idx = None
                    for i, r in enumerate(tbl[:3]):
                        joined = " ".join(_clean(c).lower() for c in r if c)
                        if "registro" in joined and "denominaci" in joined:
                            hdr_idx = i
                            break
                    cols: dict[str, int] = {}
                    if hdr_idx is not None:
                        for ci, c in enumerate(tbl[hdr_idx]):
                            cl = _clean(c).lower()
                            if "registro" in cl:
                                cols["reg"] = ci
                            elif "titular" in cl:
                                cols["holder"] = ci
                            elif "distintiva" in cl:
                                cols["brand"] = ci
                            elif "genérica" in cl or "generica" in cl:
                                cols["generic"] = ci
                            elif "forma" in cl:
                                cols["form"] = ci
                            elif "vigencia" in cl:
                                cols["vig"] = ci
                    for r in tbl[(hdr_idx + 1) if hdr_idx is not None else 0:]:
                        cells = [_clean(c) for c in r]
                        if not cells or not re.match(r"^\d+[A-Z]\d{4}", cells[0]):
                            continue
                        blob = " | ".join(cells)
                        if not KEEP_RE.search(blob):
                            continue
                        reg_no = re.sub(r"\s+SSA$", "", cells[0], flags=re.I).strip()
                        # Fallback layout heuristic matching 2001-2013 vs 2014-2026 PDFs
                        if cols and "brand" in cols and "generic" in cols:
                            brand = cells[cols["brand"]] if cols["brand"] < len(cells) else ""
                            generic = cells[cols["generic"]] if cols["generic"] < len(cells) else ""
                            holder = cells[cols["holder"]] if "holder" in cols and cols["holder"] < len(cells) else ""
                            form = cells[cols["form"]] if "form" in cols and cols["form"] < len(cells) else ""
                            vig = cells[cols["vig"]] if "vig" in cols and cols["vig"] < len(cells) else ""
                        elif int(pdf_yr or 0) <= 2010:
                            # 2001-2010: reg | brand | generic | form | [art226] | holder
                            brand = cells[1] if len(cells) > 1 else ""
                            generic = cells[2] if len(cells) > 2 else ""
                            form = cells[3] if len(cells) > 3 else ""
                            holder = cells[-1] if len(cells) > 4 else ""
                            vig = ""
                        else:
                            # 2011-2026: reg | holder | brand | generic | art226 | form | [tipo] | vig
                            holder = cells[1] if len(cells) > 1 else ""
                            brand = cells[2] if len(cells) > 2 else ""
                            generic = cells[3] if len(cells) > 3 else ""
                            form = cells[5] if len(cells) > 5 else ""
                            vig = cells[-1] if len(cells) > 6 else ""

                        # Strict exclusions
                        b_low = f"{brand} {generic}".lower()
                        if "herceptin sc" in b_low:
                            continue  # SC formulation with hyaluronidase
                        if "vocabria" in b_low:
                            continue  # HIV treatment cabotegravir, excluded from cab_la PrEP (DEC-2026-12-12-03)

                        # Keep exact raw vig if date-like
                        vig_clean = vig if re.search(r"\d{2}-[a-z]{3,4}-\d{4}", vig, re.I) else ""
                        iso_d, prec, d_shown = _issue_from_vigencia(reg_no, vig_clean)
                        key = f"{reg_no}|{brand}|{iso_d}"
                        if key in seen:
                            continue
                        seen.add(key)

                        # Add pediatric dispersible hint for Tivicay PD (GSK 5 mg tablet for oral suspension)
                        norm_api = _normalize_es(f"{generic} {brand}")
                        if "tivicay pd" in brand.lower():
                            norm_api = f"dolutegravir 5mg dispersible tablet ({norm_api})"
                        # Ensure COFEPRIS 234M2009 ("PREVENAR" + "13-VALENTE") matches prevenar13 regex
                        if "prevenar" in brand.lower() and re.search(r"13[\-\s]?valent", generic, re.I):
                            norm_api = f"prevenar 13 {norm_api}"

                        # Note: if generic is bare "Dolutegravir" for Tivicay, add form context cleanly
                        rows.append({
                            "registration_no": reg_no,
                            "brand": brand,
                            "ingredients": norm_api,
                            "ingredients_raw": generic,
                            "strength": "",
                            "form": _normalize_es(form),
                            "form_raw": form,
                            "holder": holder[:160],
                            "date": iso_d,
                            "date_precision": prec,
                            "date_kind": "first_registration" if iso_d else "none",
                            "date_shown": f"{d_shown} [{p.name} p.{pi}]",
                            "source_file": p.name,
                            "page": str(pi),
                        })

    # Add Synflorix 087M2009 from archived COFEPRIS index HTML (`cofepris_registros_index.html`)
    idx_html = snap / "cofepris_registros_index.html"
    if idx_html.exists():
        txt = idx_html.read_text(encoding="utf-8", errors="replace")
        if "Vacuna SYNFLORIX 087M2009 SSA" in txt and not any(r["registration_no"] == "087M2009" for r in rows):
            rows.append({
                "registration_no": "087M2009",
                "brand": "SYNFLORIX",
                "ingredients": "pneumococcal 10-valent conjugate vaccine",
                "ingredients_raw": "Vacuna SYNFLORIX 087M2009 SSA",
                "strength": "",
                "form": "suspension",
                "form_raw": "Ficha Técnica PDF",
                "holder": "GSK",
                "date": "2009",
                "date_precision": "year",
                "date_kind": "first_registration",
                "date_shown": "year 2009 in reg_no 087M2009 SSA [cofepris_registros_index.html]",
                "source_file": "cofepris_registros_index.html",
                "page": "1",
            })

    rows.sort(key=lambda r: (r["date"] if len(r["date"]) > 4 else r["date"] + "-01-01", r["registration_no"]))
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "registration_no", "brand", "ingredients", "ingredients_raw",
        "strength", "form", "form_raw", "holder", "date", "date_precision",
        "date_kind", "date_shown", "source_file", "page",
    ]
    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return rows


def load_mex(snap: pathlib.Path | None = None) -> list[dict[str, str]]:
    """Pure-stdlib loader reading the pre-extracted COFEPRIS cache CSV."""
    if not MEX_CACHE.exists():
        return []
    with MEX_CACHE.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


if __name__ == "__main__":
    extracted = extract_cofepris_pdfs()
    print(f"Extracted {len(extracted)} COFEPRIS entries -> {MEX_CACHE.relative_to(REPO)}")
    for r in extracted:
        print(f"  {r['date']:<10} ({r['date_precision']:<4}) {r['registration_no']:<10} {r['brand']:<20} | {r['ingredients_raw'][:45]} | {r['form_raw']}")
