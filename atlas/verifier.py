"""Independent 5-Gate Adversarial Verifier & Tiered Autonomy Engine (`python3 -m atlas verify`).

Enforces the Epistemic Constitution (METHODOLOGY.md, DECISIONS.jsonl, AGENTS.md §6)
on every data PR and autonomous agent run:
  1. Quote Fidelity & Byte Provenance (SHA-256 + verbatim substring check in text archives)
  2. Renewal-vs-First-Registration Trap (M3 register forensics + renewal vocabulary)
  3. Ceremony-vs-Rollout & m6_scope Trap (M6 future/pledge screen + scope alignment)
  4. Bound Honesty (upper_bound / exclude caveat enforcement on bounded phrasing/pathways)
  5. Median Regression & Historical Overwrite Guard (collateral shift detection)

Classifies changes under DEC-2026-12-22-05:
  - Tier 0: Only new raw snapshots of the bulk feeds in TIER0_SNAPSHOT_PREFIXES (plus the source
    manifest), with 0 errors, 0 historical overwrites, 0 flags -> auto-merge
  - Tier 1: Curated not_found -> found additions with archived verbatim quotes -> weekly 1-click batch
    or any other change to data and compiled data files
  - Tier 2: Governance/registry/code changes, any path not listed below, edits to archived sources,
    historical overwrites, conflicts, or verifier flags -> human PR + ADR
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import pathlib
import re
import subprocess
import urllib.request
from typing import Any

from atlas import REPO
from atlas.build import sha256_file
from atlas.vaccines import read_csv

RENEWAL_RE = re.compile(
    r"\b(?:renew(?:al|ed|ing)?|re-?registr(?:ation|ated)|re-?issued|"
    r"valid\s+until|expir(?:y|es|ed)|current\s+(?:licence|license)?\s*cycle|"
    r"retention\s+date|variation\s+approved)\b",
    re.I,
)
CEREMONY_FUTURE_RE = re.compile(
    r"\b(?:plans?\s+to|will\s+(?:launch|introduce|roll\s*out|begin)|"
    r"scheduled\s+(?:for|to)|expected\s+to|pledged\s+to|intends?\s+to|"
    r"announced\s+(?:plans|a\s+plan)|ceremonial\s+launch\s+only|"
    r"target(?:ed)?\s+(?:for|date)|upcoming\s+(?:launch|rollout))\b",
    re.I,
)
PILOT_RE = re.compile(r"\b(?:pilot|early[- ]adopter|sub[- ]?national|demonstration\s+project|phased\s+pilot)\b", re.I)
POLICY_RE = re.compile(r"\b(?:policy\s+adopted|treatment\s+policy|national\s+guidelines?\s+(?:adopted|updated))\b", re.I)
UPPER_BOUND_HINT_RE = re.compile(
    r"\b(?:by\s+20\d\d|as\s+of\s+20\d\d|already\s+(?:in\s+use|rolled\s+out|registered|introduced)|"
    r"at\s+least\s+since|prior\s+to\s+20\d\d|no\s+later\s+than|who\s+crp|"
    r"collaborative\s+registration|allocation\s+year|iedea)\b",
    re.I,
)
TEXT_EXTENSIONS = {".html", ".htm", ".txt", ".xml", ".md"}

TIER2_PATH_PREFIXES = (
    "METHODOLOGY.md",
    "DECISIONS.jsonl",
    "AGENTS.md",
    "ROADMAP.md",
    "schemas/",
    "registry/products.json",
    "registry/countries.json",
    "atlas/",
    "scripts/",
    ".github/",
)
# The only paths that may auto-merge. Keep in step with the tier 0 feeds in registry/watchers.json.
TIER0_SNAPSHOT_PREFIXES = (
    "sources/who_pq/",
    "sources/who_intro/",
    "sources/unicef_gavi/",
    "sources/unicef_prices/",
    "sources/medicines/",
    "sources/context/",
    "sources/diagnostics/",
    "sources/registers/BRA/",
)
SOURCE_MANIFEST = "sources/manifest.csv"
# Data a human must see. CI rebuilds the generated files before checking them, so an edit to a
# committed copy (for example dist/atlas_bundle.json, which the website serves) is not caught there.
TIER1_PATH_PREFIXES = (
    "sources/",
    "data/",
    "reports/",
    "dist/csv/",
    "dist/jsonl/",
    "dist/parquet/",
    "dist/atlas.sqlite",
    "dist/atlas.duckdb",
    "dist/atlas_bundle.json",
    "dist/croissant.json",
    "dist/datapackage.json",
    "dist/openapi.json",
    "dist/release_manifest.json",
    "dist/llms.txt",
    "dist/llms-full.txt",
)
CURATED_PATH_PREFIXES = (
    "data/overrides/",
    "data/reference/",
    "data/medicines/reference/",
)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _strip_html(text: str) -> str:
    # Remove script/style blocks and HTML tags for resilient verbatim quote matching
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text, flags=re.I | re.S)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return _norm_ws(cleaned)


def _read_csv_from_git_head(rel_path: str, repo_root: pathlib.Path) -> list[dict[str, str]]:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "show", f"HEAD:{rel_path}"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return []
    return list(csv.DictReader(io.StringIO(proc.stdout)))


def _detect_changes(repo_root: pathlib.Path, base_ref: str | None = None) -> list[tuple[str, str]] | None:
    """Return (git status, path) pairs, or None when git cannot say what changed."""
    git = ["git", "-C", str(repo_root)]
    if base_ref:
        cmd = [*git, "diff", "--name-status", "--no-renames", f"{base_ref}...HEAD"]
    else:
        cmd = [*git, "status", "--porcelain", "--no-renames", "--untracked-files=all"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        return None
    changes = set()
    for ln in proc.stdout.splitlines():
        if base_ref:
            status, _, path = ln.partition("\t")
        else:
            status, path = ln[:2].strip(), ln[3:]
        if path.strip():
            changes.add((status, path.strip()))
    return sorted(changes, key=lambda c: c[1])


def _is_tier0_path(path: str) -> bool:
    return path == SOURCE_MANIFEST or path.startswith(TIER0_SNAPSHOT_PREFIXES)


def _needs_tier2(path: str) -> bool:
    """Known high-risk paths, plus anything not explicitly listed as data."""
    return path.startswith(TIER2_PATH_PREFIXES) or not path.startswith(TIER1_PATH_PREFIXES)


def screen_milestone_submission(
    *,
    milestone_code: str,
    date: str,
    evidence: str,
    notes: str = "",
    m6_scope: str = "",
    regulatory_pathway: str = "",
    caveats: list[str] | None = None,
    country_register_meaning: str = "",
    archived_file: pathlib.Path | None = None,
) -> list[dict[str, str]]:
    """Shared deterministic trap screener used by both `atlas verify` and `atlas intake`."""
    flags: list[dict[str, str]] = []
    cav_set = set(caveats or [])
    code = milestone_code.upper()
    ev = (evidence or "").strip()
    nt = (notes or "").strip()
    combined = f"{ev} {nt}".strip()

    # Gate 1: Quote Fidelity
    if len(ev) < 12:
        flags.append({
            "gate": "quote_fidelity",
            "severity": "fail",
            "code": "evidence_too_short",
            "message": f"Verbatim evidence quote is missing or too short ({len(ev)} chars; minimum 12).",
        })
    elif archived_file is not None and archived_file.is_file():
        ext = archived_file.suffix.lower()
        if ext in TEXT_EXTENSIONS:
            # Support multi-page archived HTML registers anchored at *_start00000.html
            page_m = re.match(r"^(.+_start)\d+(\.[^.]+)$", archived_file.name)
            search_files = (
                sorted(archived_file.parent.glob(f"{page_m.group(1)}*{page_m.group(2)}"))
                if page_m
                else [archived_file]
            )
            needle = _norm_ws(ev.strip("\"'“”"))
            # Allow multi-part quotes separated by '...' or ' | '
            parts = [p.strip() for p in re.split(r"\.\.\.|…|\s\|\s", needle) if len(p.strip()) >= 10]
            if not parts:
                parts = [needle]
            missing_parts = list(parts)
            for sf in search_files:
                raw = sf.read_text(encoding="utf-8", errors="replace")
                haystack_raw = _norm_ws(raw)
                haystack_txt = _strip_html(raw) if ext in (".html", ".htm", ".xml") else haystack_raw
                missing_parts = [p for p in missing_parts if p not in haystack_raw and p not in haystack_txt]
                if not missing_parts:
                    break
            if missing_parts:
                flags.append({
                    "gate": "quote_fidelity",
                    "severity": "fail",
                    "code": "quote_not_in_archive",
                    "message": f"Verbatim evidence fragment not found in archived file {archived_file.name}: {missing_parts[0][:90]!r}",
                })

    # Gate 2: Renewal-vs-First-Registration Trap (M3)
    if code == "M3":
        if RENEWAL_RE.search(ev) and "exclude" not in cav_set:
            flags.append({
                "gate": "renewal_trap",
                "severity": "fail",
                "code": "renewal_date_trap",
                "message": "M3 evidence mentions renewal/expiry/re-registration/variation; renewals must NEVER be written as M3.",
            })
        if (
            country_register_meaning in ("renewal_or_unknown", "latest_grant_or_renewal")
            and regulatory_pathway == "national_standard"
            and "upper_bound" not in cav_set
            and "exclude" not in cav_set
            and re.search(r"\b(greenbook|register)\b", combined, re.I)
            and not re.search(r"\b(initial|first\s+registr|first\s+grant|press\s+release|gazette)\b", combined, re.I)
        ):
            flags.append({
                "gate": "renewal_trap",
                "severity": "fail",
                "code": "register_renewal_semantics",
                "message": (
                    f"Country register has date_meaning={country_register_meaning!r}; "
                    "cannot record clean national_standard M3 from that register without initial-grant corroboration or caveat."
                ),
            })

    # Gate 3: Ceremony-vs-Rollout & m6_scope Trap (M6)
    if code == "M6":
        if CEREMONY_FUTURE_RE.search(ev):
            flags.append({
                "gate": "ceremony_rollout_trap",
                "severity": "fail",
                "code": "ceremony_or_future_pledge_trap",
                "message": "M6 evidence describes a planned, announced, or ceremonial event rather than actual vaccination/patient start.",
            })
        if m6_scope not in ("national_programme", "ministry_pilot", "policy_adoption", "clinic_network_sample"):
            flags.append({
                "gate": "ceremony_rollout_trap",
                "severity": "fail",
                "code": "missing_or_invalid_m6_scope",
                "message": f"M6 milestone requires explicit m6_scope (got {m6_scope!r}).",
            })
        elif m6_scope == "national_programme":
            if PILOT_RE.search(ev) and not re.search(r"\bnational\s+(?:rollout|programme|introduction|scale[- ]up)\b", ev, re.I):
                flags.append({
                    "gate": "ceremony_rollout_trap",
                    "severity": "fail",
                    "code": "m6_scope_pilot_mismatch",
                    "message": "M6 evidence describes a pilot/early-adopter site but is tagged national_programme (use ministry_pilot).",
                })
            if POLICY_RE.search(ev) and not re.search(r"\b(patients?\s+started|doses?\s+administered|launched|rolled\s+out)\b", ev, re.I):
                flags.append({
                    "gate": "ceremony_rollout_trap",
                    "severity": "fail",
                    "code": "m6_scope_policy_mismatch",
                    "message": "M6 evidence describes policy/guideline adoption but is tagged national_programme (use policy_adoption).",
                })

    # Gate 4: Bound Honesty
    needs_upper_bound = (
        regulatory_pathway == "who_crp"
        or m6_scope == "clinic_network_sample"
        or bool(UPPER_BOUND_HINT_RE.search(ev))
    )
    if needs_upper_bound and "upper_bound" not in cav_set and "exclude" not in cav_set:
        flags.append({
            "gate": "bound_honesty",
            "severity": "fail",
            "code": "missing_upper_bound_caveat",
            "message": (
                "Milestone phrasing/pathway indicates an upper bound (e.g. 'by YYYY', 'as of', WHO CRP, "
                "allocation year, or clinic sample) but no upper_bound caveat is attached."
            ),
        })

    return flags


def _optional_llm_review(summary_payload: dict[str, Any], repo_root: pathlib.Path) -> dict[str, Any]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return {"status": "skipped_no_api_key", "provider": None, "verdict": None, "notes": []}

    methodology = (repo_root / "METHODOLOGY.md").read_text(encoding="utf-8")[:10_000]
    prompt = (
        "You are an independent Adversarial Verifier auditing a data PR to Access Lag Atlas. "
        "Review ONLY against METHODOLOGY.md rules: renewal traps, ceremony traps, quote fidelity, "
        "bound honesty, and median regressions. Respond with strict JSON: "
        '{"verdict":"APPROVE"|"REQUEST_CHANGES"|"ESCALATE_TIER2","notes":["..."]}.\n\n'
        f"METHODOLOGY EXCERPT:\n{methodology}\n\n"
        f"DIFF SUMMARY:\n{json.dumps(summary_payload, indent=2)[:12_000]}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            txt = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(txt)
            return {
                "status": "completed",
                "provider": "gemini-2.5-flash",
                "verdict": parsed.get("verdict"),
                "notes": parsed.get("notes", []),
            }
    except Exception as exc:
        return {"status": "error", "provider": "gemini-2.5-flash", "verdict": None, "notes": [str(exc)]}


def run_verify(
    *,
    baseline_dir: pathlib.Path | None = None,
    base_ref: str | None = None,
    changed_files: list[str] | None = None,
    enable_llm: bool = False,
    markdown: bool = False,
    report_path: pathlib.Path | None = None,
    repo_root: pathlib.Path = REPO,
) -> dict[str, Any]:
    unified = repo_root / "data" / "unified"
    cur_ms = read_csv(unified / "milestones.csv")
    cur_src = {r["source_id"]: r for r in read_csv(unified / "sources.csv")}
    cur_cav = read_csv(unified / "caveats.csv")
    cur_find = read_csv(unified / "findings.csv")

    if baseline_dir:
        base_ms = read_csv(baseline_dir / "milestones.csv")
        base_find = read_csv(baseline_dir / "findings.csv")
    else:
        base_ms = _read_csv_from_git_head("data/unified/milestones.csv", repo_root)
        base_find = _read_csv_from_git_head("data/unified/findings.csv", repo_root)

    countries_doc = json.loads((repo_root / "registry" / "countries.json").read_text(encoding="utf-8"))
    reg_meaning = {c["iso3"]: c["register"]["date_meaning"] for c in countries_doc["countries"]}

    manifest: dict[str, str] = {}
    m_path = repo_root / "sources" / "manifest.csv"
    if m_path.is_file():
        for r in read_csv(m_path):
            if r.get("path") and r.get("sha256"):
                manifest[r["path"]] = r["sha256"]

    cav_by_key: dict[tuple[str, str, str], list[str]] = {}
    for cv in cur_cav:
        cav_by_key.setdefault((cv["product_id"], cv["iso3"], cv["milestone_code"]), []).append(cv["caveat"])

    key_fn = lambda r: (r["modality"], r["product_id"], r["iso3"], r["milestone_code"])
    base_map = {key_fn(r): r for r in base_ms}
    cur_map = {key_fn(r): r for r in cur_ms}

    newly_found: list[dict[str, Any]] = []
    historical_overwrites: list[dict[str, Any]] = []
    other_changes: list[dict[str, Any]] = []
    gate_flags: list[dict[str, Any]] = []
    touched_modalities: set[str] = set()
    touched_products: set[str] = set()
    touched_countries: set[str] = set()

    for k, cur in cur_map.items():
        old = base_map.get(k)
        if old is not None and (
            old["status"] == cur["status"]
            and old["date"] == cur["date"]
            and old["date_precision"] == cur["date_precision"]
            and old["evidence"] == cur["evidence"]
            and old["m6_scope"] == cur["m6_scope"]
            and old["regulatory_pathway"] == cur["regulatory_pathway"]
        ):
            continue

        mod, pid, iso, code = k
        touched_modalities.add(mod)
        touched_products.add(pid)
        if iso:
            touched_countries.add(iso)

        old_status = old["status"] if old else ""
        old_date = old["date"] if old else ""
        change_rec = {
            "modality": mod,
            "product_id": pid,
            "iso3": iso,
            "milestone_code": code,
            "old_status": old_status,
            "old_date": old_date,
            "new_status": cur["status"],
            "new_date": cur["date"],
            "source_id": cur["source_id"],
            "m6_scope": cur["m6_scope"],
            "regulatory_pathway": cur["regulatory_pathway"],
        }

        if old_status != "found" and cur["status"] == "found":
            newly_found.append(change_rec)
        elif old_status == "found" and (cur["status"] != "found" or cur["date"] != old_date):
            historical_overwrites.append(change_rec)
        else:
            other_changes.append(change_rec)

        # Audit every newly found or modified found milestone through Gates 1-4
        if cur["status"] == "found":
            src = cur_src.get(cur["source_id"])
            archived_file: pathlib.Path | None = None
            if not src:
                gate_flags.append({
                    "key": list(k),
                    "gate": "quote_fidelity",
                    "severity": "fail",
                    "code": "missing_source_id",
                    "message": f"source_id {cur['source_id']!r} not found in sources.csv",
                })
            else:
                rel_copy = (src.get("archived_copy") or "").strip()
                if not rel_copy or rel_copy == "none yet":
                    gate_flags.append({
                        "key": list(k),
                        "gate": "quote_fidelity",
                        "severity": "fail",
                        "code": "unarchived_source",
                        "message": f"Source {cur['source_id']!r} has no archived raw bytes on disk.",
                    })
                else:
                    full = repo_root / rel_copy
                    if full.is_file():
                        archived_file = full
                        actual_sha = sha256_file(full)
                        if rel_copy not in manifest:
                            gate_flags.append({
                                "key": list(k),
                                "gate": "quote_fidelity",
                                "severity": "fail",
                                "code": "missing_manifest_hash",
                                "message": f"Archived file {rel_copy} is missing from sources/manifest.csv.",
                            })
                        elif manifest[rel_copy] != actual_sha:
                            gate_flags.append({
                                "key": list(k),
                                "gate": "quote_fidelity",
                                "severity": "fail",
                                "code": "sha256_mismatch",
                                "message": f"SHA-256 mismatch on {rel_copy}.",
                            })
                    elif not full.is_dir():
                        gate_flags.append({
                            "key": list(k),
                            "gate": "quote_fidelity",
                            "severity": "fail",
                            "code": "archived_copy_missing",
                            "message": f"Archived path {rel_copy} does not exist on disk.",
                        })

            sub_flags = screen_milestone_submission(
                milestone_code=code,
                date=cur["date"],
                evidence=cur["evidence"],
                notes=cur["notes"],
                m6_scope=cur["m6_scope"],
                regulatory_pathway=cur["regulatory_pathway"],
                caveats=cav_by_key.get((pid, iso, code), []),
                country_register_meaning=reg_meaning.get(iso, ""),
                archived_file=archived_file,
            )
            for fl in sub_flags:
                gate_flags.append({"key": list(k), **fl})

    # Gate 5: Median shift & collateral regression audit
    f_key = lambda r: (r["modality"], r["figure"], r["group"])
    bf_map = {f_key(r): r for r in base_find}
    cf_map = {f_key(r): r for r in cur_find}
    median_shifts: list[dict[str, Any]] = []
    collateral_shifts: list[dict[str, Any]] = []
    for fk, cf in cf_map.items():
        bf = bf_map.get(fk)
        if bf is None:
            continue
        if (bf["pairs"], bf["median_low_months"], bf["median_high_months"]) != (
            cf["pairs"],
            cf["median_low_months"],
            cf["median_high_months"],
        ):
            shift = {
                "modality": fk[0],
                "figure": fk[1],
                "group": fk[2],
                "old": f"n={bf['pairs']} {bf['median_low_months']}..{bf['median_high_months']}",
                "new": f"n={cf['pairs']} {cf['median_low_months']}..{cf['median_high_months']}",
            }
            median_shifts.append(shift)
            if touched_modalities and fk[0] not in touched_modalities:
                collateral_shifts.append(shift)
                gate_flags.append({
                    "key": list(fk),
                    "gate": "median_regression",
                    "severity": "fail",
                    "code": "collateral_modality_shift",
                    "message": f"Unexpected median shift in untouched modality {fk[0]}: {shift['old']} -> {shift['new']}",
                })

    # Inspect QC summary if present
    qc_summary_path = repo_root / "data" / "checks" / "atlas_qc_summary.json"
    qc_errors = 0
    if qc_summary_path.is_file():
        qc_doc = json.loads(qc_summary_path.read_text(encoding="utf-8"))
        qc_errors = int(qc_doc.get("totals", {}).get("error", 0))

    changes = None if changed_files is not None else _detect_changes(repo_root, base_ref=base_ref)
    files = changed_files if changed_files is not None else [path for _, path in changes or []]
    changes_unknown = changed_files is None and changes is None
    # sources/ is append-only: archived bytes may be added, never edited or removed
    edited_archives = [
        path
        for status, path in changes or []
        if path.startswith("sources/") and path != SOURCE_MANIFEST and status not in ("A", "??")
    ]
    tier2_files = [f for f in files if _needs_tier2(f)]
    tier1_files = [f for f in files if not _needs_tier2(f) and not _is_tier0_path(f)]
    curated_files = [f for f in files if any(f.startswith(p) for p in CURATED_PATH_PREFIXES)]

    fail_flags = [f for f in gate_flags if f["severity"] == "fail"]
    gates_status = {
        "quote_fidelity": "FAIL" if any(f["gate"] == "quote_fidelity" for f in fail_flags) else "PASS",
        "renewal_trap": "FAIL" if any(f["gate"] == "renewal_trap" for f in fail_flags) else "PASS",
        "ceremony_rollout_trap": "FAIL" if any(f["gate"] == "ceremony_rollout_trap" for f in fail_flags) else "PASS",
        "bound_honesty": "FAIL" if any(f["gate"] == "bound_honesty" for f in fail_flags) else "PASS",
        "median_regression": "FAIL" if any(f["gate"] == "median_regression" for f in fail_flags) else "PASS",
    }

    # Tiered Autonomy Classification (DEC-2026-12-22-05)
    reasons: list[str] = []
    if qc_errors > 0 or fail_flags:
        tier = 2
        verdict = "REQUEST_CHANGES"
        auto_merge = False
        merge_policy = "Blocked — fix QC errors and Adversarial Verifier failures before merge."
        if qc_errors > 0:
            reasons.append(f"atlas check reported {qc_errors} error(s).")
        if fail_flags:
            reasons.append(f"Adversarial Verifier raised {len(fail_flags)} constitutional violation(s).")
    elif tier2_files or historical_overwrites or edited_archives or changes_unknown:
        tier = 2
        verdict = "ESCALATE_TIER2"
        auto_merge = False
        merge_policy = "Tier 2 — Explicit human PR approval required (plus DECISIONS.jsonl ADR for methodology/conflict calls)."
        if tier2_files:
            reasons.append(f"Governance/schema/registry/code or unlisted files modified: {tier2_files[:5]}")
        if edited_archives:
            reasons.append(f"Archived source files edited or removed (sources/ is append-only): {edited_archives[:5]}")
        if changes_unknown:
            reasons.append("Git could not list the changed files, so the change cannot be classified.")
        if historical_overwrites:
            reasons.append(f"{len(historical_overwrites)} historical found milestone(s) modified or removed.")
    elif curated_files or newly_found or tier1_files:
        tier = 1
        verdict = "APPROVE_TIER1_BATCH"
        auto_merge = False
        merge_policy = "Tier 1 — Eligible for weekly 1-click human batch approval (Months 1–3), then 72h veto auto-merge."
        reasons.append(
            f"{len(newly_found)} newly found milestone(s) verified with archived bytes, verbatim quotes, and 0 historical regressions."
        )
        if tier1_files:
            reasons.append(f"Data files outside the auto-merge list modified: {tier1_files[:5]}")
    else:
        tier = 0
        verdict = "APPROVE_TIER0_AUTOMERGE"
        auto_merge = True
        merge_policy = "Tier 0 — Eligible for automatic merge (0 errors, 0 historical regressions, 0 adversarial flags)."
        reasons.append("Only new bulk feed snapshots (or no change), with zero schema/historical regressions.")

    llm_review = (
        _optional_llm_review(
            {
                "newly_found": newly_found,
                "historical_overwrites": historical_overwrites,
                "median_shifts": median_shifts,
                "gates_status": gates_status,
            },
            repo_root,
        )
        if enable_llm
        else {"status": "disabled", "provider": None, "verdict": None, "notes": []}
    )
    if llm_review.get("verdict") in ("REQUEST_CHANGES", "ESCALATE_TIER2"):
        tier = 2
        verdict = llm_review["verdict"]
        auto_merge = False
        reasons.append(f"Independent LLM verifier returned {llm_review['verdict']}.")
    elif auto_merge and llm_review["status"] in ("error", "completed") and llm_review.get("verdict") != "APPROVE":
        tier = 2
        verdict = "ESCALATE_TIER2"
        auto_merge = False
        reasons.append("Independent LLM verifier was enabled but did not return an approval.")
    if tier == 2 and verdict == "ESCALATE_TIER2":
        merge_policy = "Tier 2 — Explicit human PR approval required (plus DECISIONS.jsonl ADR for methodology/conflict calls)."

    report = {
        "verified_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "autonomy_tier": tier,
        "verdict": verdict,
        "auto_merge_eligible": auto_merge,
        "merge_policy": merge_policy,
        "qc_errors": qc_errors,
        "gates": gates_status,
        "flags": gate_flags,
        "reasons": reasons,
        "summary": {
            "changed_files": len(files),
            "newly_found_milestones": len(newly_found),
            "historical_overwrites": len(historical_overwrites),
            "other_milestone_changes": len(other_changes),
            "median_shifts": len(median_shifts),
            "collateral_shifts": len(collateral_shifts),
        },
        "newly_found": newly_found,
        "historical_overwrites": historical_overwrites,
        "median_shifts": median_shifts,
        "llm_review": llm_review,
    }

    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if markdown:
        print(format_verifier_markdown(report))
    else:
        print(
            f"Atlas Adversarial Verifier: verdict={verdict} | Tier {tier} | "
            f"auto_merge={auto_merge} | newly_found={len(newly_found)} | "
            f"overwrites={len(historical_overwrites)} | flags={len(fail_flags)}"
        )
    return report


def format_verifier_markdown(report: dict[str, Any]) -> str:
    tier = report["autonomy_tier"]
    verdict = report["verdict"]
    lines = [
        f"## Access Lag Atlas — Adversarial Verifier & Autonomy Gate (`Tier {tier}` · `{verdict}`)",
        "",
        f"- **Merge Policy:** {report['merge_policy']}",
        f"- **Auto-Merge Eligible:** `{'yes' if report['auto_merge_eligible'] else 'no'}`",
        f"- **QC Errors (`atlas check`):** `{report['qc_errors']}`",
        f"- **LLM Peer Review:** `{report['llm_review']['status']}`",
        "",
        "### 5-Gate Epistemic Checklist (`AGENTS.md` §6)",
        "",
        "| Gate | Status |",
        "| :--- | :---: |",
    ]
    for g, st in report["gates"].items():
        lines.append(f"| `{g}` | **{st}** |")

    if report["reasons"]:
        lines.extend(["", "### Classification Rationale", ""])
        for r in report["reasons"]:
            lines.append(f"- {r}")

    if report["flags"]:
        lines.extend(["", "### Constitutional Violations (Action Required)", ""])
        for fl in report["flags"]:
            lines.append(f"- **[`{fl['gate']}` / `{fl['code']}`]** `{fl['key']}`: {fl['message']}")

    if report["newly_found"]:
        lines.extend([
            "",
            "### Newly Found Milestones (`not_found` → `found`)",
            "",
            "| Modality | Product | Country | Code | Date | Source ID | Scope / Pathway |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ])
        for m in report["newly_found"]:
            extra = m["m6_scope"] or m["regulatory_pathway"] or "—"
            lines.append(
                f"| `{m['modality']}` | `{m['product_id']}` | `{m['iso3'] or 'GLOBAL'}` | `{m['milestone_code']}` "
                f"| `{m['new_date']}` | `{m['source_id']}` | `{extra}` |"
            )

    if report["historical_overwrites"]:
        lines.extend([
            "",
            "### Historical Found Milestone Changes (Tier 2 Escalation)",
            "",
            "| Modality | Product | Country | Code | Old | New |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
        ])
        for m in report["historical_overwrites"]:
            lines.append(
                f"| `{m['modality']}` | `{m['product_id']}` | `{m['iso3'] or 'GLOBAL'}` | `{m['milestone_code']}` "
                f"| `{m['old_status']} {m['old_date']}` | `{m['new_status']} {m['new_date']}` |"
            )

    if report["median_shifts"]:
        lines.extend([
            "",
            "### Headline Median Impact (`atlas diff`)",
            "",
            "| Modality | Figure | Group | Before | After |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ])
        for s in report["median_shifts"][:25]:
            lines.append(f"| `{s['modality']}` | `{s['figure']}` | {s['group']} | `{s['old']}` | `{s['new']}` |")

    lines.append("")
    return "\n".join(lines)
