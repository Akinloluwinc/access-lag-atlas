"""Shared definitions for the medicines slice: paths, country names and the rule
that decides which of the ten products a register, procurement or regulator entry is.

A product here is a medicine in one formulation from any maker (data/medicines/
products.csv), so entries are matched on their active ingredients, strength and
dosage form, never on a brand name.

classify(text, strength, form) returns (product_id, basis) or (None, reason).
  text      everything the source says about ingredients (generic name, brand,
            composition); used to find the active ingredients
  strength  the source's strength field, or "" if it has none
  form      the source's dosage-form field, or "" if it has none
basis is "full" when ingredient, strength and form all fit, or names what the
source left unstated ("strength_unstated", "form_unstated"), so a weaker match
can be told apart later.

Standard library only.
"""
from __future__ import annotations

import csv
import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parent.parent
MED = REPO / "data" / "medicines"
EXTRACTED = MED / "extracted"
RAW = REPO / "sources" / "medicines"
REGISTERS = REPO / "sources" / "registers"
MILESTONE_FIELDS = ["product_id", "iso3", "milestone_code", "date", "date_precision", "status",
                    "source_id", "evidence", "confidence", "notes"]

# Active ingredients that matter for telling the ten products from their neighbours.
# Order matters only for tenofovir: the alafenamide form is tested first.
ACTIVES = [
    ("taf", r"tenofovir\W{0,3}alaf[ea]n[ae]mide|alaf[ea]n[ae]mide"),
    ("tdf", r"tenofo?v[a-z]*r"),
    ("dolutegravir", r"dolut[a-z]*gra[a-z]*\s?vir"),
    ("lamivudine", r"lamivudin"),
    ("abacavir", r"abacavir"),
    ("emtricitabine", r"emtricitabin"),
    ("rilpivirine", r"rilpivirin"),
    ("bictegravir", r"bictegravir"),
    ("cabotegravir", r"cabotegravir"),
    ("lenacapavir", r"lenacapavir"),
    ("bedaquiline", r"bedaquilin"),
    ("pretomanid", r"pretomanid"),
    ("delamanid", r"delamanid"),
    ("artesunate", r"artesunat"),
    ("pyronaridine", r"pyronaridin"),
    ("amodiaquine", r"amodiaquin"),
    ("mefloquine", r"mefloquin"),
    ("sulfadoxine", r"sul(?:f|ph)adoxin"),
    ("pyrimethamine", r"pyrimethamin"),
    ("lumefantrine", r"lumefantrin"),
    ("artemether", r"artemether"),
    ("piperaquine", r"piperaquin"),
    ("linezolid", r"linezolid"),
    ("moxifloxacin", r"moxifloxacin"),
]
ACTIVES = [(name, re.compile(pattern, re.I)) for name, pattern in ACTIVES]
INJECTION = re.compile(r"inject|\binj\b|powder|poudre|vial|intraven|intramusc|parenteral|lyophil|subcutan|solution|suspension|perfusion|\bi\.?v\b", re.I)
NOT_INJECTION = re.compile(r"suppos|rectal|capsul|g[eé]lule|tablet|comprim|\btab\b|granul", re.I)
DISPERSIBLE = re.compile(r"dispers|for (?:oral )?suspension|oral suspension|soluble", re.I)
TABLET = re.compile(r"tablet|comprim|\btabs?\b|film", re.I)


def actives(text: str) -> set[str]:
    found = set()
    low = text.lower()
    for name, pattern in ACTIVES:
        if name == "tdf":
            # tenofovir counts as the disoproxil form only where it is not followed by alafenamide
            stripped = ACTIVES[0][1].sub(" ", low)
            if pattern.search(stripped):
                found.add("tdf")
        elif pattern.search(low):
            found.add(name)
    return found


def numbers(strength: str) -> list[float]:
    return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", strength or "")]


def classify(text: str, strength: str = "", form: str = "", strict: bool = False) -> tuple[str | None, str]:
    """Which product an entry is. strict=True refuses any entry that leaves strength or form unstated."""
    found = actives(text)
    where = f"{text} {form}"
    nums = numbers(strength) or [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*mg", text, re.I)]

    def has(*values: float) -> bool:
        return any(abs(n - v) < 0.01 or (v == 50 and 52 < n < 53) for n in nums for v in values)

    def done(pid: str, basis: str) -> tuple[str | None, str]:
        if strict and basis != "full":
            return None, f"{pid} but {basis}"
        return pid, basis

    if found == {"dolutegravir"}:
        dispersible = bool(DISPERSIBLE.search(where) or re.search(r"\bDT\b", text))
        if dispersible:
            if has(5, 10) or not nums:
                return done("dtg_ped", "full" if nums else "strength_unstated")
            return None, "dispersible dolutegravir of another strength"
        if has(50):
            return done("dtg50", "full" if TABLET.search(where) else "form_unstated")
        if has(10) and "tivicay" in text.lower():
            # the originator's 10 mg tablet is film-coated and not dispersible; its dispersible tablet is 5 mg
            return None, "Tivicay 10 mg film-coated tablet, not the dispersible product"
        if has(5, 10):
            # a 5 mg or 10 mg tablet not described as dispersible: the children's product, form left unstated
            return done("dtg_ped", "form_unstated")
        if not nums:
            return done("dtg50", "strength_unstated")
        return None, "dolutegravir of another strength"
    if found == {"dolutegravir", "lamivudine", "tdf"}:
        return done("tld", "full" if has(50) and has(300) else "strength_unstated")
    if found == {"cabotegravir"}:
        if NOT_INJECTION.search(where) and not INJECTION.search(where):
            return None, "cabotegravir tablets"
        if INJECTION.search(where) or has(600):
            return done("cab_la", "full")
        return None, "cabotegravir, form unstated"
    if found == {"lenacapavir"}:
        if NOT_INJECTION.search(where) and not INJECTION.search(where):
            return None, "lenacapavir tablets"
        if INJECTION.search(where) or has(463.5):
            return done("len_inj", "full")
        return None, "lenacapavir, form unstated"
    if found == {"bedaquiline"}:
        if has(100):
            return done("bdq", "full")
        return done("bdq", "strength_unstated") if not nums else (None, "bedaquiline of another strength")
    if found == {"delamanid"}:
        if has(50):
            return done("dlm", "full")
        return done("dlm", "strength_unstated") if not nums else (None, "delamanid of another strength")
    if found == {"pretomanid"}:
        return done("pa", "full" if has(200) else "strength_unstated")
    if found == {"artesunate"}:
        if INJECTION.search(where) and not re.search(r"suppos|rectal|capsul", where, re.I):
            return done("as_inj", "full")
        return None, "artesunate, not for injection or form unstated"
    if found == {"artesunate", "pyronaridine"}:
        return done("pyras", "full")
    return None, "other"


def read_csv(path: pathlib.Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: pathlib.Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def latest_snapshot(folder: pathlib.Path, *needed: str) -> pathlib.Path:
    """The newest dated folder that holds every file in `needed`."""
    snaps = sorted(p for p in folder.iterdir() if p.is_dir()) if folder.exists() else []
    snaps = [p for p in snaps if all((p / name).exists() for name in needed)]
    if not snaps:
        raise SystemExit(f"no snapshot under {folder}{' with ' + ', '.join(needed) if needed else ''}; run the fetch script first")
    return snaps[-1]


def full_snapshot() -> pathlib.Path:
    """The newest medicines snapshot that fetch_medicine_sources.py saved whole. A folder saved for a few countries lacks files."""
    return latest_snapshot(RAW, "who_pq_medicines.csv", "drugsfda.zip", "ema_medicines.xlsx", "bfa_products.html.gz",
                           "gf_pqr_transactions.csv.gz", "who_wmr_2013.pdf")


def products() -> list[dict]:
    return read_csv(MED / "products.csv")


def countries() -> list[dict]:
    return read_csv(MED / "countries.csv")
