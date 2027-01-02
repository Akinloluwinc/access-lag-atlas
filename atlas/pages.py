"""Build crawlable public pages from the exact JSON file the browser loads.

Every page is plain HTML that reads the same with scripts off. Each lag is printed with its plain label and
the reason for the label, because a figure that is copied without its caveat is the main way to misread the Atlas.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
import statistics
from collections import defaultdict
from html import escape as e
from pathlib import Path
from xml.etree import ElementTree as ET

from atlas import AUTHOR, CONTACT_EMAIL, REPO, REPO_URL
from atlas.words import (
    BOUND_EXPLAINED,
    cap,
    BOUND_WORDS,
    CAVEAT_WORDS,
    PRECISION_WORDS,
    ROLE_WORDS,
    SCOPE_EXPLAINED,
    scope_explained,
    SCOPE_WORDS,
    SEGMENT_WORDS,
    STATUS_WORDS,
    STEP_EXPLAINED,
    STEP_WORDS,
    fmt_interval,
    fmt_years,
    lag_words,
    plain,
    short_reason,
)

# Small editorial selection. A missing record never creates a placeholder URL.
FEATURED = (("len_inj", "NGA", "M6"), ("bdq", "ETH", "M6"), ("prevenar13", "GHA", "M3"))
MARKER = "<!-- atlas-generated -->"
# Pages that are written once here and never redrawn in the browser (web/js/app.js, COMPILED_ONLY).
GUIDES = ("/guide", "/about", "/data", "/methodology")
PAGE_ROOTS = ("/products", "/countries", "/evidence", *GUIDES)
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
STEPS = ("M1", "M2", "M3", "M4", "M5", "M6")
LAG_BADGE = {"clean": "badge-clean", "weak": "badge-weak", "bounded": "badge-bound",
             "excluded": "badge-excl", "open": "badge-neutral"}
# A median over fewer pairs than this is shown as a count, not a figure.
MIN_PAIRS = 5
TABLE_WORDS = {
    "milestones": "One row per product, country and step: the date, how precise it is, the source and the passage it was read from.",
    "lags": "One row per product, country and pair of steps: the lag in months as a low and a high end, with its label and the reason.",
    "caveats": "Why a date is a latest possible date, or is not counted.",
    "sources": "Every source: publisher, title, address, the day it was read, and the checksum of the saved copy.",
    "products": "The products the Atlas follows.",
    "countries": "The countries, with what a date in each national register means.",
    "lag_summary": "Medians for each product group and pair of steps, with the number of pairs behind each.",
    "findings": "The headline figures, each with the number of pairs it rests on.",
    "prices_annual": "Published prices by product and year.",
    "lag_prices": "For each product and country, the lag to rollout beside the published price.",
    "context_country": "Income, population and Gavi support phase of each country.",
    "decisions": "The project's method decisions, in the order they were taken.",
}


def public_path(path: str) -> str:
    """Netlify normalizes static directories. Preserve case on API identifiers."""
    return path.lower().rstrip("/") + "/" if path.startswith(PAGE_ROOTS) else path


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def _day(stamp: str) -> str:
    """'2027-01-02T03:04:19Z' as '2 January 2027'."""
    try:
        d = dt.date.fromisoformat(stamp[:10])
    except ValueError:
        return stamp[:10]
    return f"{d.day} {d.strftime('%B %Y')}"


def _inline(text: str, repo_url: str) -> str:
    """The inline marks METHODOLOGY.md uses: code, bold, italics, links and short formulas."""
    held: list[str] = []

    def hold(html: str) -> str:
        held.append(html)
        return f"\x00{len(held) - 1}\x00"

    text = re.sub(r"`([^`]+)`", lambda m: hold(f"<code>{e(m.group(1))}</code>"), text)
    text = re.sub(r"\$([^$]+)\$", lambda m: hold("<code>" + e(re.sub(r"\\text\{([^}]*)\}", r"\1", m.group(1))) + "</code>"), text)
    text = e(text, quote=False)

    def anchor(m: re.Match) -> str:
        label, url = m.group(1), m.group(2)
        if not url.startswith(("https://", "http://", "/", "#", "mailto:")):
            url = f"{repo_url}/blob/main/{url}"
        return f'<a href="{e(url)}">{label}</a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", anchor, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: held[int(m.group(1))], text)


def label_cells(html_text: str) -> str:
    """Give each cell of a table of three or more columns its column heading as `data-label`.

    On a phone a table row is laid out as a card, and a date with no heading beside it says nothing.
    """
    def one(table: re.Match) -> str:
        heads = [html.unescape(re.sub(r"<[^>]+>", "", h)).strip()
                 for h in re.findall(r"<th[^>]*>(.*?)</th>", table.group(0).split("</thead>")[0], flags=re.S)]
        if "</thead>" not in table.group(0) or len(heads) < 3:
            return table.group(0)
        head, body = table.group(0).split("</thead>", 1)

        def row(tr: re.Match) -> str:
            index = -1

            def cell(c: re.Match) -> str:
                nonlocal index
                index += 1
                if c.group(1) == "th" or index >= len(heads):
                    return c.group(0)
                return f'<td data-label="{html.escape(heads[index], quote=True)}"{c.group(2)}>'

            return re.sub(r"<(t[hd])\b([^>]*)>", cell, tr.group(0))

        return head + "</thead>" + re.sub(r"<tr\b.*?</tr>", row, body, flags=re.S)

    return re.sub(r"<table\b.*?</table>", one, html_text, flags=re.S)


def markdown_to_html(source: str, repo_url: str) -> str:
    """Enough Markdown for METHODOLOGY.md: headings, paragraphs, lists, tables, rules and display formulas."""
    out: list[str] = []
    lines = source.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif line.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>" + e("\n".join(block)) + "</code></pre>")
        elif line.startswith("$$"):
            out.append('<pre class="formula"><code>' + e(line.strip("$ ")) + "</code></pre>")
            i += 1
        elif re.fullmatch(r"-{3,}", line.strip()):
            out.append("<hr>")
            i += 1
        elif m := re.match(r"(#{1,6}) (.*)", line):
            level = min(len(m.group(1)) + 1, 6)  # the page already has its own h1
            slug = re.sub(r"[^a-z0-9]+", "-", re.sub(r"`|\([^)]*\)", "", m.group(2)).lower()).strip("-")
            out.append(f'<h{level} id="{slug}">{_inline(m.group(2), repo_url)}</h{level}>')
            i += 1
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in re.split(r"(?<!\\)\|", lines[i].strip().strip("|"))])
                i += 1
            head, body = rows[0], [r for r in rows[1:] if not all(re.fullmatch(r":?-+:?", c) for c in r)]
            out.append('<div class="matrix-wrap" tabindex="0"><table><thead><tr>'
                       + "".join(f"<th>{_inline(c, repo_url)}</th>" for c in head) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{_inline(c, repo_url)}</td>" for c in r) + "</tr>" for r in body)
                       + "</tbody></table></div>")
        elif re.match(r"(?:[-*]|\d+\.) ", line):
            tag = "ol" if line[0].isdigit() else "ul"
            items = []
            while i < len(lines) and (re.match(r"(?:[-*]|\d+\.) ", lines[i]) or (lines[i].startswith("  ") and lines[i].strip())):
                if re.match(r"(?:[-*]|\d+\.) ", lines[i]):
                    items.append(re.sub(r"^(?:[-*]|\d+\.) ", "", lines[i]))
                else:
                    items[-1] += " " + lines[i].strip()
                i += 1
            out.append(f"<{tag}>" + "".join(f"<li>{_inline(x, repo_url)}</li>" for x in items) + f"</{tag}>")
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not re.match(r"#{1,6} |\||```|\$\$|(?:[-*]|\d+\.) ", lines[i]):
                para.append(lines[i])
                i += 1
            html = "<br>".join(_inline(x.rstrip(), repo_url) for x in para) if any(x.endswith("  ") for x in para[:-1]) \
                else _inline(" ".join(x.strip() for x in para), repo_url)
            out.append(f"<p>{html}</p>")
    return "\n".join(out)


def write_pages(out: Path) -> None:
    raw = (out / "atlas_bundle.json").read_bytes()
    b = json.loads(raw)
    digest = hashlib.sha256(raw).hexdigest()
    # Keep static response identity tied to the exact bundle served by this build.
    headers = out / "_headers"
    template = headers.read_text(encoding="utf8")
    for field in ("dataset_version", "built_at_utc"):
        value = b[field]
        if not re.fullmatch(r"[A-Za-z0-9_.:+-]+", value):
            raise ValueError(f"Invalid header value for {field}")
        template = template.replace("{{" + field + "}}", value)
    headers.write_text(template.replace("{{bundle_sha256}}", digest), encoding="utf8")
    t = b["tables"]
    origin = b["canonical_url"].rstrip("/")
    repo_url = b["repo_url"].rstrip("/")
    doi_url = "https://doi.org/" + b["doi"]
    shell = (out / "index.html").read_text(encoding="utf8")
    if MARKER in shell:
        raise ValueError("Refresh the web template before generating static pages")
    contact = f'<a href="mailto:{e(CONTACT_EMAIL)}">{e(CONTACT_EMAIL)}</a>'
    missing = out / "404.html"
    missing.write_text(missing.read_text(encoding="utf8").replace("{{contact_link}}", contact), encoding="utf8")

    # A build whose data no archive holds says so on every page, and never passes as the archived version.
    preview = b.get("release_match") == "preview"
    archived = b.get("archived_release") or {}
    version = b["dataset_version"]
    built_day = _day(b["built_at_utc"])
    label = (f"preview after version {version}, built {b['built_at_utc'][:10]}, not archived" if preview
             else f"version {version}, built {b['built_at_utc'][:10]}")
    build_note = ""
    if preview:
        build_note = (f'<p class="build-note" role="note"><strong>Preview build of {e(built_day)}.</strong> '
                      'Not yet archived, so it can change. <span class="build-note-more">The latest release you can '
                      f'cite from the archive is {e(str(archived.get("version", version)))}, which covers '
                      f'{e(str(archived.get("products", "fewer")))} of the products and '
                      f'{e(str(archived.get("countries", "fewer")))} of the countries shown here. </span>'
                      '<a href="/guide/#cite">How to cite</a></p>')
    shell = (shell.replace("{{contact_link}}", contact)
             .replace("{{build_note}}", build_note)
             .replace("{{product_count}}", str(len(t["products"])))
             .replace("{{country_count}}", str(len(t["countries"])))
             .replace("{{dataset_version}}", e(("Preview after version " if preview else "Version ") + version)))
    products = {r["product_id"]: r for r in t["products"]}
    countries = {r["iso3"]: r for r in t["countries"]}
    pname = {k: r["display_name"] for k, r in products.items()}
    cname = {k: r["name"] for k, r in countries.items()}
    sources = {r["source_id"]: r for r in t["sources"]}

    def key(r):
        return r["product_id"], r["iso3"] or "", r["milestone_code"]

    milestones = {key(m): m for m in t["milestones"]}
    caveats = defaultdict(list)
    for row in t["caveats"]:
        caveats[key(row)].append(row)
    lags = {(r["product_id"], r["iso3"], r["segment"]): r for r in t["lags"]}
    pair_lags = defaultdict(list)
    for r in t["lags"]:
        pair_lags[r["product_id"], r["iso3"]].append(r)
    featured = {k: "/evidence/" + "/".join(k) for k in FEATURED
                if k in milestones and milestones[k]["status"] == "found"}
    dated = {(pid, iso, code) for (pid, iso, code), m in milestones.items()
             if iso and m["status"] == "found" and m["date"] and code in ("M3", "M4", "M5", "M6")}
    observed = sorted({(pid, iso) for pid, iso, _ in dated})  # one page for each of these pairs
    has_page = set(observed)
    sitemap = ET.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    generated = set()
    identity = (("Preview build, not archived" if preview else f"Version {e(version)}")
                + f' · built {e(b["built_at_utc"])} · engine {e(b["engine_version"])}')

    # The JS-only routes must not advertise a different snapshot while loading.
    shell = shell.replace("Loading corpus…", identity)
    spa = shell.replace('<main id="app-root"', f'<main data-bundle="{digest}" id="app-root"')
    spa = spa.replace("</head>", '<meta name="robots" content="noindex" /></head>')
    (out / "spa.html").write_text(spa, encoding="utf8")

    creator = {"@type": "Person", "name": AUTHOR["name"], "sameAs": AUTHOR["orcid"]}
    whole = {"@type": "Dataset", "name": "Access Lag Atlas", "identifier": "sha256:" + digest,
             "url": origin + "/", "sameAs": doi_url}

    def page(path, title, description, content, dataset=True, schema=None):
        if not re.fullmatch(r"/(?:[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*)?", path):
            raise ValueError(path)
        path = public_path(path)
        url = origin + path
        heading = title
        title += " | Access Lag Atlas"
        metadata = [f'<title>{e(title)}</title>', f'<link rel="canonical" href="{e(url)}" />']
        for name, value in (("description", description), ("og:title", title), ("og:url", url),
                            ("og:description", description), ("twitter:title", title),
                            ("twitter:description", description)):
            attr = "property" if name.startswith("og:") else "name"
            metadata.append(f'<meta {attr}="{name}" content="{e(value)}" />')
        if dataset or schema:
            schema = schema or {"@context": "https://schema.org", "@type": "Dataset", "name": title,
                                "description": description, "url": url, "version": label,
                                "license": LICENSE_URL, "isAccessibleForFree": True, "creator": [creator],
                                "maintainer": {"@type": "Organization", "name": "Access Lag Atlas Contributors",
                                               "email": CONTACT_EMAIL},
                                "isPartOf": whole}
            safe = json.dumps(schema, ensure_ascii=False).replace("<", "\\u003c")
            metadata.append(f'<script type="application/ld+json">{safe}</script>')
        html = re.sub(r'^  (?:<title>|<link rel="canonical"|<meta (?:name|property)="(?:description|og:title|og:url|og:description|twitter:title|twitter:description)").*\n',
                      "", shell, flags=re.M)
        metadata.append("<noscript><style>.topbar-actions { display: none; }</style></noscript>")
        html = html.replace("</head>", "\n".join(metadata) + "\n</head>")
        start = html.index('>', html.index('<main id="app-root"')) + 1
        html = (html[:start] + MARKER + f'<section class="panel snapshot" data-sha256="{digest}" data-path="{e(path)}">'
                f'<h1>{e(heading)}</h1><p class="snapshot-lead">{e(description)}</p>{label_cells(content)}'
                f'<p class="snapshot-identity">{identity} · bundle SHA-256 <code>{digest}</code></p></section>\n  '
                + html[html.index("</main>", start):])
        dest = out / path[1:] / "index.html"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(html, encoding="utf8")
        generated.add(dest)
        ET.SubElement(ET.SubElement(sitemap, "url"), "loc").text = url

    def link(path, label):
        return f'<a href="{e(public_path(path))}">{e(label)}</a>'

    def pair_path(pid, iso):
        return f"/products/{pid}/{iso}".lower() + "/"

    def evidence_href(k):
        """Where a date leads: the page of its pair when there is one, otherwise the API record."""
        pid, iso, code = k
        if (pid, iso) in has_page:
            return f"{pair_path(pid, iso)}#{code.lower()}"
        query = f"?iso3={iso}" if iso else ""
        return f"/v1/provenance/{pid}/{code}{query}"

    def caveat_labels(k):
        return sorted({CAVEAT_WORDS.get(c["caveat"], plain(c["caveat"])) for c in caveats[k]})

    def date_cell(k):
        """A date with its caveat label, or in words why there is none."""
        m = milestones.get(k)
        if not m:
            return "—"
        if m["status"] != "found":
            words = (ROLE_WORDS.get(m["role"]) if k[2] == "M6" else None) or STATUS_WORDS.get(m["status"], plain(m["status"]))
            return f'<span class="lag-none">{e(words)}</span>'
        notes = "".join(f'<div class="lag-reason">{e(x)}</div>' for x in caveat_labels(k))
        scope = (f'<div class="lag-reason">{e(SCOPE_WORDS.get(m["m6_scope"], plain(m["m6_scope"])))}</div>'
                 if k[2] == "M6" and m["m6_scope"] else "")
        return f'<a href="{e(evidence_href(k))}">{e(m["date"])}</a>' + scope + notes

    def figure_html(w):
        """A lag that is not counted, or whose direction is unknown, has a label and no figure."""
        return "" if w["figure"] == "—" else f'<span class="lag-figure">{e(w["figure"])}</span> '

    def lag_html(row):
        """The figure, its plain label and the reason, always together."""
        w = lag_words(row)
        if w["kind"] == "none":
            return f'<span class="lag-none">{e(w["label"])}</span>'
        reason = f'<div class="lag-reason">{e(w["reason"])}</div>' if w["reason"] else ""
        return (figure_html(w) + f'<span class="badge {LAG_BADGE[w["kind"]]}">{e(w["label"])}</span>{reason}')

    def headline(pid, iso):
        """Biologics have no national-programme rollout figure, so their headline ends at registration."""
        segment = "approval_to_registration" if products[pid]["modality"] == "biologic" else "Total"
        return segment, lags.get((pid, iso, segment))

    legend = ('<p class="table-legend">Each lag is shown with its label and the reason for it. '
              '<strong>No caveat</strong>: both dates stand as reported. <strong>At most</strong> (≤) and '
              '<strong>at least</strong> (≥): one date is only a latest possible date. <strong>Not counted</strong>: '
              'a date is too uncertain to use. A step with no date means the Atlas found no public source, not '
              'that the step did not happen. A rollout is a programme event and does not show that a person could '
              f'get the product. {link("/guide", "How to read the Atlas")}</p>')

    def table(rows, heading):
        lines = []
        for pid, iso, name in rows:
            segment, row = headline(pid, iso)
            note = ' <span class="lag-reason">to registration</span>' if segment != "Total" and row and row["status"] == "computed" else ""
            dates = "".join(f'<td>{date_cell((pid, iso, code))}</td>' for code in ("M3", "M4", "M5", "M6"))
            more = f' <a class="pair-link" href="{e(pair_path(pid, iso))}">all dates and sources</a>' if (pid, iso) in has_page else ""
            lines.append(f'<tr><th scope="row">{name}{more}</th><td>{lag_html(row)}{note}</td>{dates}</tr>')
        return (legend + '<div class="matrix-wrap" tabindex="0"><table><caption>Dates and lag</caption>'
                f'<thead><tr><th>{heading}</th><th>First approval to rollout: lag, label and reason</th>'
                '<th>Registration (M3)</th><th>Financing (M4)</th><th>Delivery (M5)</th><th>Rollout (M6)</th></tr></thead><tbody>'
                + "\n".join(lines) + "</tbody></table></div>"
                '<p><a href="/csv/milestones.csv">Download every date (CSV)</a> · '
                '<a href="/csv/lags.csv">Download every lag (CSV)</a></p>')

    # ---- home, and the two lists
    highlights = "<ul>" + "".join(
        "<li>" + link(path, f"{pname[p]} · {cname[i]} · {STEP_WORDS[code]}") + "</li>"
        for (p, i, code), path in featured.items()) + "</ul>"
    # How many lags without a caveat, from first approval to rollout, the best documented country has in one product group.
    per_country: dict[tuple[str, str], int] = {}
    for r in t["lags"]:
        if r["segment"] == "Total" and r["status"] == "computed" and not r["bound"]:
            per_country[(r["iso3"], r["modality"])] = per_country.get((r["iso3"], r["modality"]), 0) + 1
    few_per_country = (f"from first approval to rollout, no country has more than {max(per_country.values(), default=0)} lags "
                       "without a caveat in one product group, and they are for different products")
    directories = []
    for group, names in (("products", pname), ("countries", cname)):
        entries = "<ul>" + "".join("<li>" + link(f"/{group}/{k}", f"{name} ({k})") + "</li>"
                                   for k, name in sorted(names.items(), key=lambda pair: pair[1])) + "</ul>"
        directories.append(f"<h2>{group.title()}</h2>{entries}")
        note = (f"<p>In alphabetical order. The Atlas gives no median and no rank for a country: {few_per_country}.</p>"
                if group == "countries" else
                "<p>The project chose these products. They are not a sample of all health products.</p>")
        page("/" + group, group.title(), f"Browse {len(names)} tracked {group} and their dated milestones.", note + entries, False)
    both = sum((p, i, "M3") in dated and (p, i, "M6") in dated for p, i in observed)

    def clean(rows):
        rows = [r for r in rows if r["status"] == "computed" and not r["bound"]]
        return (_median([r["lag_low_months"] for r in rows]), _median([r["lag_high_months"] for r in rows]), len(rows))

    totals = [r for r in t["lags"] if r["segment"] == "Total"]
    vax = clean([r for r in totals if r["modality"] == "vaccine" and r["role"] == "first_introduction"])
    med = clean([r for r in totals if r["modality"] == "medicine" and r["m6_scope"] == "national_programme"])
    computed = [r for r in totals if r["status"] == "computed"]
    firm = sum(not r["bound"] for r in computed)
    vax_pilots = sum(r["modality"] == "vaccine" and r["role"] == "first_introduction" and r["status"] == "computed"
                     and not r["bound"] and r["m6_scope"] == "ministry_pilot" for r in totals)
    # DEC-2026-12-25-01: the median of completed introductions is quoted beside the figure that counts waiting countries.
    waiting = {f["group"]: f for f in t["findings"] if f["figure"] == "total_M1_to_M6_counting_waiting"}
    wait_all = waiting.get("all vaccine types")
    wait_no_mena = waiting.get("all vaccine types except meningococcal A")
    waiting_note = ""
    if wait_all and wait_no_mena:
        waiting_note = (
            f"<li><strong>Vaccines, counting countries that still wait:</strong> "
            f"{fmt_interval(wait_all['median_low_months'], wait_all['median_high_months'])} "
            f"({fmt_interval(wait_no_mena['median_low_months'], wait_no_mena['median_high_months'])} without meningococcal A), "
            f"an estimate that counts the {wait_all['waiting']} cases where a country has not yet introduced a vaccine type. "
            "The median above counts completed introductions only, so quote the two together.</li>")

    def typical(name, what, figures):
        lo, hi, n = figures
        if n < MIN_PAIRS:
            return f"<li><strong>{name}:</strong> too few {what} without a caveat for a median ({n}).</li>"
        return (f"<li><strong>{name}:</strong> {fmt_years(lo, hi)} from first approval to rollout in the typical case "
                f"(median {fmt_interval(lo, hi)} over {n} {what} with no caveat).</li>")

    summary = ("<h2>What the Atlas shows</h2><ul>"
               + typical("Vaccines", "first introductions", vax)
               + waiting_note
               + typical("Medicines", "national programmes", med)
               + f"<li><strong>How firm the figures are:</strong> {firm} of {len(computed)} lags from first approval to "
               "rollout carry no caveat. The others are marked at most, at least or not counted, each with its reason.</li>"
               "<li><strong>Review:</strong> nobody outside the project has reviewed the figures yet.</li></ul>"
               f"<p>Of {len(products) * len(countries)} product–country pairs, "
               f"{len(observed)} have at least one M3–M6 date and {both} have both registration "
               "and rollout dates. Reported rollout does not establish individual access. A missing date means no "
               "public source was found.</p>"
               f'<p>{link("/guide", "How to read the Atlas")} · {link("/methodology", "Method")} · '
               f'{link("/data", "Download the data")} · {link("/about", "About")}</p>')
    downloads = [{"@type": "DataDownload", "encodingFormat": "text/csv", "contentUrl": f"{origin}/csv/{name}.csv",
                  "name": f"{name}.csv"} for name in ("milestones", "lags", "caveats", "sources")]
    downloads += [{"@type": "DataDownload", "encodingFormat": "application/vnd.sqlite3", "contentUrl": f"{origin}/atlas.sqlite",
                   "name": "atlas.sqlite"},
                  {"@type": "DataDownload", "encodingFormat": "application/json", "contentUrl": f"{origin}/atlas_bundle.json",
                   "name": "atlas_bundle.json"}]
    home_text = (f"Explore milestones for {len(products)} products in {len(countries)} countries in this selection. "
                 "Missing evidence does not establish non-introduction.")
    dataset = {"@context": "https://schema.org", "@type": "Dataset", "name": "Access Lag Atlas",
               "alternateName": "From approval to programme rollout",
               "description": ("Dated steps from a health product's first approval to its registration, financing, "
                               f"delivery and programme rollout, for {len(products)} vaccines, medicines, diagnostics "
                               f"and biologics in {len(countries)} countries. Each date names its source and the passage "
                               "it was read from. Figures have not been reviewed outside the project."),
               "url": origin + "/", "version": label, "dateModified": b["built_at_utc"],
               "license": LICENSE_URL, "isAccessibleForFree": True, "identifier": [doi_url, "sha256:" + digest],
               "sameAs": doi_url, "creator": [creator],
               "maintainer": {"@type": "Organization", "name": "Access Lag Atlas Contributors", "email": CONTACT_EMAIL},
               "keywords": ["access to medicines", "vaccine introduction", "regulatory approval", "WHO prequalification",
                            "national registration", "global health"],
               "distribution": downloads}
    page("/", "From approval to programme rollout", home_text,
         summary + "<h2>Three examples</h2>" + highlights + "".join(directories), schema=dataset)

    # ---- one page per product and per country
    def worldwide(p, code):
        m = milestones.get((p, "", code))
        if not m or m["status"] != "found":
            return f'{cap(STEP_WORDS[code])} ({code}): no date found.'
        notes = "; ".join(caveat_labels((p, "", code)))
        return (f'{cap(STEP_WORDS[code])} ({code}): <a href="{e(evidence_href((p, "", code)))}">{e(m["date"])}</a>'
                + (f" ({e(notes)})" if notes else "") + ".")

    for p, product in pname.items():
        intro = f'<p>{worldwide(p, "M1")} {worldwide(p, "M2")}</p>'
        rows = [(p, i, link("/countries/" + i, name)) for i, name in cname.items()]
        page("/products/" + p, product, f"Registration, financing, delivery and rollout dates for {product} by country.",
             intro + table(rows, "Country"))
    for i, country in cname.items():
        rows = [(p, i, link("/products/" + p, name)) for p, name in pname.items()]
        n = {code: sum((p, i, code) in dated for p in pname) for code in ("M3", "M6")}
        any_date = sum((p, i) in has_page for p in pname)
        counts = (f"<p>Of {len(pname)} products, {any_date} have at least one dated step in {e(country)}: "
                  f"{n['M6']} have a rollout date and {n['M3']} a registration date. The Atlas gives no median for a "
                  f"country: {few_per_country}. A product with no date "
                  "may still be registered or in use.</p>")
        page("/countries/" + i, f"{country} ({i})", f"Product milestones in {country}, including reported precision and caveats.",
             counts + table(rows, "Product"))

    # ---- one page per product in a country
    def source_html(m):
        src = sources.get(m["source_id"], {})
        title = src.get("title") or m["source_id"]
        url = src.get("url") or ""
        named = f'<a href="{e(url)}">{e(title)}</a>' if url.startswith(("https://", "http://")) else e(title)
        read = f', read {e(src["retrieved_on"])}' if src.get("retrieved_on") else ""
        return f'{e(src.get("publisher") or "")}{": " if src.get("publisher") else ""}{named}{read} <span class="lag-reason">{e(m["source_id"])}</span>'

    def step_row(pid, iso, code):
        k = (pid, "" if code in ("M1", "M2") else iso, code)
        m = milestones.get(k)
        where = "worldwide" if code in ("M1", "M2") else cname[iso]
        head = f'<th scope="row" id="{code.lower()}">{e(cap(STEP_WORDS[code]))} ({code})<div class="lag-reason">{e(where)}</div></th>'
        if not m:
            return f"<tr>{head}<td>no record</td><td></td><td></td></tr>"
        if m["status"] != "found":
            words = (ROLE_WORDS.get(m["role"]) if code == "M6" else None) or STATUS_WORDS.get(m["status"], plain(m["status"]))
            return (f'<tr>{head}<td><span class="lag-none">{e(words)}</span></td><td></td>'
                    f'<td>{e(m["notes"])}</td></tr>')
        date = (f'<strong>{e(m["date"])}</strong><div class="lag-reason">{e(PRECISION_WORDS.get(m["date_precision"], m["date_precision"]))}'
                + (f' · confidence {e(m["confidence"])}' if m["confidence"] else "") + "</div>")
        if code == "M6" and m["m6_scope"]:
            date += f'<div class="lag-reason">rollout type: {e(SCOPE_WORDS.get(m["m6_scope"], plain(m["m6_scope"])))}</div>'
        if code == "M3" and m["regulatory_pathway"]:
            date += f'<div class="lag-reason">route: {e(plain(m["regulatory_pathway"]))}</div>'
        notes = "".join(
            f'<p><span class="badge {"badge-excl" if c["caveat"] == "exclude" else "badge-bound"}">'
            f'{e(CAVEAT_WORDS.get(c["caveat"], plain(c["caveat"])))}</span> {e(c["reason"])}'
            + (f' <span class="lag-reason">Applies to: {e(c["segments"])}.</span>' if c["segments"] else "") + "</p>"
            for c in caveats[k]) or '<span class="lag-none">none</span>'
        more = f'<p class="lag-reason">{e(m["notes"])}</p>' if m["notes"] else ""
        return (f'<tr>{head}<td>{date}</td><td>{notes}</td>'
                f'<td><blockquote>{e(m["evidence"])}</blockquote><p>{source_html(m)}</p>{more}</td></tr>')

    for pid, iso in observed:
        product, country = pname[pid], cname[iso]
        segment, row = headline(pid, iso)
        w = lag_words(row)
        m6 = milestones.get((pid, iso, "M6"))
        scope = m6["m6_scope"] if m6 and m6["status"] == "found" else ""
        span = SEGMENT_WORDS[segment]
        if w["kind"] == "none":
            lead = f"<strong>From {span}:</strong> no figure, because {e(w['label'])}."
        else:
            lead = (f'<strong>From {span}:</strong> ' + figure_html(w) +
                    f'<span class="badge {LAG_BADGE[w["kind"]]}">{e(w["label"])}</span>'
                    + (f" {e(w['reason'])}" if w["reason"] else ""))
        if scope:
            lead += (f" The rollout on record is: <strong>{e(SCOPE_WORDS.get(scope, plain(scope)))}</strong>. "
                     f"{e(scope_explained(scope, pid))}")
        steps = "".join(step_row(pid, iso, code) for code in STEPS)
        between = "".join(
            f'<tr><th scope="row">{e(cap(SEGMENT_WORDS.get(r["segment"], plain(r["segment"]))))}'
            f'<div class="lag-reason">{e(r["from_code"])} to {e(r["to_code"])}</div></th><td>{lag_html(r)}</td></tr>'
            for r in pair_lags[pid, iso] if r["status"] in ("computed", "open"))
        see = [link(f"/v1/pairs/{pid}/{iso}", "This pair as JSON"), link("/products/" + pid, f"{product} in every country"),
               link("/countries/" + iso, f"Every product in {country}")]
        see += [link(path, f"Evidence page for the {STEP_WORDS[code]} date") for (p, i, code), path in featured.items()
                if (p, i) == (pid, iso)]
        url = origin + pair_path(pid, iso)
        description = (f"Every dated step for {product} in {country}, from first approval to rollout, with the lag, "
                       "its caveat and the source of each date.")
        page(f"/products/{pid}/{iso}", f"{product} in {country}", description,
             f'<p class="pair-lead">{lead}</p>'
             '<p>A rollout is a programme event. It does not show that any one person could get the product, or how many did. '
             'A step with no date means the Atlas found no public source for it.</p>'
             '<h2>The six steps</h2><div class="matrix-wrap" tabindex="0"><table class="steps"><thead><tr><th>Step</th><th>Date</th>'
             f'<th>Caveat</th><th>Passage and source</th></tr></thead><tbody>{steps}</tbody></table></div>'
             + (f'<h2>Lags between the steps</h2><p>Quote a lag with its label. "≤ 60 months" is not "60 months".</p>'
                f'<div class="matrix-wrap" tabindex="0"><table><thead><tr><th>From and to</th><th>Lag, label and reason</th></tr></thead>'
                f'<tbody>{between}</tbody></table></div>' if between else "")
             + f'<h2>Cite this page</h2><p>Access Lag Atlas ({e(label)}). {e(product)} in {e(country)}. {e(url)} · {e(doi_url)}</p>'
             + "<p>" + " · ".join(see) + "</p>")

    # ---- three worked examples
    def related_intervals(pid, iso, code):
        # Keep the precision endpoints distinct from the conservative inequality.
        lines = []
        for row in t["lags"]:
            if (row["product_id"], row["iso3"]) != (pid, iso) or row["status"] != "computed":
                continue
            if code not in (row["from_code"], row["to_code"]):
                continue
            lo, hi = row["lag_low_months"], row["lag_high_months"]
            endpoints = f"{lo:.1f}..{hi:.1f}" if lo != hi else f"{lo:.1f}"
            words = {"upper_bound": f"≤ {hi:.1f} months", "lower_bound": f"≥ {lo:.1f} months",
                     "excluded": "not counted", "unknown_bound": "direction unknown",
                     "": f"{endpoints} months"}[row["bound"]]
            precision = f" (reported endpoints {endpoints})" if row["bound"] in ("upper_bound", "lower_bound") else ""
            lines.append(f'<li>{e(row["from_code"])} → {e(row["to_code"])} · {words}{precision}</li>')
        return '<h2>Related intervals</h2><ol>' + "".join(lines) + "</ol>" if lines else ""

    for k, path in featured.items():
        p, i, code = k
        m = milestones[k]
        src = sources[m["source_id"]]
        api = f"/v1/provenance/{p}/{code}?iso3={i}"
        source = link(src["url"], src["title"]) if src["url"].startswith(("https://", "http://")) else e(src["title"])
        notes = "".join(f'<p><span class="badge badge-bound">{e(CAVEAT_WORDS.get(c["caveat"], plain(c["caveat"])))}</span> '
                        f'{e(c["reason"])}</p>' for c in caveats[k])
        scope = f' · {e(SCOPE_WORDS.get(m["m6_scope"], plain(m["m6_scope"])))}' if code == "M6" and m["m6_scope"] else ""
        digest_note = (f'<p>SHA-256 of the project\'s saved copy <code>{e(src["sha256"])}</code>. The checksum names a file. '
                       'The saved files belong to their publishers and are not public.</p>' if src["sha256"]
                       else f'<p>This source is a register saved as a folder of files. The checksum of each file is listed in '
                            f'<a href="{e(REPO_URL)}/blob/main/sources/manifest.csv">the source manifest</a>. '
                            'The saved files belong to their publishers and are not public.</p>'
                       if src.get("archive_status") == "archived_dir" else "")
        page(path, f"{pname[p]} in {cname[i]} · {STEP_WORDS[code]} ({code})",
             f"Source and dating limits for {pname[p]} in {cname[i]}. A latest possible date means the step happened on or before it.",
             f'<p><strong>{e(m["date"])}</strong> ({e(PRECISION_WORDS.get(m["date_precision"], m["date_precision"]))}){scope}</p>{notes}'
             f'<blockquote>{e(m["evidence"])}</blockquote>'
             f'<p>{e(src["publisher"])} · {source} · {e(m["source_id"])}</p>{digest_note}'
             + related_intervals(p, i, code) + "<p>" + link(api, "Current API record") + " · "
             + link(f"/products/{p}/{i}", f"Every step for {pname[p]} in {cname[i]}") + " · "
             + link("/products/" + p, f"{pname[p]} in every country") + "</p>", False)

    # ---- how to read it, about, data, method
    def rows_of(pairs):
        return "".join(f"<tr><th scope=\"row\">{e(a)}</th><td>{e(b_)}</td></tr>" for a, b_ in pairs)

    labels = [("No caveat", BOUND_EXPLAINED[""] + " The figure can still be a range, because some sources give only a month or a year."),
              ("At most (≤)", BOUND_EXPLAINED["upper_bound"]), ("At least (≥)", BOUND_EXPLAINED["lower_bound"]),
              ("Direction unknown", BOUND_EXPLAINED["unknown_bound"]), ("Not counted", BOUND_EXPLAINED["excluded"]),
              ("Not yet introduced (+)", "The country had not introduced the product when the latest data ended, so the wait is still running."),
              ("No date found", "The Atlas found no public source. It does not mean the step did not happen.")]
    cite = (f"{b['citation_authors']['apa']}. ({b['built_at_utc'][:4] if preview else b['release_date'][:4]}). Access Lag Atlas "
            f"({label[0].upper()}{label[1:]}) [Data set]. "
            + (f"{origin}. Archived release {archived.get('version', '')}: {doi_url}" if preview else f"Zenodo. {doi_url}"))
    guide = (
        "<h2>What the Atlas measures</h2>"
        "<p>For each product in each country, the Atlas records up to six dated steps between the product's first approval "
        "anywhere and its use in that country's public programme. A lag is the time between two steps, in months.</p>"
        '<div class="matrix-wrap" tabindex="0"><table><thead><tr><th>Step</th><th>What it is</th></tr></thead><tbody>'
        + rows_of((f"{cap(STEP_WORDS[c])} ({c})", STEP_EXPLAINED[c]) for c in STEPS) + "</tbody></table></div>"
        "<h2>How to read a lag</h2>"
        "<p>A lag comes with a label, and the label is part of the figure. Quote them together: “at most 60 months” "
        "is a different claim from “60 months”.</p>"
        '<div class="matrix-wrap" tabindex="0"><table><thead><tr><th>Label</th><th>What it means</th></tr></thead><tbody>'
        + rows_of(labels) + "</tbody></table></div>"
        "<p>Many lags are ranges, such as 84.8 to 96.7 months. The range comes from the precision of the dates, and both ends are possible.</p>"
        "<h2>What a rollout is, and is not</h2>"
        "<p>The last step is the first use in a public programme. That can be four different things, and the Atlas names which:</p>"
        '<div class="matrix-wrap" tabindex="0"><table><thead><tr><th>Rollout type</th><th>What it is</th></tr></thead><tbody>'
        + rows_of((cap(SCOPE_WORDS[k]), SCOPE_EXPLAINED[k]) for k in SCOPE_WORDS) + "</tbody></table></div>"
        "<p>For the TB medicines bedaquiline, delamanid and pretomanid the type is set by numbers: national programme from the "
        "first year in which a country told WHO of at least 10 patients started on the medicine, ministry pilot where it "
        "reported fewer or gave no number.</p>"
        "<p>A rollout date is a programme event. It does not show that any one person could get the product, how many people "
        "did, or that supply lasted. For medicines, diagnostics and biologics the headline median counts national programmes "
        f"only. For vaccines it counts first introductions of a brand, {vax_pilots} of which "
        f"{'was a ministry pilot' if vax_pilots == 1 else 'were ministry pilots'}; the overview says so beside the figure.</p>"
        "<h2>Medians</h2>"
        "<p>A median uses only lags with no caveat, and says how many product–country pairs it rests on. "
        f"Under {MIN_PAIRS} pairs the site shows the count and no median. The one exception is the line on the Trends page, "
        "which joins the median of each approval year however few lags that year has. "
        "The vaccine headline counts first introductions of a brand. "
        "The medicine headline counts national programmes. Countries that still wait for a product are not in a median of completed "
        "lags, which makes such a median look shorter than the wait really is; the overview gives a second figure that counts them.</p>"
        "<h2>Why there is no country ranking</h2>"
        f"<p>{cap(few_per_country)}. "
        "A country median would mostly reflect which products happen to be documented there. The country pages therefore say "
        "what is documented, and list every product with its own label.</p>"
        "<h2>What the Atlas does not show</h2><ul>"
        "<li>The products and countries were chosen by the project. They are not a sample, so a median describes this selection only.</li>"
        "<li>It uses public sources only. A date that exists only in a record that is not public is missing here.</li>"
        "<li>It records when steps happened, not why. A pattern between price, funding or route and lag is not a cause.</li>"
        "<li>Nobody outside the project has reviewed the figures yet.</li></ul>"
        '<h2 id="cite">How to cite</h2>'
        + ("<p>This site shows a preview build. Its data are newer than the latest archived release and can change, so say "
           f"which build you used: the build date is in the citation. To cite a fixed release, use version {e(str(archived.get('version', version)))} "
           f'from the archive at <a href="{e(doi_url)}">{e(doi_url)}</a>, which holds fewer products and countries than this site.</p>'
           if preview else f'<p>This site shows the archived release. Its files are at <a href="{e(doi_url)}">{e(doi_url)}</a>.</p>')
        + f"<p>{e(cite)}</p>"
        "<p>With a figure, give the two steps it runs between, its label, the rollout type and the number of pairs.</p>"
        "<h2>For AI agents</h2>"
        "<p>Three rules keep a figure true when it is passed on: name the two steps, keep the label, name the rollout type. "
        f'For one product in one country, ask {link("/v1/pairs/bdq/KEN", "/v1/pairs/{product}/{country}")} or the MCP tool '
        "<code>get_pair</code>: the answer carries the lag, its label, the reason, the rollout type, the passage and a citation. "
        f'{link("/data", "All ways to get the data")}</p>')
    page("/guide", "How to read the Atlas",
         "What the six steps are, what the label beside each lag means, what a rollout does and does not show, and how to cite a figure.",
         guide, False)

    about = (
        "<h2>What this is</h2>"
        f"<p>The Access Lag Atlas records how long {len(pname)} essential vaccines, medicines, diagnostics and biologics took "
        f"to go from their first approval to registration, financing, delivery and programme rollout in {len(cname)} countries "
        "in Africa, Asia and Latin America. It is built from public sources, and it is free to use.</p>"
        "<h2>Who makes it</h2>"
        f'<p>{e(AUTHOR["name"])} (<a href="{e(AUTHOR["orcid"])}">ORCID</a>) and contributors. Much of the collecting and checking '
        "is done by AI agents that work under written rules. Nothing goes public before that person has approved it, and a change to the method needs that person's approval. "
        f'The rules are public: <a href="{e(repo_url)}/blob/main/AGENTS.md">how the agents work</a> and the {link("/methodology", "method")}.</p>'
        "<h2>How a date gets in</h2>"
        "<p>Each date names its source and quotes the passage it was read from. The project saves a copy of each source and records "
        "its checksum. Those copies belong to their publishers and are not public, so the check a reader can make is against the "
        "source link and the quoted passage. Where a source supports only a latest possible date, the date is marked and every lag "
        "that uses it is marked too.</p>"
        "<h2>What has not been done</h2>"
        "<p>Nobody outside the project has reviewed the figures yet. The products and countries are a selection, not a sample. "
        f'{link("/guide", "How to read the Atlas")} lists the other limits.</p>'
        "<h2>Corrections and contact</h2>"
        f'<p>If a date is wrong or you know a better source, <a href="{e(repo_url)}/issues/new?template=submit_primary_evidence.yml">send the source</a> '
        f"or write to {contact}. Corrections are recorded in the <a href=\"{e(repo_url)}/blob/main/CHANGELOG.md\">changelog</a>.</p>"
        "<h2>Licence</h2>"
        f'<p>Data: <a href="{LICENSE_URL}">CC BY 4.0</a>. Code: MIT. The sources remain the property of their publishers. '
        f'<a href="{e(repo_url)}">Repository</a> · <a href="{e(doi_url)}">Archive</a></p>')
    page("/about", "About the Access Lag Atlas",
         "Who makes the Access Lag Atlas, how a date gets in, what has not been checked, and how to send a correction.",
         about, False)

    counts = {name: len(rows) for name, rows in t.items()}
    order = [n for n in TABLE_WORDS if n in counts] + sorted(n for n in counts if n not in TABLE_WORDS)
    files = "".join(
        f'<tr><th scope="row">{e(name)}</th><td>{e(TABLE_WORDS.get(name, ""))}</td><td>{counts[name]:,}</td>'
        f'<td><a href="/csv/{e(name)}.csv">CSV</a> · <a href="/parquet/{e(name)}.parquet">Parquet</a> · '
        f'<a href="/jsonl/{e(name)}.jsonl">JSON lines</a></td></tr>' for name in order)
    data = (
        "<h2>Before you use a figure</h2>"
        "<p>Name the two steps a lag runs between, keep its label (no caveat, at most, at least, not counted), and name the "
        f'rollout type. In the <code>lags</code> table the label is the column <code>bound</code>, and an empty value means no caveat. '
        f'{link("/guide", "How to read the Atlas")}</p>'
        + (f"<p><strong>These files are a preview build of {e(built_day)}.</strong> They can change. The archived release "
           f'{e(str(archived.get("version", version)))} is at <a href="{e(doi_url)}">{e(doi_url)}</a> and holds fewer products and countries.</p>'
           if preview else "")
        + "<h2>Tables</h2>"
        '<div class="matrix-wrap" tabindex="0"><table><thead><tr><th>Table</th><th>What it holds</th><th>Rows</th><th>Download</th></tr></thead>'
        f"<tbody>{files}</tbody></table></div>"
        "<h2>Everything in one file</h2><ul>"
        '<li><a href="/atlas.sqlite">atlas.sqlite</a>: all tables in one SQLite database.</li>'
        '<li><a href="/atlas.duckdb">atlas.duckdb</a>: the same for DuckDB.</li>'
        '<li><a href="/atlas_bundle.json">atlas_bundle.json</a>: all tables as one JSON file, the one this site reads.</li>'
        '<li><a href="/release_manifest.json">release_manifest.json</a>: the checksum of every file.</li></ul>'
        "<h2>Ask instead of downloading</h2><ul>"
        f'<li>{link("/v1/pairs/bdq/KEN", "/v1/pairs/{product}/{country}")}: one product in one country, with the lag, its label, the reason and the sources.</li>'
        '<li><a href="/openapi.json">REST API</a> (OpenAPI description) under <code>/v1/</code>.</li>'
        "<li>MCP server for AI agents at <code>/mcp</code>.</li>"
        '<li><a href="/sql">SQL in the browser</a>.</li>'
        '<li>Python: <code>pip install lag-atlas</code>.</li></ul>'
        "<h2>Descriptions for machines</h2><ul>"
        '<li><a href="/datapackage.json">Frictionless data package</a> · <a href="/croissant.json">Croissant</a> · '
        '<a href="/llms.txt">llms.txt</a> · <a href="/llms-full.txt">llms-full.txt</a></li></ul>'
        f'<p>Data: <a href="{LICENSE_URL}">CC BY 4.0</a>. The sources remain the property of their publishers.</p>')
    page("/data", "Download the data",
         "Every table of the Access Lag Atlas as CSV, Parquet or one database file, with what each table holds and how to read a lag.",
         data, schema=dataset)

    method_file = REPO / "METHODOLOGY.md"
    method = markdown_to_html(method_file.read_text(encoding="utf8").split("\n", 1)[1], repo_url) if method_file.is_file() else ""
    decided = "".join(
        f'<tr><th scope="row" id="{e(d["decision_id"].lower())}">{e(d["decision_id"])}<div class="lag-reason">{e(d["date"])}</div></th>'
        f'<td><strong>{e(d["title"])}</strong><p>{e(d["rule"])}</p></td></tr>' for d in t.get("decisions", []))
    page("/methodology", "Method",
         "The project's method text, word for word: how each step is dated, how a lag and its label are computed, and every method decision.",
         f'<p>This is the method as the project wrote it, with its own terms. For a plain introduction read {link("/guide", "How to read the Atlas")}. '
         f'The same text is in the <a href="{e(repo_url)}/blob/main/METHODOLOGY.md">repository</a>.</p>'
         f'<div class="method">{method}</div>'
         f'<h2 id="decisions">Method decisions</h2><p>{len(t.get("decisions", []))} decisions, oldest first.</p>'
         f'<div class="matrix-wrap" tabindex="0"><table><thead><tr><th>Decision</th><th>Title and rule</th></tr></thead><tbody>{decided}</tbody></table></div>',
         False)

    for old in out.rglob("index.html"):
        if old.parent != out and old not in generated and MARKER in old.read_text(encoding="utf8"):
            old.unlink()
            if not any(old.parent.iterdir()):
                old.parent.rmdir()
    ET.indent(sitemap)
    ET.ElementTree(sitemap).write(out / "sitemap.xml", encoding="utf-8", xml_declaration=True)
