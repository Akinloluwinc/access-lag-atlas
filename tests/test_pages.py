import json
import re
import threading
import unittest
import urllib.error
import urllib.request
from xml.etree import ElementTree as ET

from atlas import DIST
from atlas.build import sha256_file
from atlas.mcp_server import create_http_server


class TestPublicPages(unittest.TestCase):
    def test_sitemap_without_javascript(self):
        server = create_http_server("127.0.0.1", 0)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        origin = f"http://127.0.0.1:{server.server_address[1]}"

        def fetch(path):
            req = urllib.request.Request(origin + path, headers={"Accept": "text/html"})
            with urllib.request.urlopen(req) as response:
                return response.read().decode("utf8")

        bundle = json.loads((DIST / "atlas_bundle.json").read_bytes())
        digest = sha256_file(DIST / "atlas_bundle.json")
        canonical = bundle["canonical_url"].rstrip("/")
        self.assertIn(f"Sitemap: {canonical}/sitemap.xml", fetch("/robots.txt"))
        links = [x.text for x in ET.fromstring(fetch("/sitemap.xml")).iterfind(".//{*}loc")]
        self.assertEqual(len(links), len(set(links)))
        paths = {url.removeprefix(canonical) for url in links}
        for group, field in (("products", "product_id"), ("countries", "iso3")):
            self.assertTrue({f"/{group}/{r[field].lower()}/" for r in bundle["tables"][group]} <= paths)
        self.assertIn("/evidence/len_inj/nga/m6/", paths)
        self.assertEqual(fetch("/countries/NGA"), fetch("/countries/nga/"))
        self.assertEqual(fetch("/evidence/len_inj/NGA/M6"), fetch("/evidence/len_inj/nga/m6/"))
        for path in paths:
            self.assertEqual(path, path.lower().rstrip("/") + "/")
            body = fetch(path)
            for href in re.findall(r'href="(/(?:products|countries|evidence|guide|about|data|methodology)(?:/[^"#]*)?)["#]', body):
                self.assertIn(href, paths)
            self.assertEqual(body.count('rel="canonical"'), 1)
            self.assertIn(f'rel="canonical" href="{canonical}{path}"', body)
            self.assertIn(digest, body)
            self.assertIn(bundle["built_at_utc"], body)
            self.assertNotIn("Loading compiled", body)
            if path.startswith(("/products/", "/countries/")) and path.count("/") == 3:
                self.assertIn("<table>", body)
                self.assertIn('type="application/ld+json"', body)
        claim = fetch("/evidence/len_inj/NGA/M6")
        for token in ("2026-03-24", "med_web_vanguard_nga_len_2026_03", "initiated its first client on LEN",
                      "/v1/provenance/len_inj/M6?iso3=NGA", "M1 → M6 · 9.2 months"):
            self.assertIn(token, claim)
        limit = fetch("/evidence/bdq/ETH/M6")
        for token in ("latest possible date", "M1 → M6 · ≤ 60.1 months (reported endpoints 48.1..60.1)"):
            self.assertIn(token, limit)
        ghana = fetch("/evidence/prevenar13/GHA/M3")
        self.assertIn("M3 → M6 · ≥ 2.8 months", ghana)
        self.assertIn("M2 → M3 · ≤ 17.4 months", ghana)
        for bad in ("/products/nope", "/countries/ZZZ", "/products/../countries",
                    "/evidence/len_inj/NGA/M9", "/evidence/len_inj/NGA/M6/extra", "/nope"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                fetch(bad)
            self.assertEqual(caught.exception.code, 404)
