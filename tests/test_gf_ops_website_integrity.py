"""Cycle 96 — GF-WEBSITE-INTEGRITY pure checks + report assembly (no live network)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gf_ops import website_integrity as wi  # noqa: E402

DUPLICATE_OG = """
<html><head>
<meta property="og:title" content="A">
<meta property="og:title" content="B">
<meta property="og:type" content="article">
<meta property="og:type" content="website">
<link rel="canonical" href="https://example.test/index.html">
</head><body><a href="products.html">x</a><a href="https://ext.test/">e</a></body></html>
"""


class TestPureParsers(unittest.TestCase):
    def test_og_duplicate_and_conflict(self):
        result = wi.analyze_og(DUPLICATE_OG)
        self.assertIn("title", result["duplicates"])
        self.assertIn("type", result["duplicates"])
        codes = {i["code"] for i in result["issues"]}
        self.assertIn("OG_DUPLICATE", codes)
        self.assertIn("OG_TYPE_CONFLICT", codes)

    def test_canonical_self_referential(self):
        result = wi.analyze_canonical(DUPLICATE_OG, "https://example.test/index.html")
        self.assertTrue(result["self_referential"])

    def test_canonical_foreign(self):
        result = wi.analyze_canonical(DUPLICATE_OG, "https://example.test/other.html")
        self.assertFalse(result["self_referential"])

    def test_internal_links_only_relative_html(self):
        links = wi.extract_internal_links(DUPLICATE_OG, "https://example.test/")
        self.assertEqual(links, ["https://example.test/products.html"])

    def test_parse_sitemap(self):
        xml = "<urlset><url><loc>https://e/x.html</loc></url><url><loc>https://e/y.html</loc></url></urlset>"
        self.assertEqual(wi.parse_sitemap(xml), ["https://e/x.html", "https://e/y.html"])

    def test_parse_sitemap_bad_xml_is_empty(self):
        self.assertEqual(wi.parse_sitemap("<urlset><url>"), [])


def _fake_fetch(pages):
    def _f(url):
        if url in pages:
            return pages[url]
        return {"ok": False, "status": 404, "final_url": url, "body": "", "error": "HTTP 404"}
    return _f


class TestBuildReport(unittest.TestCase):
    BASE = "https://example.test/site/"

    def _pages(self):
        good = {"ok": True, "status": 200, "final_url": None, "body": "<html><head></head><body></body></html>", "error": None}
        pages = {}
        for rel in wi.REQUIRED_PAGES:
            p = dict(good)
            p["final_url"] = self.BASE + rel
            pages[self.BASE + rel] = p
        pages[self.BASE + "../sitemap.xml"] = {
            "ok": True, "status": 200, "final_url": None,
            "body": "<urlset><url><loc>https://example.test/site/index.html</loc></url></urlset>",
            "error": None,
        }
        return pages

    def test_all_reachable_but_sitemap_gaps(self):
        pages = self._pages()
        report = wi.build_report(base=self.BASE, fetch_fn=_fake_fetch(pages))
        self.assertEqual(report["pages_unreachable"], [])
        self.assertIn("products.html", report["missing_from_sitemap"])
        self.assertEqual(report["sitemap"]["count"], 1)

    def test_unreachable_page_flagged(self):
        pages = self._pages()
        del pages[self.BASE + "products.html"]
        report = wi.build_report(base=self.BASE, fetch_fn=_fake_fetch(pages))
        self.assertIn("products.html", report["pages_unreachable"])

    def test_redirect_detected(self):
        pages = self._pages()
        pages[self.BASE + "index.html"]["final_url"] = self.BASE + "home.html"
        report = wi.build_report(base=self.BASE, fetch_fn=_fake_fetch(pages))
        self.assertIn("index.html", report["pages_redirected"])

    def test_checkout_readiness_not_claimed(self):
        report = wi.build_report(base=self.BASE, fetch_fn=_fake_fetch(self._pages()))
        self.assertIn("NOT_MEASURED", report["checkout_readiness"])


if __name__ == "__main__":
    unittest.main()
