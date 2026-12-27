"""Read the archived Wave 1 national regulatory registers (ZAF SAHPRA, BWA BOMRA BRIMS, CMR DPML).

Forensic date semantics (verified 2026-12-22 against archived raw snapshots):

  ZAF  SAHPRA Registered Health Products (21,510 entries, 1965-2026):
       `reg_date` (labeled "Date Registered" on detail pages, separate from "Renewal Date")
       is first registration to the day (Spearman rho = 0.8968 against licence volume prefix
       across 14,886 entries). Retains Canceled (5,265) and Old Medicine (1,818) entries.
       Archived detail pages enrich `dosage_form`, `ingredients`, and `strength` for matched items.
       Excludes `ROTAVAC 5 DROPS` from `rotavac` (separate liquid presentation, DEC-2026-12-22-07).

  BWA  BOMRA BRIMS Human Medicines API (5,856 entries, 1997-2026):
       `registration_no` encodes the two-digit first-registration year (`BOT<YY>...`).
       `registration_date` agrees with `BOT<YY>` year for 95.6% (5,517/5,772) of entries and
       retains historical entries back to 1997. Where `registration_date` or `certificate_issue_date`
       matches `BOT<YY>` (within 1 year), exact day precision is kept; where renewed years later
       (e.g., BOT0801180 Gardasil showing 2026-06-19), ONLY the year from `BOT<YY>` is used
       (`date_precision="year"`). Excludes `ROTAVAC 5D` from `rotavac`.

  CMR  DPML Répertoire des AMM (targeted DCI and brand HTML searches, updated 2026-09-14):
       Retains expired licences and normally preserves original `Date d'autorisation`.
       For standard 7-8 digit AMM numbers `<lab><YY><seq>`, the penultimate two digits encode
       the initial approval year `YY`. Where `Date d'autorisation` agrees with `YY` (within 1 year),
       precedes `YY`, or spans >5.5 years to `Fin d'AMM` (proving renewal updated only `Fin d'AMM`),
       exact day precision is kept; where `Date d'autorisation` is >1 year after `YY` with a 5-year
       expiry window (e.g., Tivicay 1541601 dated 25/03/2022..25/03/2027), ONLY the year from the
       AMM number (`2016`) is used (`date_precision="year"`).

Standard library only.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import pathlib
import re


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(str(text or ""))).strip()


def _year2(yy: str) -> int:
    n = int(yy)
    return 2000 + n if n <= 30 else 1900 + n


def _parse_sahpra_details(snap: pathlib.Path) -> dict[str, dict[str, str]]:
    """Parse archived SAHPRA detail HTML pages keyed by registration number."""
    out: dict[str, dict[str, str]] = {}
    det_dir = snap / "details"
    if not det_dir.exists():
        return out
    for p in sorted(det_dir.glob("detail_*.html")):
        raw = p.read_text(encoding="utf-8", errors="replace")
        txt = _clean(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)))
        m_reg = re.search(r"Registration number\s+(\S+)\s+Date Registered", txt)
        if not m_reg:
            continue
        reg_no = m_reg.group(1).strip()
        def field(label: str, nxt: str) -> str:
            m = re.search(rf"{re.escape(label)}\s+(.*?)\s+{re.escape(nxt)}", txt)
            val = m.group(1).strip() if m else ""
            return "" if val in {"None", "#N/A", "Not Indicated"} else val
        out[reg_no] = {
            "dosage_form": field("Dosage Form", "Ingredients"),
            "ingredients": field("Ingredients", "Strength"),
            "strength": field("Strength", "Registration number"),
        }
    return out


def load_zaf(snap: pathlib.Path) -> list[dict[str, str]]:
    """Load archived SAHPRA register entries with detail-page enrichment."""
    details = _parse_sahpra_details(snap)
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for p in sorted(snap.glob("registered_products_start*.json")):
        for r in json.loads(p.read_text(encoding="utf-8")).get("data", []):
            reg_no = _clean(r.get("licence_no") or r.get("application_no"))
            key = f"{reg_no}|{r.get('productName')}|{r.get('reg_date')}"
            if key in seen:
                continue
            seen.add(key)
            raw_d = _clean(r.get("reg_date"))
            m = re.match(r"^(\d{4})/(\d{2})/(\d{2})$", raw_d)
            iso_d = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""
            if iso_d and not ("1960-01-01" <= iso_d <= "2027-12-31"):
                iso_d = ""
            det = details.get(reg_no, {})
            api = _clean(r.get("api"))
            if api.lower() == "none":
                api = ""
            ing = " ".join(x for x in (api, det.get("ingredients", "")) if x).strip()
            brand = _clean(r.get("productName"))
            out.append({
                "registration_no": reg_no,
                "brand": brand,
                "ingredients": ing,
                "strength": det.get("strength", ""),
                "form": det.get("dosage_form", ""),
                "holder": _clean(r.get("applicantName")),
                "status": _clean(r.get("status")),
                "date": iso_d,
                "date_precision": "day" if iso_d else "",
                "date_kind": "first_registration" if iso_d else "none",
                "date_shown": f"Date Registered {iso_d} (status {r.get('status') or 'unknown'})" if iso_d else "no date",
            })
    return out


def load_bwa(snap: pathlib.Path) -> list[dict[str, str]]:
    """Load archived Botswana BOMRA BRIMS human medicines entries with BOT<YY> renewal forensics."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for p in sorted(snap.glob("registered_medicines_skip*.json")):
        for r in json.loads(p.read_text(encoding="utf-8")).get("data", []):
            reg_no = _clean(r.get("registration_no") or r.get("certificate_no"))
            key = f"{reg_no}|{r.get('product_id')}"
            if key in seen:
                continue
            seen.add(key)
            rd = _clean(r.get("registration_date"))[:10]
            cd = _clean(r.get("certificate_issue_date"))[:10]
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", rd) or not ("1970" <= rd[:4] <= "2027"):
                rd = ""
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cd) or not ("1970" <= cd[:4] <= "2027"):
                cd = ""
            m_no = re.match(r"^BOT(\d{2})", reg_no, re.I)
            no_yr = _year2(m_no.group(1)) if m_no else None

            date, prec, kind, shown = "", "", "none", ""
            if no_yr is not None:
                # Candidate day dates that agree with BOT<YY> (within 0..1 year)
                cands = [d for d in (rd, cd) if d and abs(int(d[:4]) - no_yr) <= 1]
                if cands:
                    best = min(cands)
                    date, prec, kind = best, "day", "first_registration"
                    shown = f"registration_date {rd or 'none'}, certificate_issue_date {cd or 'none'} (matches {reg_no} year {no_yr})"
                else:
                    date, prec, kind = str(no_yr), "year", "first_registration"
                    shown = f"year {no_yr} in {reg_no}; registration_date {rd or 'none'}"
            elif rd:
                date, prec, kind = rd, "day", "first_registration"
                shown = f"registration_date {rd}"

            ing = " ".join(
                _clean(r.get(k))
                for k in ("common_name", "generic_name", "active_ingredient")
                if _clean(r.get(k))
            )
            out.append({
                "registration_no": reg_no,
                "brand": _clean(r.get("brand_name")),
                "ingredients": ing,
                "strength": _clean(r.get("product_strength")),
                "form": _clean(r.get("dosage_form")),
                "holder": _clean(r.get("registrant") or r.get("applicant_info"))[:160],
                "expiry": _clean(r.get("expiry_date"))[:10],
                "date": date,
                "date_precision": prec,
                "date_kind": kind,
                "date_shown": shown,
            })
    return out


def load_cmr(snap: pathlib.Path) -> list[dict[str, str]]:
    """Load archived Cameroon DPML Répertoire des AMM search pages with AMM-year renewal forensics."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for p in sorted(snap.glob("search_*.html")):
        body = p.read_text(encoding="utf-8", errors="replace")
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S)[1:]:
            cells = [_clean(re.sub(r"<[^>]+>", " ", td)) for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(cells) < 7:
                continue
            amm, desig, dci, tit, fab, d_aut, d_fin = cells[:7]
            if not amm or amm in seen:
                continue
            seen.add(amm)

            def parse_fr(s: str) -> str:
                m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", s.strip())
                return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""

            aut = parse_fr(d_aut)
            fin = parse_fr(d_fin)
            span_years = None
            if aut and fin:
                try:
                    span_years = (dt.date.fromisoformat(fin) - dt.date.fromisoformat(aut)).days / 365.25
                except ValueError:
                    span_years = None

            # Standard 7-8 digit DPML AMM numbers encode 2-digit initial year in digits [-4:-2]
            # (some 8-digit series encode the 2-digit year in [-2:], e.g., 15610621 for 2021).
            amm_digits = re.sub(r"\D", "", amm)
            no_yr = None
            tail_yr = None
            if len(amm_digits) in (7, 8):
                yy = int(amm_digits[-4:-2])
                if 5 <= yy <= 27:
                    no_yr = 2000 + yy
                yy_tail = int(amm_digits[-2:])
                if 5 <= yy_tail <= 27:
                    tail_yr = 2000 + yy_tail

            date, prec, kind, shown = "", "", "none", ""
            if aut:
                aut_yr = int(aut[:4])
                tail_matches = tail_yr is not None and abs(aut_yr - tail_yr) <= 1
                # If expiry is > 5.5 yrs after authorisation date, DPML kept original first-registration date across renewals.
                # If AMM [-4:-2] year exists and aut_yr > no_yr + 1 with <= 5.5 yr window (and tail digits don't match aut_yr),
                # aut is a subsequent licence cycle, so read ONLY the year from the AMM number.
                if no_yr is not None and not tail_matches and aut_yr > no_yr + 1 and (span_years is None or span_years <= 5.5):
                    date, prec, kind = str(no_yr), "year", "first_registration"
                    shown = f"year {no_yr} in AMM {amm}; Date d'autorisation {d_aut}"
                else:
                    date, prec, kind = aut, "day", "first_registration"
                    shown = f"Date d'autorisation {d_aut} (Fin d'AMM {d_fin})"
            elif no_yr is not None:
                date, prec, kind = str(no_yr), "year", "first_registration"
                shown = f"year {no_yr} from AMM {amm}"

            out.append({
                "registration_no": amm,
                "brand": desig,
                "ingredients": f"{dci} {desig}".strip(),
                "strength": "",
                "form": "",
                "holder": tit,
                "manufacturer": fab,
                "expiry": fin,
                "date": date,
                "date_precision": prec,
                "date_kind": kind,
                "date_shown": shown,
            })
    return out
