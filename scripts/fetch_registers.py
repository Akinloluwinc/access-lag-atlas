"""Download national medicine registers that publish their full list.

  ZWE  Medicines Control Authority of Zimbabwe, online register of human medicines
       (the data behind the page's "Export to Excel" button), one JSON file
  TZA  Tanzania Medicines and Medical Devices Authority, registered medicines
       (the data behind the public portal's grid), JSON in pages of 1,000
  NGA  NAFDAC Greenbook, Nigeria's registered product database (the data behind
       the home page's table), JSON in pages of 1,000, plus the detail page of
       every entry that matches a pilot vaccine (it adds the manufacturer) and
       NAFDAC's press briefing on the R21 malaria vaccine, which the Greenbook
       does not list
  RWA  Rwanda FDA register of human medicinal products: one HTML page that
       carries every entry
  KEN  Pharmacy and Poisons Board of Kenya, "Public View of Registered
       Products": the list in pages of 100 (the page's own paging request),
       then one search per ingredient name in registers_ken_eth_sen.py,
       because the list cuts long names and the search reads the full text
  ETH  Ethiopian Food and Drug Authority, eRIS public list of registered
       products, product type Medicine (which includes vaccines): the data
       behind the public page's table, JSON in pages of 1,000
  SEN  Agence senegalaise de Reglementation pharmaceutique, list of
       medicines holding a marketing authorisation: the result pages for the
       words in registers_ken_eth_sen.py and for the page's "confirmed
       vaccine" filter, gzip-compressed (each page is about 600 KB of HTML)
  GHA  Ghana FDA product registry: not downloaded. The site's security
       certificate has expired; the script reports that and stops. It does
       not switch certificate checking off.

Raw responses are saved untouched under sources/registers/<ISO3>/<date>/ and
logged in sources/manifest.csv. The Tanzania server is slow: allow 15 minutes.

Usage: python3 scripts/fetch_registers.py [ZWE] [TZA] [NGA] [RWA] [KEN] [ETH] [SEN] [GHA] [--date YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import gzip
import http.cookiejar
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from atlas_fetch import SOURCES, USER_AGENT, record, today
from check_registers import BRANDS
from registers_ken_eth_sen import (KEN_SEARCH_TERMS, SEN_SEARCH_TERMS, ken_page_rows, sen_last_page,
                                   sen_page_rows)


def opener() -> urllib.request.OpenerDirector:
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    op.addheaders = [("User-Agent", USER_AGENT)]
    return op


def get(op, url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 300,
        retries: int = 3):
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, data=data, headers=headers or {})
            with op.open(request, timeout=timeout) as response:
                return response.status, response.read(), response.headers.get("Content-Type", "")
        except OSError as exc:  # includes URLError and timeouts
            if attempt == retries:
                raise
            print(f"  retry {attempt} after {type(exc).__name__}: {exc}")
            time.sleep(5 * attempt)


def fetch_zwe(date: str) -> int:
    base = "https://onlineservices.mcaz.co.zw/onlineregister/Medicines"
    out = SOURCES / "registers" / "ZWE" / date
    op = opener()
    status, page, ctype = get(op, f"{base}?category=1")
    record(out / "register_page.html", f"{base}?category=1", status, page, ctype)
    token = re.search(rb'name="__RequestVerificationToken" type="hidden" value="([^"]+)"', page)
    if not token:
        print("ZWE: page layout changed, no request token found")
        return 1
    form = urllib.parse.urlencode({"__RequestVerificationToken": token.group(1).decode(), "sort": "",
                                   "page": 1, "pageSize": 20000, "group": "", "filter": ""}).encode()
    url = f"{base}/GetMedicinesByCategory?category=1"
    status, body, ctype = get(op, url, data=form, headers={"X-Requested-With": "XMLHttpRequest"})
    data = json.loads(body)
    record(out / "human_medicines.json", url, status, body, ctype)
    print(f"ZWE: {len(data['Data'])} of {data['Total']} entries saved")
    return 0 if len(data["Data"]) == data["Total"] else 1


def fetch_tza(date: str, page_size: int = 1000) -> int:
    base = "https://imis2.tmda.go.tz/publicaccess/onSearchPublicRegisteredproducts"
    out = SOURCES / "registers" / "TZA" / date
    blank = {k: "" for k in ("registration_no", "brand_name", "classification_id", "common_name_id",
                             "product_form_id", "market_authorisation_holder", "country_id",
                             "manufacturer_name", "man_country_id", "local_represenatative", "nationalID")}
    op, skip, got, total = opener(), 0, 0, None
    while total is None or skip < total:
        query = urllib.parse.urlencode({"skip": skip, "take": page_size, "section_id": 2,
                                        "sub_modulesin": "7,8,9,20", "extra_paramsdata": json.dumps(blank)})
        url = f"{base}?{query}"
        status, body, ctype = get(op, url)
        data = json.loads(body)
        total = int(data["totalCount"])
        record(out / f"registered_medicines_skip{skip:05d}.json", url, status, body, ctype)
        got += len(data["data"])
        print(f"TZA: rows {skip} to {skip + len(data['data'])} of {total}")
        if not data["data"]:
            break
        skip += page_size
        time.sleep(1)
    print(f"TZA: {got} entries saved; the register reports {total}")
    return 0


# NAFDAC's own press briefing on the R21 malaria vaccine (the address redirects to the full title).
NGA_ANNOUNCEMENTS = {"nafdac_r21_press_briefing.html": "https://nafdac.gov.ng/?p=7742"}


def fetch_nga(date: str, page_size: int = 1000) -> int:
    """NAFDAC Greenbook. The home page's table asks the same address for JSON
    (a DataTables server-side request). Rows are ordered by product_id so that
    pages cannot overlap. The register lists Active and Ongoing Renewal entries only."""
    base = "https://greenbook.nafdac.gov.ng"
    out = SOURCES / "registers" / "NGA" / date
    op = opener()
    status, page, ctype = get(op, f"{base}/")
    record(out / "register_page.html", f"{base}/", status, page, ctype)
    start, total, rows = 0, None, []
    while total is None or start < total:
        query = urllib.parse.urlencode({
            "draw": 1, "columns[0][data]": "product_id", "columns[0][name]": "product_id",
            "columns[0][searchable]": "false", "columns[0][orderable]": "true",
            "columns[0][search][value]": "", "columns[0][search][regex]": "false",
            "order[0][column]": 0, "order[0][dir]": "asc", "start": start, "length": page_size,
            "search[value]": "", "search[regex]": "false"})
        url = f"{base}/?{query}"
        status, body, ctype = get(op, url, headers={"X-Requested-With": "XMLHttpRequest"})
        data = json.loads(body)
        total = int(data["recordsTotal"])
        record(out / f"register_products_start{start:05d}.json", url, status, body, ctype)
        rows += data["data"]
        print(f"NGA: rows {start} to {start + len(data['data'])} of {total}")
        if not data["data"]:
            break
        start += page_size
        time.sleep(1)
    ids = {r["product_id"] for r in rows}
    print(f"NGA: {len(rows)} entries saved ({len(ids)} distinct); the register reports {total}")
    # Detail pages of pilot-vaccine entries: they name the manufacturer, which the list does not.
    wanted = [r for r in rows if any(re.search(p, r.get("product_name") or "", re.I) for p in BRANDS.values())]
    for r in wanted:
        url = f"{base}/products/details/{r['product_id']}"
        status, body, ctype = get(op, url)
        record(out / "details" / f"product_{r['product_id']}.html", url, status, body, ctype)
        time.sleep(1)
    print(f"NGA: {len(wanted)} detail pages saved for entries that match a pilot vaccine")
    # Regulator announcements for pilot vaccines that the Greenbook does not list.
    for name, url in NGA_ANNOUNCEMENTS.items():
        status, body, ctype = get(op, url)
        record(out / "announcements" / name, url, status, body, ctype)
        print(f"NGA: announcement saved, {name}")
    return 0 if len(ids) == total else 1


def fetch_rwa(date: str) -> int:
    """Rwanda FDA. The register page linked from www.rwandafda.gov.rw (Registers,
    Products & Repositories, Medicine Registers) holds every entry in its HTML."""
    url = "https://monitoring.rwandafda.gov.rw/register/hmdr/"
    out = SOURCES / "registers" / "RWA" / date
    status, body, ctype = get(opener(), url)
    record(out / "human_medicines_register.html", url, status, body, ctype)
    entries = body.count(b'class="hm-reg-row')
    print(f"RWA: register page saved, {entries} entries")
    return 0 if entries else 1


def fetch_ken(date: str, page_size: int = 100) -> int:
    """Kenya. The public page loads its table through one address (xcrud_ajax.php); every answer
    carries the key for the next request. The same request with a search phrase is the page's
    Search box."""
    page_url = "https://products.pharmacyboardkenya.org/ppb_admin/pages/public_view_retention_products.php"
    ajax = "https://products.pharmacyboardkenya.org/ppb_admin/xcrud/xcrud_ajax.php"
    out = SOURCES / "registers" / "KEN" / date
    op = opener()

    def state(text: str) -> dict:
        return dict(re.findall(r'<input type="hidden" class="xcrud-data" name="([^"]+)" value="([^"]*)"', text))

    def pages(prefix: str, phrase: str | None) -> int:
        status, body, ctype = get(op, page_url)
        if phrase is None:
            record(out / "register_page.html", page_url, status, body, ctype)
        fields, start, total = state(body.decode("utf-8", errors="replace")), 0, 0
        while True:
            fields.update(start=str(start), limit=str(page_size), task="list")
            form = {f"xcrud[{k}]": v for k, v in fields.items()}
            if phrase is not None:
                form.update({"xcrud[phrase]": phrase, "xcrud[column]": "", "xcrud[search]": "1"})
            status, body, ctype = get(op, ajax, data=urllib.parse.urlencode(form).encode(),
                                      headers={"X-Requested-With": "XMLHttpRequest", "Referer": page_url})
            text = body.decode("utf-8", errors="replace")
            url = f"{ajax} (POST, start={start}, limit={page_size}" + (f", search phrase={phrase})" if phrase else ")")
            record(out / f"{prefix}_start{start:05d}.html", url, status, body, ctype)
            got = len(ken_page_rows(text))
            total += got
            fields = state(text)
            if got < page_size or not fields:
                return total
            start += page_size
            time.sleep(0.5)

    total = pages("registered_products", None)
    print(f"KEN: {total} entries saved")
    for term in KEN_SEARCH_TERMS:
        found = pages(f"search_{term}", term)
        print(f"KEN: search '{term}': {found} entries")
        time.sleep(0.5)
    return 0 if total else 1


def fetch_eth(date: str, page_size: int = 1000) -> int:
    """Ethiopia. eris.efda.gov.et's public "Registered Products" page first asks the API for the
    report's description (its id and filters), then posts a DataTables request with those filters.
    Product type 1 is Medicine."""
    api = "https://api.eris.efda.gov.et/api/Public/Report/Tabular/"
    out = SOURCES / "registers" / "ETH" / date
    op = opener()
    url = api + urllib.parse.quote("All Registered Products")
    status, body, ctype = get(op, url)
    record(out / "registered_products_report.json", url, status, body, ctype)
    meta = json.loads(body)
    filters = meta["filters"]
    for f in filters:
        if f.get("parameterName") == "submoduletype":
            f["value"] = 1
    columns = ["concatenated_search_col", "applicant", "registration_date", "expiry_date", "supplier_name",
               "manufacturer_name", "pack"]

    def flatten(value, prefix: str, pairs: list) -> list:
        # the page sends its request the way jQuery's $.param writes nested objects
        if isinstance(value, dict):
            for k, v in value.items():
                flatten(v, f"{prefix}[{k}]" if prefix else k, pairs)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                flatten(v, f"{prefix}[{i}]", pairs)
        else:
            pairs.append((prefix, "" if value is None else str(value).lower() if isinstance(value, bool) else str(value)))
        return pairs

    start, total, got = 0, None, 0
    while total is None or start < total:
        request = {"draw": 1, "columns": [{"data": c, "name": "", "searchable": True, "orderable": i == 0,
                                           "search": {"value": "", "regex": False}} for i, c in enumerate(columns)],
                   "order": [{"column": 0, "dir": "asc"}], "start": start, "length": page_size,
                   "search": {"value": "", "regex": False}, "filters": filters}
        url = f"{api}{meta['report']['id']}"
        status, body, ctype = get(op, url, data=urllib.parse.urlencode(flatten(request, "", [])).encode())
        data = json.loads(body)
        total = int(data["recordsTotal"])
        record(out / f"registered_medicines_start{start:05d}.json",
               f"{url} (POST, product type Medicine, start={start}, length={page_size})", status, body, ctype)
        got += len(data["data"])
        print(f"ETH: rows {start} to {start + len(data['data'])} of {total}")
        if not data["data"]:
            break
        start += page_size
        time.sleep(1)
    print(f"ETH: {got} rows saved; the register reports {total}")
    return 0 if got == total else 1


def fetch_sen(date: str) -> int:
    """Senegal. The list has about 5,800 entries on 232 pages of 600 KB each, so only the pages
    that matter are saved: one search per word, and the page's confirmed-vaccine filter."""
    base = "https://arp.sn/bases-de-donnees/medicaments-autorises"
    out = SOURCES / "registers" / "SEN" / date
    op = opener()
    jobs = [(f"q_{term}", {"q": term}) for term in SEN_SEARCH_TERMS] + [("vaccins", {"f_vaccine_classification": "vaccin_confirme"})]
    total = 0
    for name, params in jobs:
        page, last, found = 1, 1, 0
        while page <= last:
            url = f"{base}?{urllib.parse.urlencode({**params, 'page': page})}"
            status, body, ctype = get(op, url)
            text = body.decode("utf-8", errors="replace")
            # mtime=0 keeps the compressed bytes the same for the same page
            record(out / f"amm_{name}_page{page:03d}.html.gz", url, status, gzip.compress(body, mtime=0), ctype + "; gzip-compressed by fetch_registers.py")
            found += len(sen_page_rows(text))
            last = sen_last_page(text) if found else 1
            page += 1
            time.sleep(0.5)
        total += found
        print(f"SEN: {name}: {found} entries")
    return 0 if total else 1


def fetch_gha(date: str) -> int:
    """Ghana FDA. Try a normal, verified connection and report why it fails.
    Nothing is saved. Certificate checking is never switched off: a page read
    over an unverified connection cannot be shown to come from the regulator."""
    url = "https://verifypermit.fdaghana.gov.gh/publicsearch"
    try:
        status, body, _ = get(opener(), url, timeout=60, retries=1)
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, ssl.SSLCertVerificationError):
            print(f"GHA: not downloaded. The site's security certificate fails verification "
                  f"({reason.verify_message}). See scripts/README.md for what to download by hand.")
        else:
            print(f"GHA: not downloaded ({reason}).")
        return 1
    print(f"GHA: the site answered (HTTP {status}, {len(body):,} bytes) over a verified connection. "
          "The certificate has been renewed; a fetcher can now be written.")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("countries", nargs="*", default=["ZWE", "TZA", "NGA", "RWA"],
                        help="ISO3 codes (default: ZWE TZA NGA RWA; KEN, ETH and SEN on request; "
                             "GHA only reports why it cannot be read)")
    parser.add_argument("--date", default=today(), help="snapshot folder name (default: today, UTC)")
    args = parser.parse_args()
    jobs = {"ZWE": fetch_zwe, "TZA": fetch_tza, "NGA": fetch_nga, "RWA": fetch_rwa, "KEN": fetch_ken,
            "ETH": fetch_eth, "SEN": fetch_sen, "GHA": fetch_gha}
    failed = 0
    for iso in args.countries:
        failed += jobs[iso.upper()](args.date)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
