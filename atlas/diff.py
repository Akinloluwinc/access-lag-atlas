"""PR and snapshot impact diff tool (`python3 -m atlas diff`).

Compares current data/unified/ tables against either git HEAD or a baseline
directory, surfacing exact milestone additions/changes and headline median shifts.
"""
from __future__ import annotations

import csv
import io
import pathlib
import subprocess
from typing import Any

from atlas import REPO, UNIFIED
from atlas.vaccines import read_csv


def _read_git_csv(rel_path: str) -> list[dict[str, str]] | None:
    proc = subprocess.run(
        ["git", "show", f"HEAD:{rel_path}"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    return list(csv.DictReader(io.StringIO(proc.stdout)))


def _load_baseline(name: str, baseline_dir: pathlib.Path | None) -> list[dict[str, str]] | None:
    if baseline_dir is not None:
        p = baseline_dir / name
        return read_csv(p) if p.exists() else None
    return _read_git_csv(f"data/unified/{name}")


def _diff_keyed(
    old_rows: list[dict[str, str]],
    new_rows: list[dict[str, str]],
    key_fields: tuple[str, ...],
    compare_fields: tuple[str, ...],
) -> dict[str, list[Any]]:
    old_map = {tuple(r[k] for k in key_fields): r for r in old_rows}
    new_map = {tuple(r[k] for k in key_fields): r for r in new_rows}
    added = [new_map[k] for k in sorted(set(new_map) - set(old_map))]
    removed = [old_map[k] for k in sorted(set(old_map) - set(new_map))]
    changed = []
    for k in sorted(set(old_map) & set(new_map)):
        o, n = old_map[k], new_map[k]
        diffs = {f: (o.get(f, ""), n.get(f, "")) for f in compare_fields if o.get(f, "") != n.get(f, "")}
        if diffs:
            changed.append({"key": k, "diffs": diffs})
    return {"added": added, "removed": removed, "changed": changed}


def run_diff(baseline_dir: pathlib.Path | None = None, markdown: bool = False) -> int:
    cur_ms = read_csv(UNIFIED / "milestones.csv")
    cur_fd = read_csv(UNIFIED / "findings.csv")
    old_ms = _load_baseline("milestones.csv", baseline_dir)
    old_fd = _load_baseline("findings.csv", baseline_dir)

    if old_ms is None:
        label = str(baseline_dir) if baseline_dir else "git HEAD"
        msg = (
            f"No baseline data/unified/milestones.csv found in {label} (initial unified build).\n"
            f"Current snapshot: {len(cur_ms)} milestones "
            f"({sum(r['status'] == 'found' for r in cur_ms)} found), {len(cur_fd)} findings."
        )
        print(msg)
        return 0

    ms_diff = _diff_keyed(
        old_ms,
        cur_ms,
        ("product_id", "iso3", "milestone_code"),
        ("date", "date_precision", "status", "source_id", "confidence", "m6_scope", "regulatory_pathway"),
    )
    fd_diff = _diff_keyed(
        old_fd or [],
        cur_fd,
        ("modality", "figure", "group"),
        ("pairs", "median_low_months", "median_high_months", "bounded_or_excluded"),
    )

    if markdown:
        print("## Access Lag Atlas Impact Diff\n")
        print(
            f"- **Milestones:** +{len(ms_diff['added'])} added, "
            f"-{len(ms_diff['removed'])} removed, {len(ms_diff['changed'])} changed"
        )
        print(
            f"- **Headline Findings:** +{len(fd_diff['added'])} added, "
            f"-{len(fd_diff['removed'])} removed, {len(fd_diff['changed'])} shifted"
        )
        if ms_diff["changed"]:
            print("\n### Milestone Changes")
            print("| Product | ISO3 | Code | Changes |")
            print("| :--- | :--- | :--- | :--- |")
            for item in ms_diff["changed"][:30]:
                pid, iso, code = item["key"]
                delta = "; ".join(f"`{f}`: {a or '∅'} → {b or '∅'}" for f, (a, b) in item["diffs"].items())
                print(f"| `{pid}` | `{iso or '-'}` | `{code}` | {delta} |")
        if fd_diff["changed"]:
            print("\n### Shifted Headline Findings")
            print("| Modality | Figure | Group | Changes |")
            print("| :--- | :--- | :--- | :--- |")
            for item in fd_diff["changed"][:30]:
                mod, fig, grp = item["key"]
                delta = "; ".join(f"`{f}`: {a or '∅'} → {b or '∅'}" for f, (a, b) in item["diffs"].items())
                print(f"| {mod} | `{fig}` | {grp} | {delta} |")
    else:
        print(
            f"Milestones: +{len(ms_diff['added'])} -{len(ms_diff['removed'])} ~{len(ms_diff['changed'])} | "
            f"Findings: +{len(fd_diff['added'])} -{len(fd_diff['removed'])} ~{len(fd_diff['changed'])}"
        )
        for item in ms_diff["changed"][:20]:
            print("  MS", item["key"], item["diffs"])
        for item in fd_diff["changed"][:20]:
            print("  FD", item["key"], item["diffs"])
    return 0
