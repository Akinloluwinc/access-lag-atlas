"""Build crawlable public pages from the exact JSON file the browser loads."""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from html import escape as e
from pathlib import Path
from xml.etree import ElementTree as ET

from atlas import CONTACT_EMAIL

# Small editorial selection. A missing record never creates a placeholder URL.
FEATURED = (("len_inj", "NGA", "M6"), ("bdq", "ETH", "M6"), ("prevenar13", "GHA", "M3"))
MARKER = "<!-- atlas-generated -->"


def public_path(path: str) -> str:
    """Netlify normalizes static directories. Preserve case on API identifiers."""
    return path.lower().rstrip("/") + "/" if path.startswith(("/products", "/countries", "/evidence")) else path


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
    shell = (out / "index.html").read_text(encoding="utf8")
    if MARKER in shell:
        raise ValueError("Refresh the web template before generating static pages")
    contact = f'<a href="mailto:{e(CONTACT_EMAIL)}">{e(CONTACT_EMAIL)}</a>'
    missing = out / "404.html"
    missing.write_text(missing.read_text(encoding="utf8").replace("{{contact_link}}", contact), encoding="utf8")
    shell = (shell.replace("{{contact_link}}", contact)
             .replace("{{product_count}}", str(len(t["products"])))
             .replace("{{country_count}}", str(len(t["countries"])))
             .replace("{{dataset_version}}", e(b["dataset_version"])))
    products = {r["product_id"]: r["display_name"] for r in t["products"]}
    countries = {r["iso3"]: r["name"] for r in t["countries"]}
    sources = {r["source_id"]: r for r in t["sources"]}

    def key(r):
        return r["product_id"], r["iso3"] or "", r["milestone_code"]

    milestones = {key(m): m for m in t["milestones"]}
    caveats = defaultdict(list)
    for row in t["caveats"]:
        caveats[key(row)].append(row)
    featured = {k: "/evidence/" + "/".join(k) for k in FEATURED
                if k in milestones and milestones[k]["status"] == "found"}
    sitemap = ET.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    generated = set()
    identity = (f'Engine {e(b["engine_version"])} · dataset label {e(b["dataset_version"])} · '
                f'built {e(b["built_at_utc"])} · archive match unverified')

    # The JS-only routes must not advertise a different snapshot while loading.
    shell = shell.replace("Loading corpus…", identity)
    spa = shell.replace('<main id="app-root"', f'<main data-bundle="{digest}" id="app-root"')
    spa = spa.replace("</head>", '<meta name="robots" content="noindex" /></head>')
    (out / "spa.html").write_text(spa, encoding="utf8")

    def page(path, title, description, content, dataset=True):
        if not re.fullmatch(r"/(?:[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*)?", path):
            raise ValueError(path)
        path = public_path(path)
        url = origin + path
        title += " | Access Lag Atlas"
        metadata = [f'<title>{e(title)}</title>', f'<link rel="canonical" href="{e(url)}" />']
        for name, value in (("description", description), ("og:title", title), ("og:url", url),
                            ("og:description", description), ("twitter:title", title),
                            ("twitter:description", description)):
            attr = "property" if name.startswith("og:") else "name"
            metadata.append(f'<meta {attr}="{name}" content="{e(value)}" />')
        if dataset:
            schema = {"@context": "https://schema.org", "@type": "Dataset", "name": title,
                      "description": description, "url": url, "version": b["dataset_version"],
                      "maintainer": {"@type": "Organization", "name": "Access Lag Atlas Contributors",
                                     "email": CONTACT_EMAIL},
                      "isPartOf": {"@type": "Dataset", "name": "Access Lag Atlas",
                                   "identifier": "sha256:" + digest, "url": origin + "/"}}
            safe = json.dumps(schema, ensure_ascii=False).replace("<", "\\u003c")
            metadata.append(f'<script type="application/ld+json">{safe}</script>')
        html = re.sub(r'^  (?:<title>|<link rel="canonical"|<meta (?:name|property)="(?:description|og:title|og:url|og:description|twitter:title|twitter:description)").*\n',
                      "", shell, flags=re.M)
        metadata.append("<noscript><style>.topbar-actions { display: none; }</style></noscript>")
        html = html.replace("</head>", "\n".join(metadata) + "\n</head>")
        start = html.index('>', html.index('<main id="app-root"')) + 1
        html = (html[:start] + MARKER + f'<section class="panel snapshot" data-sha256="{digest}">'
                f'<h1>{e(title.split(" | ")[0])}</h1><p>{e(description)}</p>{content}'
                f'<p>{identity}</p><p>Bundle SHA-256 <code>{digest}</code></p></section>\n  '
                + html[html.index("</main>", start):])
        dest = out / path[1:] / "index.html"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(html, encoding="utf8")
        generated.add(dest)
        ET.SubElement(ET.SubElement(sitemap, "url"), "loc").text = url

    def link(path, label):
        return f'<a href="{e(public_path(path))}">{e(label)}</a>'

    def evidence_link(k):
        pid, iso, code = k
        query = f"?iso3={iso}" if iso else ""
        return featured.get(k, f"/v1/provenance/{pid}/{code}{query}")

    def cell(k):
        m = milestones.get(k)
        if not m:
            return "—"
        if m["status"] != "found":
            return e(m["status"] + (" · " + m["role"] if k[2] == "M6" and m["role"] else ""))
        # A milestone caveat can apply to specific segments. Preserve its scope.
        notes = "".join(f'<br>{e(c["caveat"])} {e(c["segments"] or "")} · {e(c["reason"])}'
                        for c in caveats[k])
        scope = " · " + e(m["m6_scope"]) if k[2] == "M6" and m["m6_scope"] else ""
        return link(evidence_link(k), m["date"]) + scope + notes

    def table(rows, heading):
        lines = []
        for pid, iso, name in rows:
            dates = "".join(f'<td>{cell((pid, iso, code))}</td>' for code in ("M3", "M4", "M5", "M6"))
            lines.append(f'<tr><th scope="row">{name}</th>{dates}</tr>')
        return ('<p>Missing dates do not establish non-introduction. An upper_bound date is the '
                'latest possible event date. Programme rollout does not establish individual access.</p>'
                '<div class="matrix-wrap" tabindex="0"><table><caption>Country milestones</caption>'
                f'<thead><tr><th>{heading}</th><th>M3 registration</th><th>M4 financing</th>'
                '<th>M5 delivery</th><th>M6 rollout or use</th></tr></thead><tbody>'
                + "\n".join(lines) + "</tbody></table></div>")

    highlights = "<ul>" + "".join(
        "<li>" + link(path, f"{products[p]} · {countries[i]} · {code}") + "</li>"
        for (p, i, code), path in featured.items()) + "</ul>"
    directories = []
    for group, names in (("products", products), ("countries", countries)):
        entries = "<ul>" + "".join("<li>" + link(f"/{group}/{k}", f"{name} ({k})") + "</li>"
                                   for k, name in sorted(names.items(), key=lambda pair: pair[1])) + "</ul>"
        directories.append(f"<h2>{group.title()}</h2>{entries}")
        page("/" + group, group.title(), f"Browse {len(names)} tracked {group} and their dated milestones.", entries, False)
    dated = {(pid, iso, code) for (pid, iso, code), m in milestones.items()
             if iso and m["status"] == "found" and m["date"] and code in ("M3", "M4", "M5", "M6")}
    observed = {(pid, iso) for pid, iso, _ in dated}
    both = sum((p, i, "M3") in dated and (p, i, "M6") in dated for p, i in observed)
    coverage = (f"<p>Of {len(products) * len(countries)} product–country pairs, "
                f"{len(observed)} have at least one M3–M6 date and {both} have both registration "
                "and rollout dates. Reported rollout does not establish individual access.</p>")
    page("/", "From approval to programme rollout",
         f"Explore milestones for {len(products)} products in {len(countries)} countries in this selection. "
         "Missing evidence does not establish non-introduction.", coverage + highlights + "".join(directories))
    for p, product in products.items():
        intro = f'<p>M1 approval · {cell((p, "", "M1"))} — M2 qualification · {cell((p, "", "M2"))}</p>'
        rows = [(p, i, link("/countries/" + i, name)) for i, name in countries.items()]
        page("/products/" + p, product, f"Registration, financing, delivery and rollout dates for {product} by country.",
             intro + table(rows, "Country"))
    for i, country in countries.items():
        rows = [(p, i, link("/products/" + p, name)) for p, name in products.items()]
        page("/countries/" + i, f"{country} ({i})", f"Product milestones in {country}, including reported precision and caveats.",
             table(rows, "Product"))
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
            label = {"upper_bound": f"≤ {hi:.1f} months", "lower_bound": f"≥ {lo:.1f} months",
                     "excluded": "excluded", "unknown_bound": "direction unknown",
                     "": f"{endpoints} months"}[row["bound"]]
            precision = f" (reported endpoints {endpoints})" if row["bound"] in ("upper_bound", "lower_bound") else ""
            lines.append(f'<li>{e(row["from_code"])} → {e(row["to_code"])} · {label}{precision}</li>')
        return '<h2>Related intervals</h2><ol>' + "".join(lines) + "</ol>" if lines else ""

    for k, path in featured.items():
        p, i, code = k
        m = milestones[k]
        src = sources[m["source_id"]]
        api = f"/v1/provenance/{p}/{code}?iso3={i}"
        source = link(src["url"], src["title"]) if src["url"].startswith(("https://", "http://")) else e(src["title"])
        page(path, f"{products[p]} in {countries[i]} · {code}",
             f"Source and dating limits for {products[p]} in {countries[i]}. An upper bound is a latest possible date.",
             f'<p>{cell(k)} ({e(m["date_precision"])})</p><blockquote>{e(m["evidence"])}</blockquote>'
             f'<p>{e(src["publisher"])} · {source} · {e(m["source_id"])}</p>'
             f'<p>Source SHA-256 <code>{e(src["sha256"])}</code>. This identifies bytes. '
             'The publisher retains rights to the source.</p>'
             + related_intervals(p, i, code) + link(api, "Current API record") + " · " + link("/products/" + p, "Product dossier"), False)

    for group in ("products", "countries", "evidence"):
        for old in (out / group).rglob("index.html"):
            if old not in generated and MARKER in old.read_text(encoding="utf8"):
                old.unlink()
    ET.indent(sitemap)
    ET.ElementTree(sitemap).write(out / "sitemap.xml", encoding="utf-8", xml_declaration=True)
