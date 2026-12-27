"""Public "Submit Primary Evidence" Intake Agent (`python3 -m atlas intake`).

Parses structured submissions from either:
  1. GitHub Issue Form markdown (`.github/ISSUE_TEMPLATE/submit_primary_evidence.yml`), or
  2. JSON payloads (`--json`).

Workflow:
  - Validates entity IDs (`product_id`, `iso3`, `milestone_code`) and date precision
  - Checks whether the target cell is currently `not_found` (Tier 1) or already `found` (Tier 2 conflict)
  - Archives primary source bytes (via `--local-source` or polite TLS-strict HTTP fetch; never bypasses bot gates)
  - Runs immediate 4-gate pre-flight Adversarial Trap Screening (quote fidelity, renewal trap, ceremony trap, bound honesty)
  - If `--apply` is passed and pre-flight passes, writes ONLY to declarative override/reference/source/manifest
    files (never hand-editing generated CSVs), ready for `python3 -m atlas build && atlas check && atlas verify`.
"""
from __future__ import annotations

import csv
import datetime as dt
import ipaddress
import json
import mimetypes
import pathlib
import re
import shutil
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from atlas import REPO
from atlas.build import sha256_file
from atlas.vaccines import read_csv, write_csv
from atlas.verifier import screen_milestone_submission
from atlas.watcher import BOT_GATE_MARKERS, USER_AGENT

DATE_RE = {
    "day": re.compile(r"^\d{4}-\d{2}-\d{2}$"),
    "month": re.compile(r"^\d{4}-\d{2}$"),
    "year": re.compile(r"^\d{4}$"),
}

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
    for k in ("product_id", "iso3", "milestone_code", "date_precision", "m6_scope", "regulatory_pathway", "caveat", "confidence"):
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


def _fetch_to_archive(url: str, dest_base: pathlib.Path) -> tuple[pathlib.Path | None, str]:
    try:
        _validate_public_https_url(url)
    except ValueError as exc:
        return None, f"URL rejected by SSRF guard: {exc}"
    ctx = ssl.create_default_context()
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ctx),
        _SafeHttpsRedirectHandler(max_redirects=5),
    )
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    try:
        with opener.open(req, timeout=25) as resp:
            raw = resp.read(25_000_000)
            sample = raw[:32_000].decode("utf-8", errors="ignore").lower()
            if any(m in sample for m in BOT_GATE_MARKERS):
                return None, "Blocked by CAPTCHA or bot verification gate; cannot archive automatically."
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            ext = mimetypes.guess_extension(ctype) or ".html"
            if ext == ".htm":
                ext = ".html"
            out = dest_base.with_suffix(ext)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(raw)
            return out, "ok"
    except urllib.error.HTTPError as exc:
        return None, f"HTTP {exc.code}: {exc.reason}"
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _append_manifest(manifest_path: pathlib.Path, rel_path: str, file_path: pathlib.Path, url: str, today: str) -> str:
    digest = sha256_file(file_path)
    size = file_path.stat().st_size
    rows = read_csv(manifest_path) if manifest_path.is_file() else []
    fields = list(rows[0]) if rows else ["path", "bytes", "sha256", "url", "retrieved_on"]
    existing = {r["path"] for r in rows}
    if rel_path not in existing:
        row = {f: "" for f in fields}
        row.update({"path": rel_path, "bytes": str(size), "sha256": digest})
        if "url" in row:
            row["url"] = url
        if "retrieved_on" in row:
            row["retrieved_on"] = today
        rows.append(row)
        write_csv(manifest_path, fields, rows)
    return digest


def _upsert_csv_row(path: pathlib.Path, key_cols: tuple[str, ...], new_row: dict[str, str]) -> None:
    rows = read_csv(path)
    fields = list(rows[0]) if rows else list(new_row)
    target_key = tuple(new_row.get(c, "") for c in key_cols)
    replaced = False
    for idx, r in enumerate(rows):
        if tuple(r.get(c, "") for c in key_cols) == target_key:
            merged = {f: new_row.get(f, r.get(f, "")) for f in fields}
            rows[idx] = merged
            replaced = True
            break
    if not replaced:
        rows.append({f: new_row.get(f, "") for f in fields})
    write_csv(path, fields, rows)


def process_intake(
    submission: dict[str, str],
    *,
    local_source: pathlib.Path | None = None,
    apply_changes: bool = False,
    fetch_live: bool = False,
    repo_root: pathlib.Path = REPO,
) -> dict[str, Any]:
    products_doc = json.loads((repo_root / "registry" / "products.json").read_text(encoding="utf-8"))
    countries_doc = json.loads((repo_root / "registry" / "countries.json").read_text(encoding="utf-8"))
    prod_map = {p["product_id"]: p for p in products_doc["products"]}
    ctry_map = {c["iso3"]: c for c in countries_doc["countries"]}

    pid = (submission.get("product_id") or "").strip()
    code = (submission.get("milestone_code") or "").strip().upper()
    iso = "" if code in ("M1", "M2") else (submission.get("iso3") or "").strip().upper()
    date_str = (submission.get("date") or "").strip()
    prec = (submission.get("date_precision") or "").strip().lower()
    url = (submission.get("source_url") or "").strip()
    publisher = (submission.get("publisher") or "").strip() or "Primary public source"
    title = (submission.get("source_title") or "").strip() or f"{pid} {iso or 'global'} {code} evidence"
    evidence = (submission.get("evidence") or "").strip()
    m6_scope = (submission.get("m6_scope") or "").strip()
    reg_path = (submission.get("regulatory_pathway") or "").strip()
    caveat = (submission.get("caveat") or "").strip()
    notes = (submission.get("notes") or "").strip()
    confidence = (submission.get("confidence") or "medium").strip().lower()

    if not prec:
        for p_cand, rx in DATE_RE.items():
            if rx.match(date_str):
                prec = p_cand
                break

    errors: list[str] = []
    if pid not in prod_map:
        errors.append(f"Unknown product_id: {pid!r}")
    if code not in ("M1", "M2", "M3", "M4", "M5", "M6"):
        errors.append(f"Invalid milestone_code: {code!r}")
    if code not in ("M1", "M2") and iso not in ctry_map:
        errors.append(f"Unknown or missing country iso3 for {code}: {iso!r}")
    if prec not in DATE_RE or not DATE_RE[prec].match(date_str):
        errors.append(f"Date {date_str!r} does not match precision {prec!r} (expected YYYY, YYYY-MM, or YYYY-MM-DD).")
    if not url or not re.match(r"^https://", url, flags=re.I):
        errors.append("Primary source URL must start with https://.")
    else:
        parsed_u = urllib.parse.urlparse(url)
        host_u = (parsed_u.hostname or "").strip().lower().rstrip(".")
        if not host_u or host_u == "localhost" or host_u.endswith((".localhost", ".local", ".internal")):
            errors.append(f"Disallowed non-public source URL hostname: {host_u!r}")
        else:
            try:
                lit_ip = ipaddress.ip_address(host_u)
                if not lit_ip.is_global or lit_ip.is_private or lit_ip.is_loopback or lit_ip.is_link_local:
                    errors.append(f"Disallowed private/internal IP address in source URL: {lit_ip}")
            except ValueError:
                pass
    if caveat and caveat not in ("upper_bound", "exclude"):
        errors.append(f"Invalid caveat {caveat!r}; must be '', 'upper_bound', or 'exclude'.")
    if confidence not in ("high", "medium", "low"):
        errors.append(f"Invalid confidence {confidence!r}.")

    if errors:
        return {
            "accepted": False,
            "autonomy_tier": 2,
            "status": "rejected_validation",
            "errors": errors,
            "flags": [],
            "applied": False,
        }

    modality = prod_map[pid]["modality"]
    cur_ms_rows = read_csv(repo_root / "data" / "unified" / "milestones.csv")
    cur_cell = next(
        (r for r in cur_ms_rows if r["product_id"] == pid and r["iso3"] == iso and r["milestone_code"] == code),
        None,
    )
    is_conflict = bool(cur_cell and cur_cell["status"] == "found")

    today = dt.date.today().isoformat()
    safe_tag = re.sub(r"[^a-z0-9_]+", "_", f"intake_{pid}_{iso or 'global'}_{code}_{today}".lower()).strip("_")
    archive_dir = repo_root / "sources" / "web" / today

    staged_file: pathlib.Path | None = None
    if local_source is not None:
        if not local_source.is_file():
            return {
                "accepted": False,
                "autonomy_tier": 2,
                "status": "rejected_missing_source_file",
                "errors": [f"Local source file does not exist: {local_source}"],
                "flags": [],
                "applied": False,
            }
        staged_file = local_source
    elif fetch_live:
        fetched, fetch_msg = _fetch_to_archive(url, archive_dir / safe_tag)
        if fetched is None:
            return {
                "accepted": False,
                "autonomy_tier": 2,
                "status": "blocked_archive_failed",
                "errors": [fetch_msg],
                "flags": [],
                "applied": False,
            }
        staged_file = fetched

    reg_meaning = ctry_map[iso]["register"]["date_meaning"] if iso else ""
    flags = screen_milestone_submission(
        milestone_code=code,
        date=date_str,
        evidence=evidence,
        notes=notes,
        m6_scope=m6_scope,
        regulatory_pathway=reg_path or ("national_standard" if code == "M3" else ""),
        caveats=[caveat] if caveat else [],
        country_register_meaning=reg_meaning,
        archived_file=staged_file,
    )
    if flags:
        return {
            "accepted": False,
            "autonomy_tier": 2,
            "status": "rejected_adversarial_screen",
            "errors": [f["message"] for f in flags],
            "flags": flags,
            "applied": False,
        }

    tier = 2 if is_conflict else 1
    applied = False
    archived_rel = ""
    sha256_hex = ""

    if apply_changes:
        if staged_file is None:
            return {
                "accepted": False,
                "autonomy_tier": 2,
                "status": "rejected_no_archived_bytes",
                "errors": ["Cannot --apply without archived source bytes (pass --local-source or --fetch-live)."],
                "flags": [],
                "applied": False,
            }
        dest = archive_dir / f"{safe_tag}{staged_file.suffix or '.html'}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        if staged_file.resolve() != dest.resolve():
            shutil.copy2(staged_file, dest)
        archived_rel = dest.relative_to(repo_root).as_posix()
        sha256_hex = _append_manifest(repo_root / "sources" / "manifest.csv", archived_rel, dest, url, today)

        src_csv_by_modality = {
            "vaccine": repo_root / "data" / "sources.csv",
            "medicine": repo_root / "data" / "medicines" / "sources.csv",
            "diagnostic": repo_root / "data" / "diagnostics" / "sources.csv",
            "biologic": repo_root / "data" / "biologics" / "sources.csv",
        }
        src_csv = src_csv_by_modality[modality]
        _upsert_csv_row(
            src_csv,
            ("source_id",),
            {
                "source_id": safe_tag,
                "publisher": publisher,
                "title": title,
                "url": url,
                "retrieved_on": today,
                "access_method": "intake_agent_archive",
                "archived_copy": archived_rel,
            },
        )

        if modality == "vaccine":
            override_path = repo_root / "data" / "overrides" / "vaccines_milestones.csv"
            cav_path = repo_root / "data" / "reference" / "milestone_caveats.csv"
        elif modality == "medicine":
            override_path = repo_root / "data" / "medicines" / "reference" / "extra_milestones.csv"
            cav_path = repo_root / "data" / "medicines" / "reference" / "extra_caveats.csv"
        elif modality == "diagnostic":
            override_path = repo_root / "data" / "diagnostics" / "reference" / "extra_milestones.csv"
            cav_path = repo_root / "data" / "diagnostics" / "reference" / "extra_caveats.csv"
        else:
            override_path = repo_root / "data" / "biologics" / "reference" / "extra_milestones.csv"
            cav_path = repo_root / "data" / "biologics" / "reference" / "extra_caveats.csv"

        override_path.parent.mkdir(parents=True, exist_ok=True)
        if not override_path.exists():
            write_csv(
                override_path,
                ["product_id", "iso3", "milestone_code", "date", "date_precision", "status", "source_id", "evidence", "confidence", "notes", "override_kind", "decision_id"],
                [],
            )
        _upsert_csv_row(
            override_path,
            ("product_id", "iso3", "milestone_code"),
            {
                "product_id": pid,
                "iso3": iso,
                "milestone_code": code,
                "date": date_str,
                "date_precision": prec,
                "status": "found",
                "source_id": safe_tag,
                "evidence": evidence,
                "confidence": confidence,
                "notes": notes or f"Intake verified on {today} ({reg_path or m6_scope or 'primary source'}).",
                "override_kind": "curated_intake",
                "decision_id": "",
            },
        )
        if caveat:
            cav_path.parent.mkdir(parents=True, exist_ok=True)
            if not cav_path.exists():
                write_csv(
                    cav_path,
                    ["product_id", "iso3", "milestone_code", "caveat", "segments", "reason"],
                    [],
                )
            _upsert_csv_row(
                cav_path,
                ("product_id", "iso3", "milestone_code", "caveat"),
                {
                    "product_id": pid,
                    "iso3": iso,
                    "milestone_code": code,
                    "caveat": caveat,
                    "segments": "",
                    "reason": notes or f"Submitter/intake flagged {caveat}.",
                },
            )
        applied = True

    return {
        "accepted": True,
        "autonomy_tier": tier,
        "status": "applied_conflict_tier2" if (applied and is_conflict) else "applied_tier1" if applied else "validated_dry_run",
        "primary_source_conflict": is_conflict,
        "modality": modality,
        "target": {"product_id": pid, "iso3": iso, "milestone_code": code, "date": date_str, "date_precision": prec},
        "source_id": safe_tag,
        "archived_copy": archived_rel,
        "sha256": sha256_hex,
        "errors": [],
        "flags": [],
        "applied": applied,
    }
