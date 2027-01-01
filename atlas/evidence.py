"""Checks a submitted passage against its archived source, and against the cell it is submitted for.

`atlas intake` and `atlas verify` both use these checks, and `atlas check` looks up with them every passage
that the tables already quote. Each finding is one of two kinds:

  fail     the machine can tell that something is wrong, so the date is refused
  review   the machine cannot tell, so a person must look before the date is accepted

No finding means that the passage stands in the visible text of an archived page or data file, and that
it names the product, the country and the date. Every PDF gets a `review`: reading a PDF by machine is
too unreliable to call a passage verified, so the finding only says what the machine saw.
"""
from __future__ import annotations

import functools
import gzip
import html
import io
import json
import pathlib
import re
import unicodedata
import zipfile
from xml.etree import ElementTree

from atlas import REGISTRY
from atlas.build import sha256_file
from atlas.watcher import xlsx_rows

PAGE_TYPES = {".html", ".htm", ".xhtml", ".xml"}
TEXT_TYPES = {".txt", ".md"}
DATA_TYPES = {".csv", ".tsv", ".json", ".xlsx"}
MAX_UNPACKED_BYTES = 200_000_000
MAX_PDF_PAGES = 300
MIN_PART_WORDS = 3      # a shorter piece of an elided passage proves too little
MAX_GAP_CHARS = 1_000   # pieces further apart than this may not belong together

_BLOCK_TAG = re.compile(
    r"</?(?:address|article|aside|blockquote|br|caption|dd|div|dl|dt|figcaption|figure|footer|form|h[1-6]|header|hr|li|main|"
    r"nav|ol|option|p|pre|section|table|tbody|td|tfoot|th|thead|title|tr|ul)\b[^>]*>",
    re.I,
)
_HIDDEN = re.compile(r"<!--.*?-->|<(script|style)\b.*?</\1\s*>", re.I | re.S)
_WORD = re.compile(r"\d+|[^\W\d_]+|(?<=\d)[.,/:-](?=\d)")
_CLEAN = str.maketrans({**dict.fromkeys("‐‑‒–—―−", "-"), **dict.fromkeys("\u00ad\u200b\u200c\u200d\u2060\ufeff")})
_MARKS = re.compile(r"[\u0300-\u036f]")
_ELLIPSIS = re.compile(r"[\[(]?(?:\.{3,}|…)[\])]?|\s\|\s")
_QUOTED = re.compile(r'''"([^"]+)"|“([^”]+)”|(?<![^\s(\[:;,])'(.+?)'(?![^\s.,;:)\]])''')

# English, French, Portuguese, Spanish and Indonesian, without accents.
MONTHS = {
    1: "january jan janvier janv janeiro enero ene januari",
    2: "february feb fevrier fevr fevereiro fev febrero februari",
    3: "march mar mars marco marzo maret",
    4: "april apr avril avr abril abr",
    5: "may mai maio mayo mei",
    6: "june jun juin junho junio juni",
    7: "july jul juillet juil julho julio juli",
    8: "august aug aout agosto ago agustus agu",
    9: "september sept sep septembre setembro set septiembre setiembre",
    10: "october oct octobre outubro out octubre oktober okt",
    11: "november nov novembre novembro noviembre nopember",
    12: "december dec decembre dezembro dez diciembre dic desember des",
}


def _finding(severity: str, code: str, message: str) -> dict[str, str]:
    return {"gate": "quote_fidelity", "severity": severity, "code": code, "message": message}


def words(text: str) -> str:
    """The words of a text without capitals, accents or punctuation, one space apart and one at each end.

    Letters and digits are split ("50mg" is "50 mg") and a sign between two digits is kept, so 1/12 is
    not 11/2 and a number never matches part of a longer one.
    """
    text = _MARKS.sub("", unicodedata.normalize("NFKD", text.translate(_CLEAN))).casefold()
    return " " + " ".join(_WORD.findall(text)) + " "


def quoted_passages(evidence: str) -> list[str]:
    """What stands between quotation marks in the evidence of a record. An apostrophe ends nothing."""
    return [next(filter(None, m.groups())) for m in _QUOTED.finditer(evidence)]


# ---------------------------------------------------------------- is the passage in the source?

def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    declared = re.search(rb"""(?:charset|encoding)\s*=\s*["']?\s*([\w.:-]+)""", raw[:4096], re.I)
    try:
        return raw.decode(declared.group(1).decode("ascii") if declared else "cp1252", errors="replace")
    except LookupError:
        return raw.decode("cp1252", errors="replace")


def _visible_readings(markup: str) -> list[str]:
    """The text a reader sees, with inline tags read once as spaces and once as nothing."""
    body = _HIDDEN.sub(" ", markup)
    return [html.unescape(re.sub(r"<[^>]+>", mark, _BLOCK_TAG.sub(" ", body))) for mark in (" ", "")]


def _parts(passage: str) -> list[str]:
    return [p for p in (words(x).strip() for x in _ELLIPSIS.split(passage)) if p]


def _locate(parts: list[str], text: str) -> tuple[int, int] | None:
    """Where the first part starts and the widest gap between parts, or None unless all are there in order."""
    start, at, gap = -1, 0, 0
    for part in parts:
        hit = text.find(f" {part} ", at)
        if hit < 0:
            return None
        if start < 0:
            start = hit
        else:
            gap = max(gap, hit - at)
        at = hit + len(part) + 1
    return start, gap


@functools.lru_cache(maxsize=8)
def _pdf_pages(path: pathlib.Path, fingerprint: str, in_file_order: bool) -> tuple[int, list[str]]:
    """The number of pages, and the words of each page as they stand on it or in the order of the file.

    Kept like `_readings`, for the same reason.
    """
    import pdfplumber

    out = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages[:MAX_PDF_PAGES]:
            text = " ".join(w["text"] for w in page.extract_words(use_text_flow=True)) if in_file_order else page.extract_text() or ""
            text = re.sub(r"\(cid:\d+\)", " ", text)  # a sign that the font does not explain
            out.append(words(re.sub(r"(?<=\w)-\s*\n\s*(?=[a-z])", "", text)))
            page.close()
        return len(pdf.pages), out


def _look_in_pdf(parts: list[str], path: pathlib.Path) -> tuple[bool | None, str]:
    """Is the passage there (None: the machine cannot say), and one sentence for the person who checks the PDF."""
    fingerprint = sha256_file(path)
    for in_file_order in (False, True):
        try:
            total, pages = _pdf_pages(path, fingerprint, in_file_order)
        except ImportError:
            return None, "It was not read by this check, because no PDF reader is installed here."
        except Exception as exc:  # a damaged file can fail in many ways inside the PDF library
            return None, f"The file could not be read ({type(exc).__name__}): it may be damaged or locked."
        span = f"{total} page{'s' if total != 1 else ''}" if total <= MAX_PDF_PAGES else f"the first {MAX_PDF_PAGES} of {total} pages"
        if not any(page.strip() for page in pages):
            return None, f"It has no readable text in {span}: it is a scan or a blank file."
        found = _locate(parts, "".join(pages))
        if found:
            seen = 0
            for number, page in enumerate(pages, 1):
                seen += len(page)
                if found[0] < seen:
                    return True, f"The passage is on page {number} of {total}."
    return False, f"The passage was NOT found in the text of {span}."


def _sources(path: pathlib.Path) -> list[pathlib.Path]:
    """A register saved as many pages (..._start00000.html, ..._start00100.html) counts as one source."""
    many = re.match(r"^(.+_start)\d+(\.[^.]+)$", path.name)
    return sorted(path.parent.glob(f"{many.group(1)}*{many.group(2)}")) if many else [path]


def _open(source: pathlib.Path):
    return gzip.open(source) if source.suffix.lower() == ".gz" else source.open("rb")


def _plain_xlsx(raw: bytes) -> str:
    """The names of the sheets and every row, one to a line."""
    with zipfile.ZipFile(io.BytesIO(raw)) as book:
        sheets = re.findall(r'<sheet\b[^>]*?\sname="([^"]*)"', book.read("xl/workbook.xml").decode("utf-8"))
    return "\n".join([*map(html.unescape, sheets), *sorted(xlsx_rows(raw))])


def _texts(source: pathlib.Path) -> list[str]:
    out = []
    for path in _sources(source):
        with _open(path) as fh:
            raw = fh.read(MAX_UNPACKED_BYTES) if path.suffix.lower() == ".gz" else fh.read()
        out.append(_plain_xlsx(raw) if path.suffix.lower() == ".xlsx" else _decode(raw))
    return out


@functools.lru_cache(maxsize=4)
def _readings(source: pathlib.Path, kind: str, fingerprints: tuple[str, ...]) -> list[str]:
    """The words of a source, once for each way to read it.

    The last few sources are kept, because many dates come from one large file: the Global Fund's list takes
    20 seconds to read. The fingerprints are not used here; they make a changed file count as another one.
    """
    texts = _texts(source)
    if kind in PAGE_TYPES:
        return ["".join(words(t) for t in reading) for reading in zip(*map(_visible_readings, texts))]
    if kind == ".json":
        return ["".join(words(_plain_json(t)) for t in texts)]
    return ["".join(map(words, texts))]


def _is_pdf(source: pathlib.Path) -> bool:
    with _open(source) as fh:
        return fh.read(1024).lstrip().startswith(b"%PDF")


def holds(source: pathlib.Path, passage: str) -> bool | None:
    """Does the archived source hold the passage? None if this machine cannot read the source."""
    if source.is_file() and _is_pdf(source):
        return _look_in_pdf(_parts(passage), source)[0]
    codes = {f["code"] for f in check_passage(passage, source)}
    return None if "source_not_readable" in codes else not codes & {"evidence_too_short", "quote_not_in_archive", "passage_not_in_data_file"}


def check_passage(passage: str, source: pathlib.Path) -> list[dict[str, str]]:
    """Is the passage in the archived source, word for word?"""
    parts = _parts(passage)
    if not parts:
        return [_finding("fail", "evidence_too_short", "The passage has no words in it.")]
    if source.is_dir():
        return [_finding("review", "source_not_readable", "The source is a folder of files, which this check does not read.")]
    kind = pathlib.Path(source.stem if source.suffix.lower() == ".gz" else source).suffix.lower()
    if _is_pdf(source):
        return [_finding("review", "pdf_needs_person", f"The source is a PDF. {_look_in_pdf(parts, source)[1]}")]
    with _open(source) as fh:
        head = fh.read(4096)
    binary = kind != ".xlsx" and b"\0" in head and head[:2] not in (b"\xff\xfe", b"\xfe\xff")
    if binary or kind not in PAGE_TYPES | TEXT_TYPES | DATA_TYPES:
        return [_finding("review", "source_not_readable", f"The source is a {kind or 'file without a type'}, which this check does not read.")]
    try:
        readings = _readings(source, kind, tuple(sha256_file(path) for path in _sources(source)))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
        return [_finding("review", "source_not_readable", f"{source.name} is not an Excel file that this check can read.")]
    found = next(filter(None, (_locate(parts, text) for text in readings)), None)

    if not found:
        if kind in DATA_TYPES:
            return [_finding("review", "passage_not_in_data_file", f"The passage is not in {source.name} word for word. It is a data file, so the passage may describe its rows.")]
        if kind in PAGE_TYPES and _locate(parts, "".join(words(html.unescape(_plain_json(t))) for t in _texts(source))):
            return [_finding("review", "passage_only_in_code", f"The passage is in the code of {source.name}, not in the text a reader sees.")]
        missing = next((p for p in parts if not any(f" {p} " in text for text in readings)), "")
        detail = f"these words are not in it: {missing[:120]!r}" if missing else "its parts are there, but in another order"
        return [_finding("fail", "quote_not_in_archive", f"The passage is not in the archived file {source.name}; {detail}.")]

    out = []
    short = [p for p in parts if len(p.split()) < MIN_PART_WORDS]
    if short:
        out.append(_finding("review", "fragment_too_short", f"Part of the passage is too short to prove anything alone: {short[0]!r}."))
    if found[1] > MAX_GAP_CHARS:
        out.append(_finding("review", "fragments_far_apart", "The parts of the passage stand far apart in the source, so they may not belong together."))
    return out


def check_evidence(evidence: str, files: list[pathlib.Path]) -> list[dict[str, str]]:
    """The evidence of a record: is every passage that it quotes in one of the archived files that it names?

    The words outside the quotation marks are the Atlas's own, such as who said it and when. No source holds them,
    so a person reads them.
    """
    out = []
    for passage in quoted_passages(evidence):
        looked = [check_passage(passage, path) for path in files]
        out += next((found for found in looked if all(f["severity"] != "fail" for f in found)), looked[0])
    own = " ".join(_QUOTED.sub(" ", evidence).split())
    if words(own).strip():
        out.append(_finding("review", "words_outside_quotes", f"These words are the Atlas's own, not the source's: {own[:200]!r}."))
    return out


def _plain_json(text: str) -> str:
    """Undo JSON escapes, so that caf\\u00e9 reads as café."""
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    return re.sub(r"\\[nrt]", " ", text).replace("\\/", "/").replace('\\"', '"')


# ---------------------------------------------------------------- is it about this product, country and date?

@functools.cache
def load_names() -> dict:
    return json.loads((REGISTRY / "names.json").read_text(encoding="utf-8"))


@functools.cache
def _name_patterns() -> list[tuple[str, re.Pattern[str], str]]:
    """(product id or "" for one we do not track, pattern, plain name) for every known product name."""
    names = load_names()
    pairs = [(pid, n) for pid, listed in names["products"].items() for n in listed["exact"]]
    pairs += [("", n) for n in names["other_products"]]
    out = []
    for pid, name in pairs:
        pieces = [re.escape(words(piece).strip()) for piece in name.split("*")]
        out.append((pid, re.compile("(?<= )" + r" (?:\S+ ){0,6}?".join(pieces) + "(?= )"), "" if "*" in name else name))
    return out


def named_products(passage: str) -> tuple[set[str], str]:
    """Products that the passage names exactly, and the words left once those names are taken out.

    "" stands for a product the Atlas does not track. A name inside a longer name does not count:
    "Xpert MTB/RIF Ultra" does not name Xpert MTB/RIF.
    """
    text = words(passage)
    hits = [(pid, m.span(), bool(plain)) for pid, pattern, plain in _name_patterns() for m in pattern.finditer(text)]
    longer = [(pid, span) for pid, span, plain in hits if plain]
    named = {
        pid for pid, (a, b), _ in hits
        if not any(other != pid and x <= a and b <= y and y - x > b - a for other, (x, y) in longer)
    }
    rest = list(text)
    for _, (a, b), _ in hits:
        rest[a:b] = " " * (b - a)
    return named, words("".join(rest))


def names_country(passage: str, iso3: str) -> bool:
    text = words(passage)
    return any(words(name) in text for name in load_names()["countries"].get(iso3, []))


def names_date(passage: str, date: str, precision: str) -> bool:
    """Does the passage give this date, written in words or in figures that can be read only one way?"""
    text = words(passage)
    year, month, day = (list(map(int, date.split("-"))) + [0, 0])[:3]
    if f" {year} " not in text:
        return False
    if precision == "year":
        return True
    month_words = "(?:" + "|".join(MONTHS[month].split()) + ")"
    of = "(?:(?:of|de|del|d) )?"
    sep = "[./-]"
    if precision == "month":
        return bool(re.search(
            rf" {month_words} (?:\d{{1,2}} (?:st |nd |rd |th )?)?{of}{year} | {year} {sep} 0?{month} | 0?{month} {sep} {year} ", text))
    in_words = rf" 0?{day} (?:st |nd |rd |th |er |o |a )?{of}{month_words} | {month_words} (?:the )?0?{day} "
    in_figures = [rf" {year} {sep} 0?{month} {sep} 0?{day} "]
    if day > 12 or day == month:
        in_figures += [rf" 0?{day} {sep} 0?{month} {sep} {year} ", rf" 0?{month} {sep} 0?{day} {sep} {year} "]
    return any(re.search(pattern, text) for pattern in (in_words, *in_figures))


def check_subject(passage: str, product_id: str, product_name: str, iso3: str, country_name: str,
                  date: str, precision: str) -> list[dict[str, str]]:
    """Is the passage about this product, in this country, on this date?"""
    out = []
    named, rest = named_products(passage)
    others = ", ".join(sorted(named - {product_id, ""})) or "one the Atlas does not track"
    if product_id in named:
        if len(named) > 1:
            out.append(_finding("review", "several_products_named", f"The passage also names another product ({others}). Check which one the date is for."))
    elif named and not any(words(name) in rest for name in load_names()["products"][product_id]["wider"]):
        out.append(_finding("fail", "passage_names_other_product", f"The passage is about another product ({others}), not {product_name}."))
    else:
        also = f" and also names another product ({others})" if named else ""
        out.append(_finding("review", "product_not_named", f"The passage does not name {product_name} exactly{also}. Check that the date is for this product."))
    if iso3 and not names_country(passage, iso3):
        out.append(_finding("review", "country_not_named", f"The passage does not name {country_name}."))
    if not names_date(passage, date, precision):
        out.append(_finding("review", "date_not_in_passage", f"The passage does not give the date {date} in a form this check can read."))
    return out
