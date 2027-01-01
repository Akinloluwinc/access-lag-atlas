"""Watcher Fleet (`python3 -m atlas watch`).

Compares upstream health-product feeds and national drug registers declared in
`registry/watchers.json` with the copies archived in `sources/`.

Each watcher lists what it `tracks`: the exact download addresses and how to
compare them. The baseline for an address is the newest archived file that
`sources/manifest.csv` says was downloaded from that same address. If there is
no such file, or it no longer matches its recorded SHA-256, or nothing can be
read from it, the watcher reports `baseline_mismatch` and does not compare.

Content is compared, not raw bytes, because many pages carry request tokens or
timestamps that differ on every visit. See `extract_items` for the methods. An
entry that differs only in capitals, accents or punctuation is not a change, nor
is one in which the site garbles its accented letters.
The report puts the entries first that name a product of the Atlas.

Epistemic & Security Rules:
  - Strict TLS verification ALWAYS enabled (`ssl.create_default_context()`).
  - Never bypasses CAPTCHAs, bot challenges (HTTP 403/429/503), or auth gates;
    blocked endpoints are recorded as `blocked_human_required` for Tier 2 review.
  - Read-only: reports what changed and never updates the archive or the dataset.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import hashlib
import html
import io
import json
import pathlib
import re
import ssl
import time
import urllib.error
import urllib.request
import zipfile
from typing import Any
from xml.etree import ElementTree

from atlas import ARCHIVE_INCLUDED, REPO
from atlas.build import sha256_file
from atlas.schema import load_schema, validate_instance

USER_AGENT = "AccessLagAtlasWatcher/1.0 (+https://accesslagatlas.org; polite-public-health-archiver)"
BOT_GATE_MARKERS = (
    "captcha",
    "cf-browser-verification",
    "verify you are human",
    "challenge-platform",
    "hcaptcha",
    "recaptcha",
    "turnstile",
)
MAX_BYTES = 250_000_000  # a larger download is an error, never a partial comparison
TIMEOUT_SECONDS = 180
PAUSE_SECONDS = 1.0  # between requests
MAX_NAMED = 25  # entries per source that the report lists because they name a product of the Atlas
# Worst first: a watcher takes the first of these that any of its tracks has.
STATUS_ORDER = ("baseline_mismatch", "changed", "blocked_human_required", "error", "unchanged", "baseline_ok")


def load_watchers_doc(repo_root: pathlib.Path = REPO) -> dict[str, Any]:
    path = repo_root / "registry" / "watchers.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_watchers(group: str = "all", repo_root: pathlib.Path = REPO) -> list[dict[str, Any]]:
    doc = load_watchers_doc(repo_root)
    errs = validate_instance(doc, load_schema("registry_watchers"))
    if errs:
        raise ValueError(f"registry/watchers.json schema validation failed: {errs[:3]}")
    for w in doc["watchers"]:
        if ("tracks" in w) == ("manual_check" in w):
            raise ValueError(f"registry/watchers.json: {w['watcher_id']} needs either tracks or manual_check, not both")
    items = doc["watchers"]
    if group and group != "all":
        items = [w for w in items if w["group"] == group]
    return items


def load_manifest_rows(repo_root: pathlib.Path = REPO) -> list[dict[str, str]]:
    path = repo_root / "sources" / "manifest.csv"
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _visible_text(markup: str) -> str:
    markup = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1>|<!--.*?-->", " ", markup)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def xlsx_rows(raw: bytes) -> set[str]:
    """Cell values only: styles, document properties and the order of the shared text table do not count."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

    def text_of(node: ElementTree.Element) -> str:
        return "".join(t.text or "" for t in node.iter(f"{ns}t"))

    rows: set[str] = set()
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        names = zf.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            shared = [text_of(si) for si in ElementTree.fromstring(zf.read("xl/sharedStrings.xml")).iter(f"{ns}si")]
        for name in names:
            if not re.fullmatch(r"xl/worksheets/[^/]+\.xml", name):
                continue
            with zf.open(name) as fh:
                for _, row in ElementTree.iterparse(fh):
                    if row.tag != f"{ns}row":
                        continue
                    cells = []
                    for cell in row.iter(f"{ns}c"):
                        value = cell.findtext(f"{ns}v") or ""
                        if cell.get("t") == "s" and value:
                            value = shared[int(value)]
                        elif cell.get("t") == "inlineStr":
                            value = text_of(cell)
                        cells.append(" ".join(value.split()))
                    if any(cells):
                        rows.add(" | ".join(cell for cell in cells if cell))
                    row.clear()
    return rows


def extract_items(raw: bytes, track: dict[str, Any]) -> set[str]:
    """Return the set of facts to compare; raise ValueError if the content is not what the track expects.

    Text that matches the track's `ignore` pattern, such as a date stamped on every row, is left out.
    """
    items = _extract(raw, track)
    if "ignore" in track:
        items = {re.sub(track["ignore"], "", item).strip() for item in items} - {""}
    return items


def _extract(raw: bytes, track: dict[str, Any]) -> set[str]:
    """Read the content with the track's `compare` method:

    csv_lines     every line of a CSV file, in any order
    zip_contents  every file inside a zip
    xlsx_rows     every row of every sheet, as text
    json_value    one value, such as a register's total (`key`)
    json_rows     every entry of a JSON list (`key`: its name, or its position in a top-level list), whole or only
                  its `fields` ("ingredient.name" is a field inside a field)
    html_rows     the visible text of every table row
    html_links    every link address that matches `pattern`
    html_text     the parts of the visible text that `pattern` captures
    """
    method = track["compare"]
    if method == "zip_contents":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                return {
                    f"{name} {hashlib.sha256(zf.read(name)).hexdigest()[:12]}"
                    for name in zf.namelist()
                }
        except zipfile.BadZipFile as exc:
            raise ValueError("not a zip file") from exc
    if method == "xlsx_rows":
        try:
            return xlsx_rows(raw)
        except (zipfile.BadZipFile, ElementTree.ParseError, IndexError) as exc:
            raise ValueError("not a readable xlsx file") from exc

    text = raw.decode("utf-8-sig", errors="replace")
    if method == "csv_lines":
        if text.lstrip()[:1] == "<":
            raise ValueError("got a web page instead of a CSV file")
        return {line.strip() for line in text.splitlines() if line.strip()}
    if method in ("json_value", "json_rows"):
        doc = json.loads(text)  # JSONDecodeError is a ValueError
        try:
            value = doc[int(track["key"])] if isinstance(doc, list) else doc[track["key"]]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError(f"no {track['key']!r} in the JSON answer") from exc
        if method == "json_value":
            return {str(value)}
        if not isinstance(value, list):
            raise ValueError(f"{track['key']!r} is not a list in the JSON answer")
        if "fields" in track:
            return {" | ".join(_field(row, name) for name in track["fields"]) for row in value}
        return {json.dumps(row, sort_keys=True, ensure_ascii=False) for row in value}
    if method == "html_rows":
        rows = (_visible_text(row) for row in re.findall(r"(?is)<tr\b.*?</tr>", text))
        return {row for row in rows if row}
    if method == "html_links":
        links = (html.unescape(link) for link in re.findall(r'(?i)href="([^"]+)"', text))
        return {link for link in links if re.search(track["pattern"], link, re.I)}
    if method == "html_text":
        return set(re.findall(track["pattern"], _visible_text(text)))
    raise ValueError(f"unknown comparison method {method!r}")


def _field(row: Any, name: str) -> str:
    """One field of a JSON entry as text, "" if it is empty. A missing field is an error: the layout has changed."""
    for part in name.split("."):
        if not isinstance(row, dict) or part not in row:
            if row is None:
                return ""
            raise ValueError(f"no field {name!r} in an entry of the JSON answer")
        row = row[part]
    return "" if row is None else " ".join(str(row).split())


def _has_bot_gate(raw: bytes) -> set[str]:
    sample = raw[:32_000].decode("utf-8", errors="ignore").lower()
    return {marker for marker in BOT_GATE_MARKERS if marker in sample}


def _baseline_row(url: str, archive_subdir: str, manifest: list[dict[str, str]]) -> dict[str, str] | None:
    """The newest file in the watcher's own folder that was downloaded from exactly this address."""
    prefix = archive_subdir.rstrip("/") + "/"
    rows = [r for r in manifest if r["url"] == url and r["path"].startswith(prefix)]
    return max(rows, key=lambda r: (r["retrieved_at_utc"], r["path"])) if rows else None


def load_baseline(
    track: dict[str, Any], archive_subdir: str, manifest: list[dict[str, str]], repo_root: pathlib.Path = REPO
) -> dict[str, Any]:
    """Read the archived copy of every address in a track. `problem` is set if any of them cannot be trusted."""
    out: dict[str, Any] = {"paths": [], "retrieved_at_utc": "", "items": set(), "markers": set(), "problem": ""}
    for url in track["urls"]:
        row = _baseline_row(url, archive_subdir, manifest)
        if row is None:
            out["problem"] = f"No file under {archive_subdir} was downloaded from {url}."
            return out
        path = repo_root / row["path"]
        out["paths"].append(row["path"])
        out["retrieved_at_utc"] = max(out["retrieved_at_utc"], row["retrieved_at_utc"])
        if not path.is_file():
            out["problem"] = (
                f"{row['path']} is in the manifest but missing from the archive."
                if ARCHIVE_INCLUDED
                else f"{row['path']} is not in this repository, so there is nothing to compare with."
            )
            return out
        if sha256_file(path) != row["sha256"]:
            out["problem"] = f"{row['path']} does not match the SHA-256 recorded in the manifest."
            return out
        try:
            raw = path.read_bytes()
            raw = gzip.decompress(raw) if path.suffix == ".gz" else raw
            out["items"] |= extract_items(raw, track)
        except (ValueError, OSError, EOFError) as exc:
            out["problem"] = f"{row['path']} cannot be read as {track['compare']}: {exc}"
            return out
        out["markers"] |= _has_bot_gate(raw)
    if not out["items"]:
        out["problem"] = f"Nothing to compare was found in {', '.join(out['paths'][:3])} using {track['compare']}."
    return out


def _request(url: str, send_as: str = "") -> urllib.request.Request:
    """Ask the way the public page's own table does: `ajax` adds its header, `form` also posts the query as a form."""
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    data = None
    if send_as in ("ajax", "form"):
        headers["X-Requested-With"] = "XMLHttpRequest"
    if send_as == "form":
        url, _, query = url.partition("?")
        data = query.encode()
    return urllib.request.Request(url, data=data, headers=headers)


def _polite_fetch(url: str, send_as: str = "", timeout: int = TIMEOUT_SECONDS, attempts: int = 2) -> dict[str, Any]:
    ctx = ssl.create_default_context()
    req = _request(url, send_as)
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw = resp.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return {"fetch_status": "error", "reason": f"Download is larger than {MAX_BYTES:,} bytes."}
            return {"fetch_status": "ok", "raw": raw}
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 429, 503):
                return {
                    "fetch_status": "blocked_human_required",
                    "reason": f"HTTP {exc.code}: the site refused the request; never bypassed per methodology.",
                }
            result = {"fetch_status": "error", "reason": f"HTTP {exc.code}: {exc.reason}"}
            if exc.code < 500:
                return result
        except Exception as exc:
            result = {"fetch_status": "error", "reason": f"{type(exc).__name__}: {exc}"}
        if attempt < attempts:
            time.sleep(5 * attempt)
    return result


def _describe(raw: bytes) -> str:
    return f"an answer of {len(raw):,} bytes starting {_visible_text(raw[:20_000].decode('utf-8', errors='replace'))[:120]!r}"


def _spellings(item: str) -> set[str]:
    """What stays the same of an entry when a site writes its capitals, accents or punctuation in another way."""
    from atlas.evidence import words  # evidence.py imports this module

    letters = [c for c in item.lower() if c.isalnum()]
    plain = "".join(c for c in letters if c.isascii())
    # "Contrôle" has come back as "ContrÙle". An entry in another script has too few plain letters to go by them.
    return {words(item), plain} if len(plain) > 0.8 * len(letters) else {words(item)}


def _compare(track: dict[str, Any], baseline: dict[str, Any], raws: list[bytes]) -> dict[str, Any]:
    items: set[str] = set()
    for raw in raws:
        if _has_bot_gate(raw) - baseline["markers"]:
            return {
                "status": "blocked_human_required",
                "reason": "Bot verification or CAPTCHA challenge detected; never bypassed per methodology.",
            }
        try:
            items |= extract_items(raw, track)
        except ValueError as exc:
            return {"status": "error", "reason": f"Cannot compare: {exc}, in {_describe(raw)}."}
    if not items:
        return {"status": "error", "reason": f"Cannot compare: nothing to read in {_describe(raws[0])}."}
    from atlas.evidence import named_products  # evidence.py imports this module

    added, removed = items - baseline["items"], baseline["items"] - items
    known = [set().union(*map(_spellings, side)) for side in (removed, added)]
    added, removed = (sorted(i for i in side if not _spellings(i) & other) for side, other in zip((added, removed), known))
    if not added and not removed:
        return {"status": "unchanged", "reason": "Same content as the archived copy."}
    if track["compare"] == "json_value":
        reason = f"Was {', '.join(removed)}, now {', '.join(added)}."
    else:
        reason = f"{len(added):,} new and {len(removed):,} gone, of {len(baseline['items']):,} archived."
    out: dict[str, Any] = {"status": "changed", "reason": reason}
    for side, entries in (("added", added), ("removed", removed)):
        named = [(sorted(named_products(item)[0] - {""}), item) for item in entries]
        out[f"{side}_count"] = len(entries)
        out[f"{side}_named_count"] = sum(bool(products) for products, _ in named)
        out[f"{side}_named"] = [{"products": p, "entry": item[:300]} for p, item in named if p][:MAX_NAMED]
        out[f"{side}_sample"] = [item[:200] for p, item in named if not p][:3]
    return out


def _check_track(track: dict[str, Any], baseline: dict[str, Any], live: bool, simulate_file: pathlib.Path | None) -> dict[str, Any]:
    if baseline["problem"]:
        return {"status": "baseline_mismatch", "reason": baseline["problem"]}
    if simulate_file:
        return _compare(track, baseline, [simulate_file.read_bytes()])
    if not live:
        return {"status": "baseline_ok", "reason": f"{len(baseline['items']):,} archived item(s) ready to compare."}
    raws = []
    for url in track["urls"]:
        res = _polite_fetch(url, track.get("send_as", ""))
        time.sleep(PAUSE_SECONDS)
        if res["fetch_status"] != "ok":
            return {"status": res["fetch_status"], "reason": f"{res['reason']} ({url})"}
        raws.append(res["raw"])
    return _compare(track, baseline, raws)


def run_watch(
    group: str = "all",
    mode: str = "dry-run",
    simulate_watcher_id: str | None = None,
    simulate_file: pathlib.Path | None = None,
    report_path: pathlib.Path | None = None,
    repo_root: pathlib.Path = REPO,
    markdown_path: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Check every watcher in a group. A simulated file stands in for the watcher's first track."""
    watchers = load_watchers(group=group, repo_root=repo_root)
    manifest = load_manifest_rows(repo_root)
    if simulate_watcher_id and not (simulate_file and simulate_file.is_file()):
        raise FileNotFoundError(f"Simulated snapshot file not found: {simulate_file}")

    entries: list[dict[str, Any]] = []
    for w in watchers:
        entry: dict[str, Any] = {k: w[k] for k in ("watcher_id", "name", "group", "modality", "url", "expected_tier")}
        entry["tracks"] = []
        if "manual_check" in w:
            entry.update(status="check_by_hand", reason=w["manual_check"])
            entries.append(entry)
            continue
        for i, track in enumerate(w["tracks"]):
            simulated = simulate_file if w["watcher_id"] == simulate_watcher_id and i == 0 else None
            baseline = load_baseline(track, w["archive_subdir"], manifest, repo_root)
            result = _check_track(track, baseline, live=mode == "live", simulate_file=simulated)
            entry["tracks"].append(
                {
                    "label": track["label"],
                    "urls": track["urls"],
                    "baseline_paths": baseline["paths"],
                    "baseline_retrieved_at_utc": baseline["retrieved_at_utc"],
                    **result,
                }
            )
        worst = min(entry["tracks"], key=lambda t: STATUS_ORDER.index(t["status"]))
        entry.update(status=worst["status"], reason=worst["reason"])
        entries.append(entry)

    def count(status: str) -> int:
        return sum(1 for e in entries if any(t["status"] == status for t in e["tracks"]))

    changed_tiers = [e["expected_tier"] for e in entries if any(t["status"] == "changed" for t in e["tracks"])]
    report = {
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "group": group,
        "mode": mode,
        "watcher_count": len(entries),
        "changed_count": count("changed"),
        "blocked_count": count("blocked_human_required"),
        "error_count": count("error"),
        "mismatch_count": count("baseline_mismatch"),
        "manual_count": sum(1 for e in entries if e["status"] == "check_by_hand"),
        "recommended_tier": max(changed_tiers) if changed_tiers else None,
        "watchers": entries,
    }
    for path, text in (
        (report_path, json.dumps(report, indent=2) + "\n"),
        (markdown_path, render_markdown(report)),
    ):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    print(
        f"Atlas Watcher Fleet ({group}, mode={mode}): {len(entries)} watchers | changed={report['changed_count']} | "
        f"blocked={report['blocked_count']} | errors={report['error_count']} | "
        f"baseline mismatches={report['mismatch_count']} | by hand={report['manual_count']}"
    )
    if not ARCHIVE_INCLUDED:
        print("This compares sources with their archived files, which are not in this repository (see sources/README.md).")
    return report


def _code(text: str) -> str:
    """Quote text from an outside page so that GitHub shows it literally: no links, mentions or formatting."""
    return "`" + " ".join(text.replace("`", "'").split()) + "`"


def render_markdown(report: dict[str, Any]) -> str:
    """The report as a GitHub issue body."""
    sections = (
        ("changed", "Changed since the archived copy"),
        ("baseline_mismatch", "Archived copy does not match the page it should track"),
        ("blocked_human_required", "Site refused the check"),
        ("error", "Could not be checked"),
    )
    lines = [
        f"Checked {report['watcher_count']} sources on {report['checked_at_utc'][:10]}. "
        "Nothing in the archive or the dataset was changed.",
    ]
    naming = [
        f"{t['added_named_count']} in {e['name']}"
        for e in report["watchers"] for t in e["tracks"] if t.get("added_named_count")
    ]
    lines += ["", f"**New entries that name a product of the Atlas:** {', '.join(naming) or 'none'}."]
    for status, title in sections:
        found = [(e, t) for e in report["watchers"] for t in e["tracks"] if t["status"] == status]
        if not found:
            continue
        lines += ["", f"### {title} ({len(found)})", ""]
        for e, t in found:
            lines.append(f"- **{e['name']}**, {t['label']}: {_code(t['reason'])}")
            if t["baseline_paths"]:
                more = f" and {len(t['baseline_paths']) - 1} more" if len(t["baseline_paths"]) > 1 else ""
                saved = f", saved {t['baseline_retrieved_at_utc'][:10]}" if t["baseline_retrieved_at_utc"] else ""
                lines.append(f"  - Compared with `{t['baseline_paths'][0]}`{more}{saved}")
            for word, side in (("New", "added"), ("Gone", "removed")):
                named, count = t.get(f"{side}_named", []), t.get(f"{side}_named_count", 0)
                lines += [f"  - **{word}, names {', '.join(n['products'])}:** {_code(n['entry'])}" for n in named]
                if count > len(named):
                    lines.append(f"  - {count - len(named)} more like these are in the run's report.")
                lines += [f"  - {word}: {_code(item)}" for item in t.get(f"{side}_sample", [])]
    by_hand = [e for e in report["watchers"] if e["status"] == "check_by_hand"]
    if by_hand:
        lines += ["", "<details>", f"<summary>Not covered by this check, look by hand ({len(by_hand)})</summary>", ""]
        lines += [f"- [{e['name']}]({e['url']}): {e['reason']}" for e in by_hand]
        lines += ["", "</details>"]
    return "\n".join(lines)[:60_000] + "\n"
