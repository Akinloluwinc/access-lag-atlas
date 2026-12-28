"""Public "Submit Primary Evidence" Intake Agent (`python3 -m atlas intake`).

Parses structured submissions from either:
  1. GitHub Issue Form markdown (`.github/ISSUE_TEMPLATE/submit_primary_evidence.yml`), or
  2. JSON payloads (`--json-file`).

Workflow:
  - Validates the product, country, milestone, date and addresses
  - Compares with the cell as it stands: empty, already holding a date (a conflict), or settled as not applicable
  - Archives primary source bytes (via `--local-source` or polite TLS-strict HTTP fetch; never bypasses bot gates)
  - Runs the verifier's trap screening. What the machine finds wrong is refused; what it cannot tell (every PDF,
    for example) is listed under `needs_person` and makes the submission Tier 2
  - With `--apply`, writes ONLY to declarative override/reference/source/manifest files (never hand-editing
    generated CSVs), ready for `python3 -m atlas build && atlas check && atlas verify`

Where an accepted date is written
  vaccine M6            data/reference/m6_events.csv, from which the build works out the country's status
  other vaccine dates   data/overrides/vaccines_milestones.csv
  everything else       <slice>/reference/extra_milestones.csv and extra_sources.csv
  scope and pathway     data/reference/submitted_scopes.csv
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import ipaddress
import json
import mimetypes
import pathlib
import re
import shutil
import socket
import ssl
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from atlas import REPO
from atlas.build import sha256_file
from atlas.evidence import named_products
from atlas.vaccines import MILESTONE_FIELDS, read_csv
from atlas.verifier import screen_milestone_submission
from atlas.watcher import BOT_GATE_MARKERS, USER_AGENT

DATE_RE = {
    "day": re.compile(r"^\d{4}-\d{2}-\d{2}$"),
    "month": re.compile(r"^\d{4}-\d{2}$"),
    "year": re.compile(r"^\d{4}$"),
}

MAX_SOURCE_BYTES = 25_000_000
MAX_TEXT = 1_000        # characters in the passage or the notes; the longest passage in the Atlas has 567
VACCINE_EVENTS = ("first_introduction", "switch", "addition")
PATHWAYS = ("national_standard", "who_crp", "special_or_emergency_auth", "regional_joint_review")
CAVEAT_FIELDS = ["product_id", "iso3", "milestone_code", "caveat", "segments", "reason"]
SCOPE_FIELDS = ["product_id", "iso3", "milestone_code", "source_id", "m6_scope", "regulatory_pathway"]
SOURCE_FIELDS = ["source_id", "publisher", "title", "url", "retrieved_on", "access_method", "archived_copy"]
CELL = ("product_id", "iso3", "milestone_code")

FIELD_HEADING_MAP = {
    "product id": "product_id",
    "country (iso3)": "iso3",
    "milestone code": "milestone_code",
    "observed date": "date",
    "date precision": "date_precision",
    "primary source url": "source_url",
    "source publisher": "publisher",
    "source title": "source_title",
    "verbatim evidence quote": "evidence",
    "m6 rollout scope (if m6)": "m6_scope",
    "what happened (vaccine m6 only)": "vaccine_event",
    "m3 regulatory pathway (if m3)": "regulatory_pathway",
    "caveat (if date is an upper bound or excluded)": "caveat",
    "caveat reason / submitter notes": "notes",
    "confidence": "confidence",
}


def parse_issue_markdown(body: str) -> dict[str, str]:
    """Parse GitHub Issue Form markdown (`### Label\\n\\nValue`) into a normalized dict."""
    sections = re.split(r"^###\s+(.+?)\s*$", body.strip(), flags=re.M)
    parsed: dict[str, str] = {}
    for i in range(1, len(sections) - 1, 2):
        heading = sections[i].strip().lower()
        val = sections[i + 1].strip()
        if val in ("_No response_", "None", "none", "N/A", "n/a", ""):
            val = ""
        key = FIELD_HEADING_MAP.get(heading)
        if key:
            parsed[key] = val
    # Normalize dropdown labels like "r21 — R21/Matrix-M" or "SEN — Senegal"
    for k in ("product_id", "iso3", "milestone_code", "date_precision", "m6_scope", "vaccine_event", "regulatory_pathway", "caveat", "confidence"):
        if parsed.get(k):
            parsed[k] = re.split(r"\s+[—–-]\s+|\s+\(", parsed[k], maxsplit=1)[0].strip()
    if parsed.get("iso3", "").upper() == "GLOBAL":
        parsed["iso3"] = ""
    elif parsed.get("iso3"):
        parsed["iso3"] = parsed["iso3"].upper()
    if parsed.get("milestone_code"):
        parsed["milestone_code"] = parsed["milestone_code"].upper()
    return parsed


def _validate_public_https_url(url: str) -> None:
    """Block SSRF against non-HTTPS schemes, credentials, localhost, private RFC1918, and link-local/metadata IPs."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ValueError("Live source fetch strictly requires an https:// URL.")
    if parsed.username or parsed.password:
        raise ValueError("Credentials in source URLs are not permitted.")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError(f"Disallowed internal/local hostname: {host!r}")
    port = parsed.port or 443
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"DNS resolution failed for {host!r}: {exc}") from exc
    if not infos:
        raise ValueError(f"No DNS records returned for {host!r}")
    for info in infos:
        ip_str = info[4][0]
        ip = ipaddress.ip_address(ip_str.split("%")[0])
        if (
            not ip.is_global
            or ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise ValueError(f"Blocked non-public IP address {ip} for host {host!r} (SSRF guard).")


class _SafeHttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every HTTP redirect hop against _validate_public_https_url before following."""

    def __init__(self, max_redirects: int = 5) -> None:
        super().__init__()
        self.max_redirects = max_redirects
        self.redirect_count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.redirect_count += 1
        if self.redirect_count > self.max_redirects:
            raise urllib.error.HTTPError(req.full_url, code, "Too many redirects", headers, fp)
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_public_https_url(resolved)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _fetch_source(url: str, folder: pathlib.Path) -> tuple[pathlib.Path | None, dict[str, str]]:
    """Download one source into a folder. Returns its path and its HTTP details, or None and an `error`."""
    try:
        _validate_public_https_url(url)
    except ValueError as exc:
        return None, {"error": f"URL rejected by SSRF guard: {exc}"}
    ctx = ssl.create_default_context()
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ctx),
        _SafeHttpsRedirectHandler(max_redirects=5),
    )
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with opener.open(req, timeout=25) as resp:
            raw = resp.read(MAX_SOURCE_BYTES + 1)
            content_type = resp.headers.get("Content-Type") or ""
            status = str(resp.status)
    except urllib.error.HTTPError as exc:
        return None, {"error": f"The source could not be downloaded: HTTP {exc.code} {_plain(str(exc.reason))}"}
    except Exception as exc:
        return None, {"error": f"The source could not be downloaded: {type(exc).__name__}: {_plain(str(exc), 200)}"}
    if len(raw) > MAX_SOURCE_BYTES:
        return None, {"error": f"The source is larger than {MAX_SOURCE_BYTES // 1_000_000} MB, so a person must archive it by hand."}
    if not raw:
        return None, {"error": "The address returned an empty file."}
    if any(m in raw[:32_000].decode("utf-8", errors="ignore").lower() for m in BOT_GATE_MARKERS):
        return None, {"error": "Blocked by CAPTCHA or bot verification gate; cannot archive automatically."}
    ext = mimetypes.guess_extension(content_type.split(";")[0].strip().lower()) or pathlib.PurePosixPath(urllib.parse.urlparse(url).path).suffix or ".html"
    if raw[:1024].lstrip().startswith(b"%PDF"):
        ext = ".pdf"
    out = folder / f"source{'.html' if ext == '.htm' else ext.lower()}"
    out.write_bytes(raw)
    return out, {"http_status": status, "content_type": content_type}


def _edit_csv(
    path: pathlib.Path, replaces: Callable[[dict[str, str]], bool], new_row: dict[str, str] | None = None, fields: list[str] | None = None
) -> None:
    """Put new_row in place of the rows it replaces, or at the end. With no new_row, only take them out.

    Every other line keeps its exact bytes, so that a review of the change shows nothing else.
    """
    lines: list[str] = []
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            lines = fh.readlines()
    reader = csv.reader(lines)
    header = next(reader, None) or fields or list(new_row or {})
    end = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"

    def as_line(values: list[str]) -> str:
        out = io.StringIO()
        csv.writer(out, lineterminator=end).writerow(values)
        return out.getvalue()

    at = reader.line_num
    kept = lines[:at] or [as_line(header)]
    new = [as_line([new_row.get(f, "") for f in header])] if new_row else []
    for values in reader:
        if replaces(dict(zip(header, values))):
            kept, new = kept + new, []
        else:
            kept += lines[at:reader.line_num]
        at = reader.line_num
    if new and not kept[-1].endswith("\n"):
        kept[-1] += end
    if new_row or len(kept) < len(lines):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            fh.writelines(kept + new)


def _append_manifest(
    manifest_path: pathlib.Path, rel_path: str, file_path: pathlib.Path, url: str, today: str, details: dict[str, str] | None = None
) -> str:
    digest = sha256_file(file_path)
    if rel_path not in ({r["path"] for r in read_csv(manifest_path)} if manifest_path.is_file() else set()):
        row = {"path": rel_path, "url": url, "retrieved_at_utc": f"{today}T00:00:00Z", "retrieved_on": today,
               "bytes": str(file_path.stat().st_size), "sha256": digest, **(details or {})}
        _edit_csv(manifest_path, lambda _: False, row,
                  ["path", "url", "retrieved_at_utc", "http_status", "bytes", "sha256", "content_type"])
    return digest


def _upsert_csv_row(path: pathlib.Path, key_cols: tuple[str, ...], new_row: dict[str, str], fields: list[str] | None = None) -> None:
    key = [new_row.get(c, "") for c in key_cols]
    _edit_csv(path, lambda r: [r.get(c, "") for c in key_cols] == key, new_row, fields)


def _drop_cell(path: pathlib.Path, pid: str, iso: str, code: str) -> None:
    """Remove the rows of one product, country and milestone, if the file has any."""
    _edit_csv(path, lambda r: [r.get(c) for c in CELL] == [pid, iso, code])


def _one_line(text: str | None) -> str:
    """Submitted text as one line. A leading = + - or @ is dropped, because a spreadsheet would run it as a formula."""
    return re.sub(r"\s+", " ", text or "").strip().lstrip("=+-@").strip()


def _plain(text: str | None, limit: int = 40) -> str:
    """A form choice, or a server's answer, with nothing in it that Markdown or GitHub would act on."""
    return re.sub(r"[^\w .,:/-]", "", _one_line(text))[:limit]


def _real_date(text: str, precision: str) -> dt.date | None:
    """First day the date can mean, or None when it is malformed or not in the calendar."""
    if precision not in DATE_RE or not DATE_RE[precision].match(text):
        return None
    try:
        return dt.date(*(list(map(int, text.split("-"))) + [1, 1])[:3])
    except ValueError:
        return None


def _vaccine_event(given: str, role: str, held: str, vaccine: str, country: str) -> tuple[str, str]:
    """(event, problem): what a vaccine M6 date records, given the country's present status."""
    if given and given not in VACCINE_EVENTS:
        return "", f"Unknown vaccine event {given!r}; must be one of {', '.join(VACCINE_EVENTS)}."
    if held:  # the pair already has a date: keep its event unless the submission says otherwise
        return given or held, ""
    if role in ("not_introduced", "not_needed"):
        if given in ("switch", "addition"):
            return "", (f"{country} uses no vaccine of this type yet, according to WHO, so {vaccine} cannot be a {given} there. "
                        "Choose first_introduction, or submit the other brand first.")
        return "first_introduction", ""
    if not given:
        return "", (f"WHO's data show that {country} already uses a vaccine of this type. Say what happened: 'switch' if {vaccine} replaced it, "
                    "'addition' if it is used beside it, or 'first_introduction' if this was the first of its type.")
    return given, ""


def _url_problem(url: str) -> str:
    """Why this address cannot be a public source, or "". The download checks every hop again."""
    if not re.match(r"^https://\S+$", url, flags=re.I):
        return "Primary source URL must start with https:// and have no space in it."
    host = (urllib.parse.urlparse(url).hostname or "").strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        return f"Disallowed non-public source URL hostname: {_plain(host)!r}"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return ""
    return "" if ip.is_global else f"Disallowed private/internal IP address in source URL: {ip}"


def process_intake(
    submission: dict[str, str],
    *,
    local_source: pathlib.Path | None = None,
    apply_changes: bool = False,
    fetch_live: bool = False,
    repo_root: pathlib.Path = REPO,
) -> dict[str, Any]:
    """Screen one submission and, with apply_changes, write it to the curated files.

    `accepted` says that nothing was found wrong. It does not say that the date is right: `needs_person`
    lists what a person must still check, and any entry there makes the submission Tier 2.
    """
    with tempfile.TemporaryDirectory(prefix="atlas-intake-") as scratch:
        return _process(submission, local_source, apply_changes, fetch_live, repo_root, pathlib.Path(scratch))


def _process(
    submission: dict[str, str],
    local_source: pathlib.Path | None,
    apply_changes: bool,
    fetch_live: bool,
    repo_root: pathlib.Path,
    scratch: pathlib.Path,
) -> dict[str, Any]:
    data = repo_root / "data"
    products = {p["product_id"]: p for p in json.loads((repo_root / "registry" / "products.json").read_text(encoding="utf-8"))["products"]}
    countries = {c["iso3"]: c for c in json.loads((repo_root / "registry" / "countries.json").read_text(encoding="utf-8"))["countries"]}

    def choice(field: str) -> str:
        return _plain(submission.get(field))

    pid, code = choice("product_id"), choice("milestone_code").upper()
    iso = "" if code in ("M1", "M2") else choice("iso3").upper()
    date_str, prec = choice("date"), choice("date_precision").lower()
    url = (submission.get("source_url") or "").strip()
    evidence, notes = _one_line(submission.get("evidence")), _one_line(submission.get("notes"))
    m6_scope = choice("m6_scope") if code == "M6" else ""
    reg_path = choice("regulatory_pathway") if code == "M3" else ""
    caveat = choice("caveat")
    confidence = choice("confidence").lower() or "medium"
    prec = prec or next((name for name, rx in DATE_RE.items() if rx.match(date_str)), "")
    needs_person: list[str] = []

    def refuse(status: str, problems: list[str], flags: list[dict[str, str]] | None = None) -> dict[str, Any]:
        return {"accepted": False, "autonomy_tier": 2, "status": status, "errors": problems, "flags": flags or [],
                "needs_person": needs_person, "applied": False}

    # ---- the form itself
    today = dt.date.today()
    first_day = _real_date(date_str, prec)
    errors: list[str] = []
    if pid not in products:
        errors.append(f"Unknown product_id: {pid!r}")
    if code not in ("M1", "M2", "M3", "M4", "M5", "M6"):
        errors.append(f"Invalid milestone_code: {code!r}")
    elif code not in ("M1", "M2") and iso not in countries:
        errors.append(f"Unknown or missing country iso3 for {code}: {iso!r}")
    if first_day is None:
        errors.append(f"Date {date_str!r} is not a real date with precision {prec!r} (expected YYYY, YYYY-MM, or YYYY-MM-DD).")
    if problem := _url_problem(url):
        errors.append(problem)
    if caveat not in ("", "upper_bound", "exclude"):
        errors.append(f"Invalid caveat {caveat!r}; must be '', 'upper_bound', or 'exclude'.")
    if reg_path and reg_path not in PATHWAYS:
        errors.append(f"Invalid regulatory pathway {reg_path!r}; must be one of {', '.join(PATHWAYS)}.")
    if confidence not in ("high", "medium", "low"):
        errors.append(f"Invalid confidence {confidence!r}.")
    for label, text in (("passage", evidence), ("notes", notes)):
        if len(text) > MAX_TEXT:
            errors.append(f"The {label} has {len(text)} characters; the limit is {MAX_TEXT}. Quote only the sentences that give the date.")
    if errors:
        return refuse("rejected_validation", errors)

    # ---- the cell as it stands
    product, country = products[pid], countries.get(iso, {})
    modality, name, place = product["modality"], product["display_name"], country.get("name", "the world")
    slice_dir = {"vaccine": data, "medicine": data / "medicines", "diagnostic": data / "diagnostics", "biologic": data / "biologics"}[modality]
    cell = next((r for r in read_csv(data / "unified" / "milestones.csv") if (r["product_id"], r["iso3"], r["milestone_code"]) == (pid, iso, code)), {})
    is_conflict = cell.get("status") == "found"
    if is_conflict and (cell["date"], cell["date_precision"]) == (date_str, prec):
        return refuse("already_recorded", [f"The Atlas already has this date for {name}, {place}, {code} (source {cell['source_id']})."])
    if is_conflict:
        needs_person.append(f"The Atlas already has {cell['date']} here (source {cell['source_id']}). Decide which date stands.")

    vaccine_event = event_problem = who_first = who_through = ""
    if modality == "vaccine" and code == "M6":
        role = next(r for r in read_csv(data / "extracted" / "m6_roles.csv") if (r["product_id"], r["iso3"]) == (pid, iso))
        who_first = role["who_first_year"]
        who_through = next((r["data_through"] for r in read_csv(data / "extracted" / "who_intro_pilot.csv") if r["iso3"] == iso), "")
        vaccine_event, event_problem = _vaccine_event(choice("vaccine_event"), role["role"], cell.get("role", "") if is_conflict else "", name, place)
        if vaccine_event and role["role"] not in ("not_introduced", "brand_unknown", vaccine_event):
            needs_person.append(f"{place} is recorded as {role['role']} for {name}; this would make it {vaccine_event}.")
    elif cell.get("status") == "not_applicable":
        needs_person.append(f"The Atlas marks {code} as not applicable here: {cell['notes'] or cell['evidence']}")

    # ---- the source, and the verifier's screening
    details: dict[str, str] = {}
    source: pathlib.Path | None = None
    if local_source is not None:
        if not local_source.is_file():
            return refuse("rejected_missing_source_file", [f"Local source file does not exist: {local_source}"])
        if local_source.stat().st_size > MAX_SOURCE_BYTES:
            return refuse("rejected_missing_source_file", [f"The source is larger than {MAX_SOURCE_BYTES // 1_000_000} MB."])
        source = local_source
    elif fetch_live:
        source, details = _fetch_source(url, scratch)
        if source is None:
            return refuse("blocked_archive_failed", [details["error"]])
    elif apply_changes:
        return refuse("rejected_no_archived_bytes", ["Cannot --apply without archived source bytes (pass --local-source or --fetch-live)."])
    else:
        needs_person.append("The source was not opened in this run, so the passage has not been compared with it.")

    flags = screen_milestone_submission(
        milestone_code=code,
        date=date_str,
        evidence=evidence,
        notes=notes,
        m6_scope=m6_scope,
        regulatory_pathway=reg_path or ("national_standard" if code == "M3" else ""),
        caveats=[caveat] if caveat else [],
        country_register_meaning=country["register"]["date_meaning"] if country else "",
        archived_file=source,
        date_precision=prec,
        product=product,
        country=country,
        source_url=url,
        vaccine_role=vaccine_event,
        who_first_year=who_first,
        who_data_through=who_through,
    )
    needs_person += [f["message"] for f in flags if f["severity"] == "review"]
    problems = [f"The date {date_str} is in the future. A planned event is not a milestone."] if first_day > today else []
    problems += [f["message"] for f in flags if f["severity"] == "fail"]
    if problems:
        return refuse("rejected_adversarial_screen", problems + ([event_problem] if event_problem else []), flags)
    if event_problem:
        return refuse("needs_vaccine_event", [event_problem], flags)

    # ---- write it to the curated files
    stem = re.sub(r"[^a-z0-9_]+", "_", f"intake_{pid}_{iso or 'global'}_{code}_{today}".lower()).strip("_")
    archive_dir = repo_root / "sources" / "web" / today.isoformat()
    source_id, number = stem, 1
    while any(archive_dir.glob(f"{source_id}.*")):
        number += 1
        source_id = f"{stem}_{number}"
    archived_rel = sha256_hex = ""
    if apply_changes:
        dest = archive_dir / f"{source_id}{source.suffix.lower() or '.html'}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        archived_rel = dest.relative_to(repo_root).as_posix()
        details["retrieved_at_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sha256_hex = _append_manifest(repo_root / "sources" / "manifest.csv", archived_rel, dest, url, today.isoformat(), details)

        curated = data / "reference" if modality == "vaccine" else slice_dir / "reference"
        overrides = data / "overrides" / "vaccines_milestones.csv" if modality == "vaccine" else curated / "extra_milestones.csv"
        caveats = curated / ("milestone_caveats.csv" if modality == "vaccine" else "extra_caveats.csv")
        scopes = data / "reference" / "submitted_scopes.csv"
        _upsert_csv_row(data / "sources.csv" if modality == "vaccine" else curated / "extra_sources.csv", ("source_id",), {
            "source_id": source_id,
            "publisher": _one_line(submission.get("publisher"))[:MAX_TEXT] or "Primary public source",
            "title": _one_line(submission.get("source_title"))[:MAX_TEXT] or f"{name}, {place}, {code}",
            "url": url,
            "retrieved_on": today.isoformat(),
            "access_method": "intake_agent_archive",
            "archived_copy": archived_rel,
        }, SOURCE_FIELDS)
        row = {
            "product_id": pid, "iso3": iso, "milestone_code": code, "date": date_str, "date_precision": prec, "status": "found",
            "source_id": source_id, "evidence": evidence, "confidence": confidence,
            "notes": notes or f"Submitted through the evidence form on {today}.",
        }
        if vaccine_event:
            named = pid in named_products(evidence)[0]
            _upsert_csv_row(data / "reference" / "m6_events.csv", ("product_id", "iso3"), {
                **row, "event": vaccine_event, "brand_basis": "Named in the passage" if named else "Not named exactly in the passage",
            })
            _drop_cell(overrides, pid, iso, code)  # an override would win over the event
        else:
            _upsert_csv_row(overrides, CELL, {**row, "override_kind": "curated_intake", "decision_id": ""}, MILESTONE_FIELDS)
        _drop_cell(caveats, pid, iso, code)  # they describe the date that is being replaced
        if caveat:
            reason = notes or f"The submitter marked this date as {caveat}."
            _upsert_csv_row(caveats, (*CELL, "caveat"), {"product_id": pid, "iso3": iso, "milestone_code": code, "caveat": caveat, "reason": reason}, CAVEAT_FIELDS)
        _drop_cell(scopes, pid, iso, code)
        if m6_scope or reg_path:
            _upsert_csv_row(scopes, CELL, {"product_id": pid, "iso3": iso, "milestone_code": code, "source_id": source_id,
                                           "m6_scope": m6_scope, "regulatory_pathway": reg_path}, SCOPE_FIELDS)

    tier = 2 if needs_person else 1
    return {
        "accepted": True,
        "autonomy_tier": tier,
        "status": "validated_dry_run" if not apply_changes else "applied_conflict_tier2" if is_conflict else f"applied_tier{tier}",
        "primary_source_conflict": is_conflict,
        "modality": modality,
        "target": {"product_id": pid, "iso3": iso, "milestone_code": code, "date": date_str, "date_precision": prec},
        "vaccine_event": vaccine_event,
        "source_id": source_id,
        "archived_copy": archived_rel,
        "sha256": sha256_hex,
        "errors": [],
        "flags": flags,
        "needs_person": needs_person,
        "applied": apply_changes,
    }


def _quoted(text: str) -> str:
    """Submitted text as a code block, so that nothing in it becomes a link, a mention or formatting."""
    fence = "`" * max(3, 1 + max(map(len, re.findall(r"`+", text)), default=0))
    return f"{fence}text\n{text}\n{fence}"


def intake_summary(submission: dict[str, str], result: dict[str, Any]) -> str:
    """Markdown for the page of the check: what was sent, what was found, and what to answer."""
    labels = {"product_id": "Product", "iso3": "Country", "milestone_code": "Milestone", "date": "Date", "m6_scope": "Rollout",
              "vaccine_event": "What happened", "regulatory_pathway": "Pathway", "caveat": "Caveat", "source_url": "Source",
              "publisher": "Publisher", "source_title": "Title", "evidence": "Passage", "notes": "Notes"}
    sent = {name: _one_line(submission.get(field))[:MAX_TEXT] for field, name in labels.items()}
    problems, to_check = result["errors"], result["needs_person"]
    if problems:
        heading = "Not accepted"
        reply = ["It could not be accepted yet:", "", *(f"- {p}" for p in problems), "",
                 "Please edit the issue above, and we will check it again."]
    elif to_check:
        heading = "Accepted for review: a person must check it"
        reply = ["We found nothing wrong with it, and a maintainer will now check it by hand before it can enter the Atlas."]
    else:
        heading = "Accepted for review: the passage was found in the source"
        reply = ["The passage was found in the source, and the date now waits for a maintainer's approval."]
    lines = [f"## {heading}", ""]
    if problems:
        lines += ["What is wrong:", "", *(f"- {p}" for p in problems), ""]
    if to_check:
        lines += ["What a person must check:", "", *(f"- [ ] {p}" for p in to_check), ""]
    if not problems and not to_check:
        lines += ["The passage names the product, the country and the date. Read it once more before you merge: only a person can tell "
                  "whether it proves this milestone.", ""]
    lines += ["### What was submitted", "", _quoted("\n".join(f"{name}: {text}" for name, text in sent.items() if text)), "",
              "### Reply for the submitter", "", _quoted("\n".join(["Thank you for this submission.", *reply])), ""]
    return "\n".join(lines)
