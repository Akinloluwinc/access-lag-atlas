"""Read archived Wave 2 national regulatory registers (Brazil ANVISA Open Data).

Forensic date semantics (verified 2026-12-23 against archived raw snapshots):

  BRA  ANVISA Open Data — Medicamentos (`DADOS_ABERTOS_MEDICAMENTOS.csv`, gzipped;
       230,420 entries: 85,777 Ativo + 144,643 Inativo):
       `DATA_FINALIZACAO_PROCESSO` (`DD/MM/YYYY`) preserves original registration approval
       dates to the day even after multi-decade renewals (e.g., MabThera 1998-06-29,
       Herceptin 1999-09-16, Lantus 2000-11-10, Rotarix 2005-07-11, Gardasil 2006-08-28,
       Prevenar 13 2010-04-19, Tivicay 2014-02-24). Retains inactive/expired entries
       (`lapsed_dropped=False`).

  BRA  ANVISA Open Data — Produtos para Saúde / IVDs (`TA_PRODUTO_SAUDE_SITE.csv`,
       gzipped; 117,519 entries):
       `DT_PUB_REGISTRO_CADASTRO` (`DD/MM/YYYY`) records original publication date of
       medical device / IVD registration (e.g., Xpert MTB/RIF Ultra 2018-02-19,
       Xpert MTB/XDR 2022-03-14, Autoteste de HIV OraQuick 2025-05-26).

Standard library only.
"""
from __future__ import annotations

import csv
import gzip
import pathlib
import re

PT_TO_EN = [
    (r"\btrastuzumabe\b", "trastuzumab"),
    (r"\brituximabe\b", "rituximab"),
    (r"\btocilizumabe\b", "tocilizumab"),
    (r"\binsulina\s+glargina\b", "insulin glargine"),
    (r"\bfumarato\s+de\s+bedaquilina\b", "bedaquiline fumarate"),
    (r"\bbedaquilina\b", "bedaquiline"),
    (r"\bdelamanide\b", "delamanid"),
    (r"\bpretomanida\b", "pretomanid"),
    (r"\bpironaridina\b", "pyronaridine"),
    (r"\bartesunato\s+de\s+s[oó]dio\b", "artesunate sodium"),
    (r"\bartesunato\s+s[oó]dico\b", "artesunate sodium"),
    (r"\bartesunato\b", "artesunate"),
    (r"\bdolutegravir\s+s[oó]dico\b", "dolutegravir sodium"),
    (r"\blamivudina\b", "lamivudine"),
    (r"\bfumarato\s+de\s+tenofovir\s+desoproxila\b", "tenofovir disoproxil fumarate"),
    (r"\btenofovir\b", "tenofovir"),
    (r"\blenacapavir\s+s[oó]dico\b", "lenacapavir sodium"),
    (r"\brotav[ií]rus\b", "rotavirus"),
    (r"\bpneumoc[oó]cic[ao]\b", "pneumococcal"),
    (r"\bpapilomav[ií]rus\b", "papillomavirus"),
    (r"\bmeningoc[oó]cic[ao]\b", "meningococcal"),
    (r"\bvacina\b", "vaccine"),
]


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _parse_br_date(raw: str) -> str:
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", _clean(raw))
    if not m:
        return ""
    y = int(m.group(3))
    if not (1970 <= y <= 2027):
        return ""
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"


def _normalize_ingredients(pt_text: str) -> str:
    txt = _clean(pt_text)
    out = txt
    for pat, repl in PT_TO_EN:
        out = re.sub(pat, repl, out, flags=re.I)
    return out


def load_bra(snap: pathlib.Path) -> list[dict[str, str]]:
    """Load archived ANVISA Open Data medicines, vaccines, and biologics."""
    gz = snap / "anvisa_medicamentos.csv.gz"
    if not gz.exists():
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    with gzip.open(gz, "rt", encoding="latin-1", errors="replace") as fh:
        for r in csv.DictReader(fh, delimiter=";"):
            brand = _clean(r.get("NOME_PRODUTO"))
            reg_no = _clean(r.get("NUMERO_REGISTRO_PRODUTO"))
            iso_d = _parse_br_date(r.get("DATA_FINALIZACAO_PROCESSO", ""))
            if not brand and not reg_no:
                continue
            key = f"{reg_no}|{brand}|{iso_d}"
            if key in seen:
                continue
            seen.add(key)
            raw_api = _clean(r.get("PRINCIPIO_ATIVO"))
            norm_api = _normalize_ingredients(raw_api)
            cat = _clean(r.get("CATEGORIA_REGULATORIA"))
            sit = _clean(r.get("SITUACAO_REGISTRO"))
            holder = _clean(r.get("EMPRESA_DETENTORA_REGISTRO"))
            # Strip leading CNPJ from holder for concise readability
            holder_clean = re.sub(r"^\d{14}\s*-\s*", "", holder)
            out.append({
                "registration_no": reg_no,
                "brand": brand,
                "ingredients": norm_api,
                "ingredients_raw": raw_api,
                "strength": "",
                "form": cat,
                "holder": holder_clean[:160],
                "status": sit,
                "date": iso_d,
                "date_precision": "day" if iso_d else "",
                "date_kind": "first_registration" if iso_d else "none",
                "date_shown": f"DATA_FINALIZACAO_PROCESSO {iso_d} ({cat or 'n/a'}, {sit or 'unknown'})" if iso_d else "no date",
            })
    return out


def load_bra_ivd(snap: pathlib.Path) -> list[dict[str, str]]:
    """Load archived ANVISA Open Data medical devices & In Vitro Diagnostics (IVDs)."""
    gz = snap / "anvisa_produtos_saude.csv.gz"
    if not gz.exists():
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    with gzip.open(gz, "rt", encoding="latin-1", errors="replace") as fh:
        for r in csv.DictReader(fh, delimiter=";"):
            brand = _clean(r.get("NOME_COMERCIAL"))
            tech = _clean(r.get("NOME_TECNICO"))
            reg_no = _clean(r.get("NUMERO_REGISTRO_CADASTRO"))
            iso_d = _parse_br_date(r.get("DT_PUB_REGISTRO_CADASTRO", ""))
            if not brand and not reg_no:
                continue
            key = f"{reg_no}|{brand}|{iso_d}"
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "registration_no": reg_no,
                "brand": brand,
                "tech_name": tech,
                "manufacturer": _clean(r.get("NOME_FABRICANTE")),
                "holder": _clean(r.get("DETENTOR_REGISTRO_CADASTRO")),
                "risk_class": _clean(r.get("CLASSE_RISCO")),
                "date": iso_d,
                "date_precision": "day" if iso_d else "",
                "date_kind": "first_registration" if iso_d else "none",
                "date_shown": f"DT_PUB_REGISTRO_CADASTRO {iso_d} (Classe {r.get('CLASSE_RISCO') or 'n/a'})" if iso_d else "no date",
            })
    return out
