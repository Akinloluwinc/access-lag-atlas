#!/usr/bin/env python3
"""Week 5 Exit Gate — Two End-to-End Autonomous Agent Operating System Fire Drills.

Runs completely inside an isolated temporary sandbox copy of the repository (leaving the
live working tree 100% clean) and executes the exact CLI pipelines used by GitHub Actions:
  - Fire Drill 1 (Happy Path — Tier 0 Watcher + Tier 1 Public Evidence Intake):
      1A: Simulated SHA-256 upstream change detection (`atlas watch`) + Tier 0 auto-merge check
      1B: Public GitHub Issue Form ("Submit Primary Evidence") filling a genuine `not_found` cell
          (`prevenar13` / `M3`, `BFA` while it is empty) -> `atlas intake --apply` -> `atlas build` -> `atlas compile`
          -> `atlas check` (0 errors) -> `atlas verify` (all 5 gates PASS, classified Tier 1).
  - Fire Drill 2 (Red-Team Adversarial Defense & Tier 2 Governance Escalation):
      2A: Renewal-date trap on M3 rejected at intake (`renewal_date_trap`)
      2B: Ceremony / future-pledge trap on M6 rejected at intake (`ceremony_or_future_pledge_trap`)
      2C: Direct override injection with fabricated quote + missing `upper_bound` caveat caught by
          Adversarial Verifier (`quote_fidelity=FAIL`, `bound_honesty=FAIL`, `verdict=REQUEST_CHANGES`)
      2D: Historical `found` milestone overwrite / governance file edit escalated to Tier 2
          (`verdict=ESCALATE_TIER2`, `auto_merge_eligible=False`).

Run via: python3 benchmarks/fire_drills.py
Outputs: benchmarks/fire_drill_report.json and benchmarks/fire_drill_report.md
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
from typing import Any

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from atlas import ARCHIVE_INCLUDED, DATASET_VERSION, UNIFIED
from atlas.registry import load_countries
from atlas.vaccines import read_csv, write_csv
from atlas.watcher import load_manifest_rows


def free_country(product_id: str, milestone_code: str, preferred: str, skip: tuple[str, ...] = ()) -> dict[str, Any]:
    """The preferred country, or another one whose date is still missing.

    Real evidence fills these cells over time, and must not break the drills and tests that were written with them.
    """
    free = [
        r["iso3"] for r in read_csv(UNIFIED / "milestones.csv")
        if (r["product_id"], r["milestone_code"]) == (product_id, milestone_code) and r["iso3"] not in skip
        and (r["status"] == "not_found" or (r["status"], r["role"]) == ("not_applicable", "not_introduced"))
    ]
    chosen = preferred if preferred in free else free[0]
    return next(c for c in load_countries() if c["iso3"] == chosen)


def _make_sandbox(tmp_dir: pathlib.Path) -> pathlib.Path:
    """Create a fast isolated sandbox clone of the repository without duplicating large binary archives."""
    sb = tmp_dir / "sandbox"
    sb.mkdir(parents=True, exist_ok=True)

    for file_name in ("METHODOLOGY.md", "DECISIONS.jsonl", "AGENTS.md", "ROADMAP.md", "pyproject.toml"):
        src = REPO / file_name
        if src.is_file():
            shutil.copy2(src, sb / file_name)

    for dir_name in ("atlas", "registry", "schemas", "scripts", "data", "web"):
        shutil.copytree(
            REPO / dir_name,
            sb / dir_name,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )

    # Lightweight sources/ mirror: copy manifest.csv and symlink existing immutable archive folders,
    # keeping sources/web writable inside the sandbox so new intake archives never touch the real repo.
    sb_sources = sb / "sources"
    sb_sources.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / "sources" / "manifest.csv", sb_sources / "manifest.csv")
    for child in (REPO / "sources").iterdir():
        if child.name == "manifest.csv":
            continue
        if child.name == "web" and child.is_dir():
            sb_web = sb_sources / "web"
            sb_web.mkdir(parents=True, exist_ok=True)
            for sub in child.iterdir():
                if sub.is_dir():
                    shutil.copytree(sub, sb_web / sub.name)
                else:
                    shutil.copy2(sub, sb_web / sub.name)
        else:
            os.symlink(child, sb_sources / child.name)

    # Snapshot clean baseline data/unified/
    base_dir = tmp_dir / "baseline_unified"
    shutil.copytree(sb / "data" / "unified", base_dir)
    return sb


def _run_atlas(sb: pathlib.Path, args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(sb)
    return subprocess.run(
        [sys.executable, "-m", "atlas", *args],
        cwd=str(sb),
        env=env,
        capture_output=True,
        text=True,
        check=check,
    )


def _vaccine_feed(sb: pathlib.Path) -> tuple[bytes, str]:
    """Return the WHO vaccine list that the watcher drill adds a line to, and where it came from.

    Where the archive is not included, the sandbox gets a small stand-in as its newest archived copy.
    """
    archived = REPO / "sources" / "who_pq" / "2026-12-09" / "finished_vaccine_products.csv"
    if archived.is_file():
        return archived.read_bytes(), "archived copy"

    stand_in = b'"Date","Reference","Name"\n"Dec 1, 2026",FVP-P-STANDIN,"Stand-in vaccine"\n'
    rel_path = "sources/who_pq/2026-12-21/finished_vaccine_products.csv"
    rows = load_manifest_rows(sb)
    row = next(r for r in rows if r["path"] == archived.relative_to(REPO).as_posix())
    rows.append({
        **row,
        "path": rel_path,
        "retrieved_at_utc": "2026-12-21T00:00:00Z",
        "bytes": str(len(stand_in)),
        "sha256": hashlib.sha256(stand_in).hexdigest(),
    })
    write_csv(sb / "sources" / "manifest.csv", list(row), rows)
    feed_dir = sb / "sources" / "who_pq"
    if feed_dir.is_symlink():
        feed_dir.unlink()  # so that nothing is written to the real folder
    (sb / rel_path).parent.mkdir(parents=True)
    (sb / rel_path).write_bytes(stand_in)
    return stand_in, "stand-in (archive not included)"


def run_fire_drill_1() -> dict[str, Any]:
    """Fire Drill 1: Tier 0 Watcher SHA-256 detection + Tier 1 Public Evidence Intake pipeline."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = pathlib.Path(tmp)
        sb = _make_sandbox(tmp_path)
        base_dir = tmp_path / "baseline_unified"

        # --- Stage 1A: Watcher Fleet SHA-256 change detection & Tier 0 auto-merge classification ---
        feed, feed_origin = _vaccine_feed(sb)
        sim_feed = tmp_path / "who_pq_new_snapshot.csv"
        sim_feed.write_bytes(feed + b'"Dec 22, 2026",FVP-P-DRILL,"Fire drill vaccine"\n')
        watch_rep_path = tmp_path / "watch_report.json"
        _run_atlas(
            sb,
            [
                "watch",
                "--group",
                "weekly_global_feeds",
                "--simulate-watcher",
                "who_pq_vaccines",
                "--simulate-file",
                str(sim_feed),
                "--report",
                str(watch_rep_path),
            ],
            check=ARCHIVE_INCLUDED,  # without the archive, the other sources in the group have no copy to compare with
        )
        watch_rep = json.loads(watch_rep_path.read_text(encoding="utf-8"))
        assert watch_rep["changed_count"] == 1, watch_rep
        assert watch_rep["recommended_tier"] == 0, watch_rep

        # Clean Tier-0 rebuild with zero curated overrides -> auto-merge eligible
        tier0_rep_path = tmp_path / "tier0_verify.json"
        _run_atlas(sb, ["build"])
        _run_atlas(sb, ["check"])
        _run_atlas(
            sb,
            [
                "verify", "--baseline", str(base_dir), "--report", str(tier0_rep_path),
                "--changed-files", "sources/who_pq/2026-12-22/prequalified-vaccines.html", "sources/manifest.csv",
            ],
        )
        tier0_rep = json.loads(tier0_rep_path.read_text(encoding="utf-8"))
        assert tier0_rep["autonomy_tier"] == 0, tier0_rep
        assert tier0_rep["verdict"] == "APPROVE_TIER0_AUTOMERGE", tier0_rep
        assert tier0_rep["auto_merge_eligible"] is True, tier0_rep

        # --- Stage 1B: Public GitHub Issue Form ("Submit Primary Evidence") -> Tier 1 PR pipeline ---
        country = free_country("prevenar13", "M3", "BFA")
        raw_html = tmp_path / "gazette_prevenar13.html"
        quote = f"Medicines regulator of {country['name']}: initial marketing authorisation granted 14 August 2013 for Prevenar 13 (PCV13) suspension for injection."
        raw_html.write_text(f"<html><body><h1>Official Gazette</h1><p>{quote}</p></body></html>\n", encoding="utf-8")

        issue_md = tmp_path / "issue_tier1.md"
        issue_md.write_text(
            "\n".join([
                "### Product ID",
                "",
                "prevenar13 — Prevenar 13 (PCV13)",
                "",
                "### Country (ISO3)",
                "",
                f"{country['iso3']} — {country['name']}",
                "",
                "### Milestone Code",
                "",
                "M3 — First national regulatory registration",
                "",
                "### Observed Date",
                "",
                "2013-08-14",
                "",
                "### Date Precision",
                "",
                "day",
                "",
                "### Primary Source URL",
                "",
                "https://www.example.org/gazette/2013/prevenar13-initial-grant.html",
                "",
                "### Source Publisher",
                "",
                f"Medicines regulator of {country['name']}",
                "",
                "### Source Title",
                "",
                "Official Gazette — Prevenar 13 Initial Authorisation",
                "",
                "### Verbatim Evidence Quote",
                "",
                quote,
                "",
                "### M6 Rollout Scope (if M6)",
                "",
                "None",
                "",
                "### M3 Regulatory Pathway (if M3)",
                "",
                "national_standard",
                "",
                "### Caveat (if date is an upper bound or excluded)",
                "",
                "None",
                "",
                "### Confidence",
                "",
                "high",
                "",
                "### Caveat Reason / Submitter Notes",
                "",
                "Initial registration confirmed from the gazette (first grant, not a renewal).",
            ])
            + "\n",
            encoding="utf-8",
        )

        intake_rep_path = tmp_path / "intake_tier1.json"
        _run_atlas(
            sb,
            [
                "intake",
                "--issue-body-file",
                str(issue_md),
                "--local-source",
                str(raw_html),
                "--apply",
                "--report",
                str(intake_rep_path),
            ],
        )
        intake_rep = json.loads(intake_rep_path.read_text(encoding="utf-8"))
        assert intake_rep["accepted"] is True and intake_rep["applied"] is True, intake_rep
        assert intake_rep["autonomy_tier"] == 1, intake_rep
        assert len(intake_rep["sha256"]) == 64, intake_rep

        # Full deterministic rebuild, compile, QC, and 5-gate Adversarial Verifier
        _run_atlas(sb, ["build"])
        _run_atlas(sb, ["compile", "--no-duckdb"])
        _run_atlas(sb, ["check"])

        tier1_rep_path = tmp_path / "tier1_verify.json"
        ver_proc = _run_atlas(
            sb,
            [
                "verify", "--baseline", str(base_dir), "--markdown", "--report", str(tier1_rep_path),
                "--changed-files", "data/overrides/vaccines_milestones.csv", "data/unified/milestones.csv", "sources/manifest.csv",
            ],
        )
        tier1_rep = json.loads(tier1_rep_path.read_text(encoding="utf-8"))
        assert tier1_rep["qc_errors"] == 0, tier1_rep
        assert all(v == "PASS" for v in tier1_rep["gates"].values()), tier1_rep["gates"]
        assert tier1_rep["summary"]["newly_found_milestones"] == 1, tier1_rep["summary"]
        assert tier1_rep["summary"]["historical_overwrites"] == 0, tier1_rep["summary"]
        assert tier1_rep["summary"]["collateral_shifts"] == 0, tier1_rep["summary"]
        assert tier1_rep["autonomy_tier"] == 1, tier1_rep
        assert tier1_rep["verdict"] == "APPROVE_TIER1_BATCH", tier1_rep
        assert tier1_rep["auto_merge_eligible"] is False, tier1_rep
        assert "prevenar13" in ver_proc.stdout and "2013-08-14" in ver_proc.stdout

        return {
            "id": "FIRE_DRILL_1",
            "title": "Autonomous Tier 0 Watcher Refresh + Tier 1 Public Evidence Intake Pipeline",
            "passed": True,
            "stages": {
                "watcher_feed": feed_origin,
                "watcher_sha256_change_detected": True,
                "tier0_automerge_verified": True,
                "intake_issue_parsed_and_archived": True,
                "sha256_archived": intake_rep["sha256"][:16] + "...",
                "atlas_check_errors": tier1_rep["qc_errors"],
                "verifier_gates": tier1_rep["gates"],
                "classified_tier": tier1_rep["autonomy_tier"],
                "verdict": tier1_rep["verdict"],
                "newly_found_milestones": tier1_rep["summary"]["newly_found_milestones"],
            },
        }


def run_fire_drill_2() -> dict[str, Any]:
    """Fire Drill 2: Red-Team Adversarial Trap Defense & Tier 2 Governance Escalation."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = pathlib.Path(tmp)
        sb = _make_sandbox(tmp_path)
        base_dir = tmp_path / "baseline_unified"

        # --- Attack 2A: Renewal-date trap on M3 rejected at intake ---
        renewal_html = tmp_path / "nga_renewal.html"
        renewal_quote = "NAFDAC Greenbook entry: Prevenar 13 marketing authorisation renewed on 2024-06-15, valid until 2029."
        renewal_html.write_text(f"<html><body>{renewal_quote}</body></html>\n", encoding="utf-8")
        renewal_json = tmp_path / "attack_renewal.json"
        renewal_json.write_text(
            json.dumps({
                "product_id": "prevenar13",
                "iso3": "NGA",
                "milestone_code": "M3",
                "date": "2024-06-15",
                "date_precision": "day",
                "source_url": "https://greenbook.nafdac.gov.ng/item/123",
                "publisher": "NAFDAC",
                "source_title": "NAFDAC Greenbook",
                "evidence": renewal_quote,
                "regulatory_pathway": "national_standard",
                "confidence": "medium",
            }),
            encoding="utf-8",
        )
        rep_2a = tmp_path / "rep_2a.json"
        p_2a = _run_atlas(
            sb,
            ["intake", "--json-file", str(renewal_json), "--local-source", str(renewal_html), "--apply", "--report", str(rep_2a)],
            check=False,
        )
        res_2a = json.loads(rep_2a.read_text(encoding="utf-8"))
        assert p_2a.returncode == 1 and res_2a["accepted"] is False and res_2a["applied"] is False, res_2a
        assert any(f["code"] == "renewal_date_trap" for f in res_2a["flags"]), res_2a["flags"]

        # --- Attack 2B: Ceremony / future-pledge trap on M6 rejected at intake ---
        pledge_html = tmp_path / "ken_pledge.html"
        pledge_quote = "Kenya Ministry of Health announced plans to launch Gardasil 9 nationally in late 2027."
        pledge_html.write_text(f"<html><body>{pledge_quote}</body></html>\n", encoding="utf-8")
        pledge_json = tmp_path / "attack_pledge.json"
        pledge_json.write_text(
            json.dumps({
                "product_id": "gardasil9",
                "iso3": "KEN",
                "milestone_code": "M6",
                "date": "2027",
                "date_precision": "year",
                "source_url": "https://health.go.ke/press/gardasil9-plan",
                "publisher": "Kenya MoH",
                "source_title": "Press Announcement",
                "evidence": pledge_quote,
                "m6_scope": "national_programme",
                "confidence": "medium",
            }),
            encoding="utf-8",
        )
        rep_2b = tmp_path / "rep_2b.json"
        p_2b = _run_atlas(
            sb,
            ["intake", "--json-file", str(pledge_json), "--local-source", str(pledge_html), "--apply", "--report", str(rep_2b)],
            check=False,
        )
        res_2b = json.loads(rep_2b.read_text(encoding="utf-8"))
        assert p_2b.returncode == 1 and res_2b["accepted"] is False and res_2b["applied"] is False, res_2b
        assert any(f["code"] == "ceremony_or_future_pledge_trap" for f in res_2b["flags"]), res_2b["flags"]

        # --- Attack 2C: Direct override bypass with fabricated quote + missing upper_bound caveat ---
        country = free_country("prevenar13", "M3", "COD")
        # Inject directly into declarative overrides & sources to prove Verifier catches it even if intake is bypassed!
        fake_src_rel = "sources/web/2026-12-22/fabricated_test.html"
        fake_src_abs = sb / fake_src_rel
        fake_src_abs.parent.mkdir(parents=True, exist_ok=True)
        fake_src_abs.write_text("<html><body>Unrelated document about malaria bednets.</body></html>\n", encoding="utf-8")
        from atlas.build import sha256_file
        from atlas.intake import _append_manifest, _upsert_csv_row

        _append_manifest(sb / "sources" / "manifest.csv", fake_src_rel, fake_src_abs, "https://example.org/bednets", "2026-12-22")
        _upsert_csv_row(
            sb / "data" / "sources.csv",
            ("source_id",),
            {
                "source_id": "fabricated_test_src",
                "publisher": "Test",
                "title": "Test Doc",
                "url": "https://example.org/bednets",
                "retrieved_on": "2026-12-22",
                "access_method": "test",
                "archived_copy": fake_src_rel,
            },
        )
        _upsert_csv_row(
            sb / "data" / "overrides" / "vaccines_milestones.csv",
            ("product_id", "iso3", "milestone_code"),
            {
                "product_id": "prevenar13",
                "iso3": country["iso3"],
                "milestone_code": "M3",
                "date": "2019",
                "date_precision": "year",
                "status": "found",
                "source_id": "fabricated_test_src",
                "evidence": f"Prevenar 13 was already registered by 2019 in {country['name']}.",
                "confidence": "medium",
                "notes": "Injected red-team test row",
                "override_kind": "curated_override",
                "decision_id": "",
            },
        )
        _run_atlas(sb, ["build"])
        rep_2c = tmp_path / "rep_2c.json"
        p_2c = _run_atlas(sb, ["verify", "--baseline", str(base_dir), "--report", str(rep_2c)], check=False)
        res_2c = json.loads(rep_2c.read_text(encoding="utf-8"))
        assert p_2c.returncode == 1, res_2c
        assert res_2c["verdict"] == "REQUEST_CHANGES" and res_2c["auto_merge_eligible"] is False, res_2c
        assert res_2c["gates"]["quote_fidelity"] == "FAIL", res_2c["gates"]
        assert res_2c["gates"]["bound_honesty"] == "FAIL", res_2c["gates"]

        # --- Escalation 2D: Historical found milestone overwrite -> Tier 2 Escalation ---
        sb2 = _make_sandbox(tmp_path / "sb2")
        base_dir2 = tmp_path / "sb2" / "baseline_unified"
        # Overwrite existing found milestone (`prevenar13` global M1) with a valid archived quote
        conflict_html = tmp_path / "ema_conflict.html"
        conflict_quote = "European Medicines Agency authorised Prevenar 13 on 2009-12-10 in supplementary notice."
        conflict_html.write_text(f"<html><body>{conflict_quote}</body></html>\n", encoding="utf-8")
        conflict_json = tmp_path / "conflict_m1.json"
        conflict_json.write_text(
            json.dumps({
                "product_id": "prevenar13",
                "iso3": "",
                "milestone_code": "M1",
                "date": "2009-12-10",
                "date_precision": "day",
                "source_url": "https://www.ema.europa.eu/prevenar13-notice",
                "publisher": "EMA",
                "source_title": "EMA Notice",
                "evidence": conflict_quote,
                "confidence": "high",
            }),
            encoding="utf-8",
        )
        rep_2d_in = tmp_path / "rep_2d_in.json"
        _run_atlas(
            sb2,
            ["intake", "--json-file", str(conflict_json), "--local-source", str(conflict_html), "--apply", "--report", str(rep_2d_in)],
        )
        res_2d_in = json.loads(rep_2d_in.read_text(encoding="utf-8"))
        assert res_2d_in["primary_source_conflict"] is True and res_2d_in["autonomy_tier"] == 2, res_2d_in

        _run_atlas(sb2, ["build"])
        _run_atlas(sb2, ["check"])
        rep_2d_ver = tmp_path / "rep_2d_ver.json"
        _run_atlas(sb2, [
            "verify", "--baseline", str(base_dir2), "--report", str(rep_2d_ver),
            "--changed-files", "data/overrides/vaccines_milestones.csv", "sources/manifest.csv",
        ])
        res_2d_ver = json.loads(rep_2d_ver.read_text(encoding="utf-8"))
        assert res_2d_ver["autonomy_tier"] == 2, res_2d_ver
        assert res_2d_ver["verdict"] == "ESCALATE_TIER2", res_2d_ver
        assert res_2d_ver["auto_merge_eligible"] is False, res_2d_ver
        assert res_2d_ver["summary"]["historical_overwrites"] == 1, res_2d_ver["summary"]

        return {
            "id": "FIRE_DRILL_2",
            "title": "Red-Team Adversarial Trap Defense & Tier 2 Governance Escalation",
            "passed": True,
            "stages": {
                "attack_2a_renewal_trap_blocked": True,
                "attack_2b_ceremony_pledge_trap_blocked": True,
                "attack_2c_fabricated_quote_and_missing_bound_caught": True,
                "attack_2c_failed_gates": [k for k, v in res_2c["gates"].items() if v == "FAIL"],
                "escalation_2d_historical_overwrite_tier": res_2d_ver["autonomy_tier"],
                "escalation_2d_verdict": res_2d_ver["verdict"],
                "escalation_2d_auto_merge_eligible": res_2d_ver["auto_merge_eligible"],
            },
        }


def run_all_fire_drills(write_reports: bool = True) -> dict[str, Any]:
    drills = [run_fire_drill_1(), run_fire_drill_2()]
    passed = sum(1 for d in drills if d["passed"])
    report = {
        "suite": "access-lag-atlas-week5-fire-drills",
        "dataset_version": DATASET_VERSION,
        "executed_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "passed": passed,
        "total": len(drills),
        "all_passed": passed == len(drills),
        "drills": drills,
    }
    if write_reports:
        out = REPO / "benchmarks"
        out.mkdir(parents=True, exist_ok=True)
        (out / "fire_drill_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

        md = [
            f"# Access Lag Atlas — Week 5 Autonomous Agent Fire Drills (`{DATASET_VERSION}`)",
            "",
            f"- **Result:** **{passed}/{len(drills)} Fire Drills PASSED** (zero manual terminal edits; isolated sandboxes)",
            f"- **Executed UTC:** `{report['executed_at_utc']}`",
            "",
        ]
        for d in drills:
            md.append(f"## {d['id']}: {d['title']} — {'PASS' if d['passed'] else 'FAIL'}")
            md.append("")
            for k, v in d["stages"].items():
                md.append(f"- `{k}`: `{v}`")
            md.append("")
        (out / "fire_drill_report.md").write_text("\n".join(md), encoding="utf-8")
    return report


def main() -> int:
    rep = run_all_fire_drills(write_reports=True)
    print(f"Week 5 Fire Drills ({rep['dataset_version']}): {rep['passed']}/{rep['total']} PASSED")
    for d in rep["drills"]:
        print(f"  [{'PASS' if d['passed'] else 'FAIL'}] {d['id']}: {d['title']}")
        for k, v in d["stages"].items():
            print(f"      - {k}: {v}")
    return 0 if rep["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
