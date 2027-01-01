"""Check the checked-in publish tree. This models exact rewrites, not a Netlify edge."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from atlas import DIST, REPO
from atlas.build import sha256_file
from atlas.compile import _sync_web_assets
from atlas.pages import write_pages

try:
    import tomllib
except ImportError:
    tomllib = None


class TestPublishTree(unittest.TestCase):
    def test_project_contact(self):
        from atlas import CONTACT_EMAIL
        for page in DIST.rglob("*.html"):
            html = page.read_text(encoding="utf8")
            self.assertIn(f'<a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>', html, page)
            if page.name != "404.html":
                self.assertIn("submit_primary_evidence.yml", html, page)
        for path in ("README.md", "distribution/huggingface/README.md"):
            self.assertIn(f"[{CONTACT_EMAIL}](mailto:{CONTACT_EMAIL})", (REPO / path).read_text(encoding="utf8"))
        for path in ("llms.txt", "llms-full.txt"):
            self.assertIn(f"Project contact: {CONTACT_EMAIL}", (DIST / path).read_text(encoding="utf8"))
        def metadata(path):
            return json.loads((DIST / path).read_text(encoding="utf8"))
        self.assertEqual(metadata("openapi.json")["info"]["contact"]["email"], CONTACT_EMAIL)
        self.assertEqual(metadata("croissant.json")["maintainer"]["email"], CONTACT_EMAIL)
        self.assertIn(CONTACT_EMAIL, [c.get("email") for c in metadata("datapackage.json")["contributors"]])
        if tomllib:
            project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf8"))["project"]
            self.assertIn({"email": CONTACT_EMAIL}, project["maintainers"])

    @unittest.skipUnless(tomllib, "TOML routing test requires Python 3.11+")
    def test_exact_shell_routes(self):
        config = tomllib.loads((REPO / "netlify.toml").read_text())
        self.assertEqual(config["build"]["publish"], "dist")
        routes = {"/waterfall", "/cohorts", "/prices", "/sql", "/methodology"}
        self.assertFalse(config.get("redirects"))
        # Published _redirects rules run before TOML, in file order. An old
        # catch-all 200 would hide every rewrite and turn misses into the home page.
        rules = [line.split() for line in (DIST / "_redirects").read_text().splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual(rules[-1], ["/*", "/404.html", "404"])
        self.assertCountEqual(rules[:-1], [[path, "/spa.html", "200"] for path in routes])
        self.assertTrue((DIST / "spa.html").is_file())
        self.assertIn("noindex", (DIST / "404.html").read_text(encoding="utf8"))
        rewrites = {src: target for src, target, _ in rules[:-1]}

        def resolve(url):
            path = url.split("?")[0].rstrip("/") or "/"
            if path in rewrites:
                return rewrites[path]
            if path.startswith("/v1/") or path in ("/health", "/api", "/mcp"):
                return "function"
            return "static" if (DIST / path[1:].lower() / "index.html").is_file() else rules[-1][2]

        for route in routes:
            self.assertEqual(resolve(route + "/"), "/spa.html")
        for url in ("/", "/countries/NGA", "/products/len_inj?milestone=M6&iso3=NGA",
                    "/evidence/len_inj/NGA/M6/"):
            self.assertEqual(resolve(url), "static")
        for url in ("/api", "/health", "/mcp", "/v1/lags", "/v1/provenance/len_inj/M6?iso3=NGA"):
            self.assertEqual(resolve(url), "function")
        for url in ("/bad", "/sql/invalid", "/countries/ZZZ", "/products/bad", "/evidence/bdq/ETH/M9"):
            self.assertEqual(resolve(url), "404")
        self.assertFalse(config.get("headers"), "Keep static headers in one published file")

    def test_static_headers(self):
        manifest = json.loads((DIST / "release_manifest.json").read_bytes())
        rules = {}
        for line in (DIST / "_headers").read_text(encoding="utf8").splitlines():
            if line.startswith("/"):
                self.assertNotIn(line, rules)
                values = rules[line] = {}
            elif line.strip():
                name, value = line.strip().split(": ", 1)
                self.assertNotIn(name, values)
                values[name] = value
        self.assertEqual(rules.pop("/*"), {
            "Access-Control-Allow-Origin": "*",
            "X-Atlas-Dataset-Version": manifest["dataset_version"],
            "X-Atlas-Built-At-UTC": manifest["built_at_utc"],
            "X-Atlas-Bundle-SHA256": sha256_file(DIST / "atlas_bundle.json"),
        })
        for path in ("/llms.txt", "/llms-full.txt", "/openapi.json", "/atlas_bundle.json"):
            mime = "text/plain" if path.endswith(".txt") else "application/json"
            self.assertEqual(rules.pop(path), {"Content-Type": mime + "; charset=utf-8",
                                               "Cache-Control": "public, max-age=300"})
        self.assertEqual(rules, {"/parquet/*": {"Content-Type": "application/octet-stream",
                                                "Cache-Control": "public, max-age=3600"}})

    def test_regenerate_from_published_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copyfile(DIST / "atlas_bundle.json", root / "atlas_bundle.json")
            _sync_web_assets(REPO / "web", root)
            write_pages(root)
            for path in root.rglob("*"):
                if path.is_file():
                    self.assertEqual(path.read_bytes(), (DIST / path.relative_to(root)).read_bytes(),
                                     f"Regenerate {path.relative_to(root)}")
            self.assertEqual({p.relative_to(root) for p in root.rglob("*.html")},
                             {p.relative_to(DIST) for p in DIST.rglob("*.html")})
            # Removing a highlighted item on a later build must also retire its old routes.
            b = json.loads((root / "atlas_bundle.json").read_bytes())
            for table in ("products", "milestones", "lags"):
                b["tables"][table] = [r for r in b["tables"][table] if r["product_id"] != "len_inj"]
            b["dataset_version"] = "test-label"
            (root / "atlas_bundle.json").write_text(json.dumps(b), encoding="utf8")
            _sync_web_assets(REPO / "web", root)
            write_pages(root)
            headers = (root / "_headers").read_text(encoding="utf8")
            self.assertIn("X-Atlas-Dataset-Version: test-label", headers)
            self.assertIn(sha256_file(root / "atlas_bundle.json"), headers)
            self.assertFalse((root / "products/len_inj/index.html").exists())
            self.assertFalse((root / "evidence/len_inj/nga/m6/index.html").exists())
            self.assertNotIn("len_inj", (root / "sitemap.xml").read_text())
            for path in ("index.html", "spa.html"):
                page = (root / path).read_text(encoding="utf8")
                self.assertIn(f'{len(b["tables"]["products"])} products' if path == "index.html"
                              else f'{len(b["tables"]["products"])} essential', page)
                self.assertIn("test-label", page)
                self.assertIn(sha256_file(root / "atlas_bundle.json"), page)

    def test_artifacts_share_build_identity(self):
        digest = sha256_file(DIST / "atlas_bundle.json")
        b = json.loads((DIST / "atlas_bundle.json").read_bytes())
        spec = json.loads((DIST / "openapi.json").read_bytes())
        manifest = json.loads((DIST / "release_manifest.json").read_bytes())
        self.assertEqual(spec["x-atlas-build"]["bundle_sha256"], digest)
        for key in ("built_at_utc", "dataset_version", "engine_version"):
            self.assertEqual(manifest[key], b[key])
            self.assertEqual(spec["x-atlas-build"][key], b[key])
        for name in ("llms.txt", "llms-full.txt", "spa.html"):
            self.assertIn(digest, (DIST / name).read_text(encoding="utf8"))
        origin = b["canonical_url"].rstrip("/")
        paths = {node.text.removeprefix(origin) for node in
                 ET.parse(DIST / "sitemap.xml").iterfind(".//{*}loc")}
        files = {"/" + p.parent.relative_to(DIST).as_posix() + "/" for p in DIST.rglob("index.html") if p.parent != DIST}
        self.assertEqual(paths, files | {"/"})
