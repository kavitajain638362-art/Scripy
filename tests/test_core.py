import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from scripy_core import ScrapeConfig, ScrapeError, Scraper, absolute_url, detect_challenge, export_records, extract, find_next, normalize_url
from support import PRODUCT_A, PRODUCT_B, website


class ExtractionTests(unittest.TestCase):
    def test_normalize_urls(self):
        self.assertEqual(normalize_url(" EXAMPLE.com/path#part "), "https://example.com/path")
        self.assertEqual(normalize_url("https://example.com:443/"), "https://example.com/")
        self.assertIn("%C3%A9", normalize_url("https://example.com/café"))
        for value in ("", "https://", "ftp://example.com", "https://user:pass@example.com", "https://bad url", "https://example.com:nope"):
            with self.subTest(value=value), self.assertRaises(ScrapeError):
                normalize_url(value)

    def test_skip_non_web_links(self):
        for value in ("tel:123", "mailto:me@example.com", "javascript:void(0)", "data:image/png;base64,xxx", "#top"):
            self.assertEqual(absolute_url("https://example.com/list/", value), "")

    def test_input_validation(self):
        for options in ({"max_pages": 0}, {"max_records": 0}, {"delay": float("nan")}, {"timeout": float("inf")}, {"selector": "a["}, {"next_selector": "["}, {"mode": "Custom"}):
            with self.subTest(options=options), self.assertRaises(ScrapeError):
                ScrapeConfig("example.com", **options)

    def test_product_fields_and_relative_urls(self):
        rows, _ = extract(PRODUCT_A, "https://shop.test/catalog/", "Products")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Title"], "A full book title")
        self.assertEqual(rows[0]["Price"], "£1,234.50")
        self.assertEqual(rows[0]["URL"], "https://shop.test/catalog/items/a.html")
        self.assertEqual(rows[0]["Image URL"], "https://shop.test/images/a.jpg")

    def test_structured_product(self):
        product = {"@graph": [{"@type": "Product", "name": "Café", "url": "/a", "image": {"url": "/a.jpg"}, "offers": [{"price": 0, "priceCurrency": "INR", "availability": "https://schema.org/InStock"}]}]}
        rows, _ = extract('<script type="application/ld+json">' + json.dumps(product) + '</script>', "https://shop.test/", "Products")
        self.assertEqual(rows[0]["Price"], "0")
        self.assertEqual(rows[0]["Currency"], "INR")
        self.assertEqual(rows[0]["Availability"], "InStock")

    def test_price_container_does_not_include_stock_or_buttons(self):
        html = '<article class="product_pod"><h3>Book</h3><div class="product_price"><p class="price_color">£51.77</p><p>In stock</p><button>Add to basket</button></div></article>'
        rows, _ = extract(html, "https://shop.test/", "Products")
        self.assertEqual(rows[0]["Price"], "£51.77")
        self.assertEqual(rows[0]["Currency"], "GBP")

    def test_malformed_json_ld_does_not_hide_cards(self):
        rows, _ = extract('<script type="application/ld+json">not-json</script>' + PRODUCT_B, "https://shop.test/", "Products")
        self.assertEqual(rows[0]["Title"], "Book B")

    def test_links_base_url_dedup_and_schemes(self):
        html = '<base href="/data/"><a href="a">One</a><a href="a#same">Two</a><a href="tel:123">Call</a><a href="#top">Top</a><a href="//cdn.test/x">CDN</a>'
        rows, _ = extract(html, "https://shop.test/catalog/list.html", "Links")
        self.assertEqual([row["URL"] for row in rows], ["https://shop.test/data/a", "https://cdn.test/x"])

    def test_link_selector_can_select_anchor(self):
        rows, _ = extract('<a class="pick" href="/a">A</a><a href="/b">B</a>', "https://shop.test/", "Links", "a.pick")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Title"], "A")

    def test_table_spans_unique_and_reserved_headers(self):
        html = '<table><tr><th>Type</th><th>Cost</th><th>Cost</th></tr><tr><td rowspan="2">A</td><td>10</td><td>20</td></tr><tr><td colspan="2">30</td></tr></table>'
        rows, _ = extract(html, "https://test/", "Tables")
        self.assertEqual(rows[0]["Type"], "Table row")
        self.assertEqual(rows[0]["Type (2)"], "A")
        self.assertEqual(rows[1]["Type (2)"], "A")
        self.assertEqual(rows[1]["Cost"], "30")
        self.assertEqual(rows[1]["Cost (2)"], "30")

    def test_table_without_header(self):
        rows, _ = extract('<table><tr><td>A</td><td>2</td></tr></table>', "https://test/", "Tables")
        self.assertEqual(rows[0]["Column 1"], "A")

    def test_automatic_scope_is_not_mistaken_for_product(self):
        rows, _ = extract('<div id="data"><table><tr><td>A</td></tr></table></div>' + PRODUCT_B, "https://test/", "Automatic", "#data")
        self.assertEqual(rows[0]["Type"], "Table row")

    def test_unmatched_selector_does_not_extract_globally(self):
        for mode in ("Automatic", "Products", "Links", "Tables", "Text", "Custom"):
            rows, _ = extract(PRODUCT_A, "https://test/", mode, ".missing")
            self.assertEqual(rows, [])

    def test_custom_fields(self):
        rows, _ = extract('<div class="item"><a href="/a">Name</a><img data-src="/a.jpg"></div>', "https://test/", "Custom", ".item")
        self.assertEqual(rows[0]["Text"], "Name")
        self.assertEqual(rows[0]["URL"], "https://test/a")

    def test_text_omits_scripts_and_navigation(self):
        rows, _ = extract('<nav><p>Menu</p></nav><main><h1>Title</h1><p>Hello world</p><script>secret()</script></main>', "https://test/", "Text")
        self.assertEqual([row["Text"] for row in rows], ["Title", "Hello world"])

    def test_next_and_disabled(self):
        _, soup = extract('<a class="next" aria-disabled="true" href="/bad">Next</a><li class="next"><a href="page2">Next</a></li>', "https://test/path/", "Links")
        self.assertEqual(find_next(soup, "https://test/path/"), "https://test/path/page2")
        self.assertEqual(find_next(soup, "https://test/", ".missing"), "")

    def test_challenge_detection(self):
        with self.assertRaises(ScrapeError):
            detect_challenge('<title>Access denied</title><a href="/junk">junk</a>')


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = website()
        cls.base, cls.routes, cls.calls = cls.site.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.site.__exit__(None, None, None)

    def run_scrape(self, path="/catalog/", **kwargs):
        return Scraper(ScrapeConfig(self.base + path, delay=0, timeout=2, **kwargs)).run()

    def test_paginate_dedup_and_cycle(self):
        result = self.run_scrape(mode="Products", max_pages=5)
        self.assertEqual(len(result.records), 2)
        self.assertEqual(result.pages, 2)
        self.assertTrue(result.records[0]["Collected at"].endswith("+00:00"))
        self.assertTrue(result.records[0]["Source URL"].endswith("/catalog/"))

    def test_limits(self):
        self.assertEqual(self.run_scrape(mode="Products", max_pages=1).pages, 1)
        result = self.run_scrape(mode="Products", max_pages=5, max_records=1)
        self.assertEqual(len(result.records), 1)
        self.assertEqual(result.pages, 1)

    def test_robot_disallow_before_download(self):
        before = self.calls["/private"]
        with self.assertRaisesRegex(ScrapeError, "robots.txt"):
            self.run_scrape("/private")
        self.assertEqual(self.calls["/private"], before)

    def test_redirect_cannot_skip_robots(self):
        before = self.calls["/private"]
        with self.assertRaisesRegex(ScrapeError, "robots.txt"):
            self.run_scrape("/blocked-redirect")
        self.assertEqual(self.calls["/private"], before)

    def test_missing_robots_allows(self):
        old = self.routes["/robots.txt"]
        try:
            self.routes["/robots.txt"] = (404, "text/plain", "Missing")
            self.assertEqual(len(self.run_scrape(mode="Products").records), 1)
        finally:
            self.routes["/robots.txt"] = old

    def test_unavailable_robots_stops(self):
        old = self.routes["/robots.txt"]
        try:
            self.routes["/robots.txt"] = (403, "text/plain", "Denied")
            with self.assertRaisesRegex(ScrapeError, "robots.txt"):
                self.run_scrape()
        finally:
            self.routes["/robots.txt"] = old

    def test_redirected_robots_rules_are_applied(self):
        old = self.routes["/robots.txt"]
        self.routes["/robot-rules"] = old
        try:
            self.routes["/robots.txt"] = (301, "text/plain", "", {"Location": "/robot-rules"})
            with self.assertRaisesRegex(ScrapeError, "robots.txt"):
                self.run_scrape("/private")
            self.assertEqual(len(self.run_scrape(mode="Products").records), 1)
        finally:
            self.routes["/robots.txt"] = old

    def test_redirect_resolution(self):
        result = self.run_scrape("/redirect", mode="Products")
        self.assertEqual(result.records[0]["URL"], self.base + "/catalog/items/a.html")

    def test_retry_after(self):
        self.calls["/retry"] = 0
        self.routes["/retry"] = lambda count: (429, "text/plain", "Wait", {"Retry-After": "0"}) if count == 1 else (200, "text/html", PRODUCT_A)
        self.assertEqual(len(self.run_scrape("/retry", mode="Products").records), 1)
        self.assertEqual(self.calls["/retry"], 2)

    def test_long_retry_after_stops(self):
        self.routes["/long-wait"] = (429, "text/plain", "Wait", {"Retry-After": "1000"})
        with self.assertRaisesRegex(ScrapeError, "longer pause"):
            self.run_scrape("/long-wait")

    def test_partial_result_on_later_failure(self):
        result = self.run_scrape("/partial", mode="Products", max_pages=5)
        self.assertEqual(len(result.records), 1)
        self.assertEqual(len(result.errors), 1)

    def test_stop_keeps_completed_rows(self):
        stop = threading.Event()
        result = Scraper(ScrapeConfig(self.base + "/catalog/", mode="Products", max_pages=5, delay=0), stop=stop, on_records=lambda _: stop.set()).run()
        self.assertTrue(result.cancelled)
        self.assertEqual(len(result.records), 1)

    def test_cancel_before_start(self):
        stop = threading.Event()
        stop.set()
        result = Scraper(ScrapeConfig(self.base), stop=stop).run()
        self.assertTrue(result.cancelled)
        self.assertEqual(result.pages, 0)

    def test_no_offsite_pagination(self):
        result = self.run_scrape("/external", mode="Products", max_pages=3)
        self.assertEqual(result.pages, 1)

    def test_no_offsite_redirect_on_next_page(self):
        result = self.run_scrape("/redirect-next", mode="Products", max_pages=3)
        self.assertEqual(result.pages, 1)
        self.assertIn("another website", result.errors[0])

    def test_bad_status_binary_and_challenge(self):
        for path in ("/missing", "/binary", "/challenge"):
            with self.subTest(path=path), self.assertRaises(ScrapeError):
                self.run_scrape(path)

    def test_empty_result(self):
        result = self.run_scrape("/empty")
        self.assertEqual(result.records, [])
        self.assertEqual(result.pages, 1)

    def test_cli_end_to_end(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "data.json"
            proc = subprocess.run([sys.executable, "scripy.py", self.base + "/catalog/", "--mode", "products", "--pages", "2", "--delay", "0", "-o", str(target)], capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace"))
            self.assertEqual(len(json.loads(target.read_text(encoding="utf-8"))), 2)

    def test_cli_partial_results_are_saved_with_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "data.json"
            proc = subprocess.run([sys.executable, "scripy.py", self.base + "/partial", "--mode", "products", "--pages", "2", "--delay", "0", "-o", str(target)], capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(len(json.loads(target.read_text(encoding="utf-8"))), 1)


class ExportTests(unittest.TestCase):
    def test_csv_unicode_union_and_formula_escaping(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "out.csv"
            export_records([{"Title": "Café ₹299", "=header": "=HYPERLINK(1)", "Number": -3}, {"Title": "  +cmd", "Extra": "\ttest"}], target)
            self.assertTrue(target.read_bytes().startswith(b"\xef\xbb\xbf"))
            with target.open(encoding="utf-8-sig", newline="") as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(rows[0]["Title"], "Café ₹299")
            self.assertEqual(rows[0]["'=header"], "'=HYPERLINK(1)")
            self.assertEqual(rows[0]["Number"], "-3")
            self.assertTrue(rows[1]["Title"].startswith("'"))

    def test_json_retains_original_values(self):
        rows = [{"Title": "=original", "Price": "₹9"}]
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "data.json"
            export_records(rows, target)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), rows)

    def test_atomic_failure_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "data.csv"
            target.write_text("original")
            with patch("scripy_core.os.replace", side_effect=PermissionError("locked")), self.assertRaises(PermissionError):
                export_records([{"a": "b"}], target)
            self.assertEqual(target.read_text(), "original")
            self.assertEqual(list(Path(folder).glob("*.tmp")), [])

    def test_empty_export_does_not_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "data.csv"
            target.write_text("original")
            with self.assertRaises(ValueError):
                export_records([], target)
            self.assertEqual(target.read_text(), "original")


if __name__ == "__main__":
    unittest.main()
