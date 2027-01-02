"""Plain words for every code a reader meets, and one lag told with its label and its reason.

`web/js/epistemic.js` holds the same tables for the pages drawn in the browser. A test compares the two.
"""
from __future__ import annotations

import re
from typing import Any

STEP_WORDS = {
    "M1": "first approval",
    "M2": "WHO prequalification",
    "M3": "national registration",
    "M4": "financing or first order",
    "M5": "first delivery",
    "M6": "rollout",
}

STEP_EXPLAINED = {
    "M1": "The first approval by a stringent regulator such as the FDA or the EMA. The clock starts here. "
          "For some products the clock starts at another approval, such as India's regulator or WHO prequalification; "
          "the product's page says which.",
    "M2": "WHO prequalification, or for medicines the earlier of that and a tentative approval by the FDA.",
    "M3": "The first registration by the country's own regulator. A renewal never counts.",
    "M4": "The funding decision (Gavi, for vaccines) or the first order (the Global Fund, for medicines and tests).",
    "M5": "The first delivery to the country. Trial supplies do not count.",
    "M6": "The first use in a public programme. The rollout type says whether that was a national programme, "
          "a ministry pilot, an adopted policy or a sample of clinics.",
}

SCOPE_WORDS = {
    "national_programme": "national programme",
    "ministry_pilot": "ministry pilot",
    "policy_adoption": "policy adopted, use not shown",
    "clinic_network_sample": "a sample of clinics",
}

SCOPE_EXPLAINED = {
    "national_programme": "The date is the first use in the country's national programme. It does not show how widely "
                          "the product was used, or that it is still in use.",
    "ministry_pilot": "The date is the first use in a pilot or a first group of sites run with the ministry of health, "
                      "in part of the country.",
    # Bedaquiline, delamanid and pretomanid (DEC-2026-12-28-08): the label is given by the number of patients.
    "ministry_pilot_tb": "The national TB programme told WHO of fewer than 10 patients started on this medicine in a year, "
                         "or gave no number. The date is the first year with any patient. It does not mean a pilot in "
                         "part of the country.",
    "policy_adoption": "The year a national guideline or policy adopted the product. Use itself is not shown.",
    "clinic_network_sample": "The earliest use seen in a network of clinics that share their records. "
                             "Use elsewhere may be earlier.",
}

# TB medicines whose rollout type is set by the number of patients a programme reports to WHO (DEC-2026-12-28-08).
TB_THRESHOLD_PRODUCTS = ("bdq", "dlm", "pa")


def scope_explained(scope: str, product_id: str = "") -> str:
    """What a rollout type means for this product."""
    if scope == "ministry_pilot" and product_id in TB_THRESHOLD_PRODUCTS:
        return SCOPE_EXPLAINED["ministry_pilot_tb"]
    return SCOPE_EXPLAINED.get(scope, "")


# ISO 3166 two-letter codes of the countries in the Atlas. A two-letter code is read only from this table.
ISO2 = {
    "AO": "AGO", "AR": "ARG", "BJ": "BEN", "BF": "BFA", "BD": "BGD", "BR": "BRA", "BW": "BWA", "CI": "CIV", "CM": "CMR",
    "CD": "COD", "CO": "COL", "EG": "EGY", "ET": "ETH", "GH": "GHA", "ID": "IDN", "IN": "IND", "KE": "KEN", "KH": "KHM",
    "LK": "LKA", "MA": "MAR", "MX": "MEX", "ML": "MLI", "MZ": "MOZ", "MW": "MWI", "NA": "NAM", "NE": "NER", "NG": "NGA",
    "NP": "NPL", "PK": "PAK", "PE": "PER", "PH": "PHL", "RW": "RWA", "SN": "SEN", "SL": "SLE", "SZ": "SWZ", "TH": "THA",
    "TZ": "TZA", "UG": "UGA", "VN": "VNM", "ZA": "ZAF", "ZM": "ZMB", "ZW": "ZWE",
}

# Words in a product's name that say its form, strength or users. None of them names a product by itself.
GENERIC_NAME_WORDS = (
    "injection", "injectable", "long", "acting", "heat", "stable", "dispersible", "for", "children", "mg", "g",
    "test", "self", "hiv", "syphilis", "duo", "mtb", "rif", "ultra", "xdr", "matrix", "m", "st",
)

# Why a vaccine has no rollout date in a country.
ROLE_WORDS = {
    "other_brand": "the country uses another brand",
    "not_introduced": "not yet introduced",
    "brand_unknown": "the brand used is not known",
    "not_needed": "the vaccine is not needed here",
}

# What a filter of the lag table may be set to. A value outside the list is an error, never an empty answer.
FILTER_VALUES = {
    "modality": ("vaccine", "medicine", "diagnostic", "biologic"),
    "segment": ("A", "B", "C", "D", "E", "Total", "PQ_to_rollout", "reg_to_rollout", "to_first_doses", "PQ_to_first_doses",
                "approval_to_registration", "approval_to_delivery", "registration_to_delivery"),
    "role": ("first_introduction", "switch", "addition", "other_brand", "brand_unknown", "not_introduced", "not_needed",
             "medicine_country", "diagnostic_country", "biologic_country"),
    "m6_scope": ("national_programme", "ministry_pilot", "policy_adoption", "clinic_network_sample"),
}

STATUS_WORDS = {
    "not_found": "no date found",
    "not_applicable": "does not apply",
    "excluded_other_brand": "the country uses another brand",
    "open": "not yet introduced",
}

BOUND_WORDS = {
    "": "no caveat",
    "upper_bound": "at most",
    "lower_bound": "at least",
    "unknown_bound": "direction unknown",
    "excluded": "not counted",
}

BOUND_EXPLAINED = {
    "": "Neither date carries a caveat.",
    "upper_bound": "The later date is a latest possible date, so the true lag may be shorter.",
    "lower_bound": "The earlier date is a latest possible date, so the true lag may be longer.",
    "unknown_bound": "Both dates are latest possible dates, so the true lag may be shorter or longer.",
    "excluded": "A date is too uncertain to count, so this lag is kept out of every median.",
}

CAVEAT_WORDS = {"upper_bound": "latest possible date", "exclude": "not counted"}

PRECISION_WORDS = {"day": "exact day", "month": "month only", "year": "year only", "quarter": "quarter only"}

SEGMENT_WORDS = {
    "A": "first approval to WHO prequalification",
    "B": "WHO prequalification to national registration",
    "C": "WHO prequalification to financing or first order",
    "D": "financing or first order to first delivery",
    "E": "first delivery to rollout",
    "Total": "first approval to rollout",
    "PQ_to_rollout": "WHO prequalification to rollout",
    "reg_to_rollout": "national registration to rollout",
    "to_first_doses": "first approval to first delivery",
    "PQ_to_first_doses": "WHO prequalification to first delivery",
    "approval_to_registration": "first approval to national registration",
    "approval_to_delivery": "first approval to first delivery",
    "registration_to_delivery": "national registration to first delivery",
}


def cap(text: str) -> str:
    """First letter upper case, the rest untouched (so 'WHO' stays 'WHO')."""
    return text[:1].upper() + text[1:]


def plain(code: str) -> str:
    """A code with no entry in the tables above, made readable."""
    return str(code or "").replace("_", " ")


def _num(value: Any) -> float | None:
    try:
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


def fmt_interval(lo: Any, hi: Any, unit: str = "months") -> str:
    lo, hi = _num(lo), _num(hi)
    if lo is None or hi is None:
        return "—"
    a, b = f"{lo:.1f}", f"{hi:.1f}"
    return f"{a} {unit}" if a == b else f"{a} to {b} {unit}"


def fmt_years(lo: Any, hi: Any) -> str:
    lo, hi = _num(lo), _num(hi)
    if lo is None or hi is None:
        return "—"
    a, b = f"{lo / 12:.1f}", f"{hi / 12:.1f}"
    return f"{a} years" if a == b else f"{a} to {b} years"


def fmt_lag(bound: str, lo: Any, hi: Any, unit: str = "months", symbols: bool = True) -> str:
    """METHODOLOGY section 4.3: a claim about direction must hold across the whole precision range."""
    if bound == "excluded":
        return "not counted"
    if bound == "unknown_bound":
        return "direction unknown"
    lo, hi = _num(lo), _num(hi)
    if lo is None or hi is None:
        return "—"
    if bound == "upper_bound":
        return f"{'≤' if symbols else 'at most'} {hi:.1f} {unit}"
    if bound == "lower_bound":
        return f"{'≥' if symbols else 'at least'} {lo:.1f} {unit}"
    return fmt_interval(lo, hi, unit)


def short_reason(text: str) -> str:
    """'M4: reason. M5: the same reason.' becomes one sentence that names both steps."""
    parts = [p.strip() for p in re.split(r"(?=\bM[1-6]: )", str(text or "")) if p.strip()]
    by_reason: dict[str, list[str]] = {}
    for part in parts:
        m = re.match(r"^(M[1-6]): (.*)$", part, flags=re.S)
        step, reason = (m.group(1), m.group(2)) if m else ("", part)
        by_reason.setdefault(reason, [])
        if step:
            by_reason[reason].append(STEP_WORDS.get(step, step))
    out = []
    for reason, steps in by_reason.items():
        who = " and ".join(steps)
        out.append(f"{who[0].upper()}{who[1:]}: {reason}" if who else reason)
    return " ".join(out)


def lag_words(row: dict[str, Any] | None) -> dict[str, str]:
    """One lag row as a figure, a plain label, and the reason the label is there.

    kind is clean, weak (no caveat, but it rests on a date of low confidence), bounded, excluded, open or none.
    """
    if not row:
        return {"figure": "—", "label": "no record", "kind": "none", "reason": ""}
    status = str(row.get("status") or "")
    if status == "excluded_other_brand":
        return {"figure": "—", "label": STATUS_WORDS[status], "kind": "none", "reason": ""}
    if status.startswith("missing_"):
        special = {"brand_unknown": "the brand used is not known",
                   "not_needed": "the vaccine is not needed here"}.get(row.get("role") or "")
        steps = " and ".join(STEP_WORDS.get(c, c) for c in status[8:].split("_"))
        return {"figure": "—", "label": special or f"no date found for {steps}", "kind": "none", "reason": ""}
    if status == "open":
        return {"figure": f"{float(row['lag_low_months']):.1f}+ months", "label": STATUS_WORDS["open"],
                "kind": "open", "reason": "Still waiting when the latest WHO data ended."}
    if status != "computed":
        return {"figure": "—", "label": plain(status) or "no record", "kind": "none", "reason": ""}
    bound = row.get("bound") or ""
    flags = str(row.get("flags") or "")
    extra = []
    low = not bound and row.get("min_confidence") == "low"
    if low:
        extra.append("Rests on a date of low confidence.")
    if "negative" in flags:
        extra.append("The later step is dated before the earlier one.")
    elif "order_uncertain" in flags:
        extra.append("The order of the two steps is not certain.")
    reason = short_reason(row.get("caveats") or "") or (BOUND_EXPLAINED[bound] if bound else "")
    kind = ("excluded" if bound == "excluded" else "bounded") if bound else ("weak" if low else "clean")
    # "Not counted" and "direction unknown" are labels, not figures: they are said once.
    figure = "—" if bound in ("excluded", "unknown_bound") else fmt_lag(bound, row.get("lag_low_months"), row.get("lag_high_months"))
    return {"figure": figure, "label": BOUND_WORDS.get(bound, plain(bound)), "kind": kind,
            "reason": " ".join(x for x in [reason, *extra] if x)}


def lag_sentence(row: dict[str, Any] | None) -> str:
    """The same three things in one line of text, for an API field or a tool answer."""
    w = lag_words(row)
    if w["kind"] == "none":
        return w["label"][0].upper() + w["label"][1:] + "."
    if w["kind"] in ("bounded", "excluded") and (row or {}).get("bound") in ("upper_bound", "lower_bound"):
        head = fmt_lag(row["bound"], row.get("lag_low_months"), row.get("lag_high_months"), symbols=False)
    elif w["kind"] in ("bounded", "excluded"):
        head = w["label"]
    else:
        head = f"{w['figure']} ({w['label']})"
    return f"{head[0].upper()}{head[1:]}." + (f" {w['reason']}" if w["reason"] else "")
