"""Regressions for wider coverage and bounded maximum-data collection."""
import gzip
import json
import threading
import unittest
from unittest.mock import patch

from scripy_core import Page, ScrapeConfig, ScrapeError, Scraper, crawl_links, detect_challenge, extract, needs_browser
from support import PRODUCT_A, PRODUCT_B, website


class WiderExtractionTests(unittest.TestCase):
    def test_all_data_combines_types_instead_of_stopping_at_products(self):
        html = '<html lang="en"><head><title>Shop</title><meta name="description" content="Useful shop"></head><body>' + PRODUCT_A + '<table><tr><td>Table value</td></tr></table><p>Paragraph here</p><a href="/about">About</a></body></html>'
        rows, _ = extract(html, "https://shop.test/catalog/", "All data")
        types = {row["Type"] for row in rows}
        self.assertTrue({"Product", "Table row", "Link", "Image", "Text", "Page"} <= types)
        page = next(row for row in rows if row["Type"] == "Page")
        self.assertEqual(page["Description"], "Useful shop")
        self.assertEqual(page["Language"], "en")

    def test_all_data_restricted_selector_stays_in_scope(self):
        rows, _ = extract('<div id="keep"><a href="/yes">Yes</a></div><a href="/no">No</a>', "https://test/", "All data", "#keep")
        self.assertFalse(any(row.get("URL") == "https://test/no" or row["Type"] == "Page" for row in rows))

    def test_embedded_next_json_products(self):
        state = {"props": {"pageProps": {"products": [{"productName": "Dress", "salePrice": {"amount": 10, "currency": "GBP"}, "productUrl": "/details/dress", "imageUrl": "/image.jpg", "skuId": 123}]}}}
        rows, _ = extract('<script id="__NEXT_DATA__" type="application/json">' + json.dumps(state) + '</script>', "https://test/", "Products")
        self.assertEqual(rows[0]["Title"], "Dress")
        self.assertEqual(rows[0]["Price"], "10")
        self.assertEqual(rows[0]["SKU"], "123")
        self.assertEqual(rows[0]["Currency"], "GBP")

    def test_embedded_assignment_is_parsed_as_json_without_evaluating_code(self):
        script = 'window.__INITIAL_STATE__ = {"products":[{"name":"Dress","price":0,"url":"/products/a","image":"/a.jpg"}]}; throw new Error("never execute this");'
        rows, _ = extract('<script>' + script + '</script>', "https://test/", "Products")
        self.assertEqual(rows[0]["Price"], "0")

    def test_arbitrary_state_not_misclassified_as_product(self):
        rows, _ = extract('<script type="application/json">{"name":"User","token":"value","settings":{"theme":"light"}}</script>', "https://test/", "Products")
        self.assertEqual(rows, [])

    def test_unknown_card_classes_can_use_product_links(self):
        rows, _ = extract('<section class="hashed-123"><a href="/details/dress"><img alt="Green dress" src="/a.jpg"></a><span>£12.50</span></section>', "https://test/", "Products")
        self.assertEqual(rows[0]["Title"], "Green dress")
        self.assertEqual(rows[0]["Price"], "£12.50")

    def test_image_mode_handles_lazy_sources_spaces_and_duplicate_urls(self):
        rows, _ = extract('<img alt="A" data-src="/my image.jpg"><img src="/my%20image.jpg"><img src="data:image/png;base64,ignored">', "https://test/", "Images")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["URL"], "https://test/my%20image.jpg")

    def test_all_data_retains_json_ld_and_media_before_text_cleanup(self):
        html = '<script type="application/ld+json">{"@type":"Article","headline":"Story"}</script><video><source src="/clip.mp4"></video><p>Article</p>'
        rows, _ = extract(html, "https://test/", "All data")
        self.assertIn("Structured data", {row["Type"] for row in rows})
        self.assertIn("Video", {row["Type"] for row in rows})

    def test_text_in_spans_is_not_lost_when_page_has_a_heading(self):
        quote = "A long quotation stored in a span instead of a paragraph."
        rows, _ = extract('<h1>Quotes</h1><div><span>' + quote + '</span></div>', "https://test/", "Text")
        self.assertIn(quote, [row["Text"] for row in rows])

    def test_browser_detection_accepts_inline_javascript_shells(self):
        html = '<div id="app"></div><script>setTimeout(load, 200)</script>'
        self.assertTrue(needs_browser(html, "All data", []))
        self.assertFalse(needs_browser('<p>Normal page</p>', "Products", []))

    def test_article_about_captcha_is_not_mistaken_for_a_challenge(self):
        detect_challenge('<title>CAPTCHA explained</title><article><p>How CAPTCHA works.</p></article>')

    def test_exploration_filters_actions_downloads_offsite_and_tracking(self):
        html = '<a href="/about?utm_source=demo">About</a><a href="/products/a">A</a><a href="/cart">Cart</a><a href="/x?add-to-cart=1">Add</a><a href="/logout">Logout</a><a href="/a.pdf">PDF</a><a href="https://other.test/">Other</a><a href="/file" download>File</a>'
        _, soup = extract(html, "https://test/", "Links")
        self.assertEqual(crawl_links(soup, "https://test/"), ["https://test/products/a", "https://test/about"])


class WiderPipelineTests(unittest.TestCase):
    def setUp(self):
        self.site = website()
        self.base, self.routes, self.calls = self.site.__enter__()

    def tearDown(self):
        self.site.__exit__(None, None, None)

    def scrape(self, path, **kwargs):
        return Scraper(ScrapeConfig(self.base + path, delay=0, timeout=3, **kwargs)).run()

    def test_robots_advisory_removes_app_stop_but_logs_rule(self):
        messages = []
        result = Scraper(ScrapeConfig(self.base + "/private", mode="Products", respect_robots=False, delay=0), log=messages.append).run()
        self.assertEqual(len(result.records), 1)
        self.assertTrue(any("Robots advisory" in message for message in messages))
        self.assertEqual(self.calls["/private"], 1)

    def test_robots_advisory_does_not_override_server_denial(self):
        self.routes["/denied"] = (403, "text/plain", "No")
        with self.assertRaisesRegex(ScrapeError, "refused access"):
            self.scrape("/denied", respect_robots=False)

    def test_robots_advisory_continues_when_rules_unavailable(self):
        self.routes["/robots.txt"] = (200, "text/html", "<html>Not rules</html>")
        result = self.scrape("/catalog/", mode="Products", respect_robots=False)
        self.assertEqual(len(result.records), 1)

    def test_exploration_collects_detail_pages_and_skips_cart(self):
        self.routes["/start"] = (200, "text/html", '<a href="/detail">Details</a><a href="/cart">Cart</a>')
        self.routes["/detail"] = (200, "text/html", PRODUCT_B)
        result = self.scrape("/start", mode="Products", explore=True, max_depth=1, max_pages=5)
        self.assertEqual(result.pages, 2)
        self.assertEqual(result.records[0]["Title"], "Book B")
        self.assertEqual(self.calls["/cart"], 0)

    def test_exploration_respects_depth(self):
        self.routes["/start"] = (200, "text/html", '<a href="/detail">Details</a>')
        self.routes["/detail"] = (200, "text/html", PRODUCT_B)
        result = self.scrape("/start", mode="Products", explore=True, max_depth=0, max_pages=5)
        self.assertEqual(result.pages, 1)
        self.assertEqual(self.calls["/detail"], 0)

    def test_exploration_preserves_other_pages_after_one_failed_link(self):
        self.routes["/start"] = (200, "text/html", '<a href="/missing">Missing</a><a href="/detail">Details</a>')
        self.routes["/detail"] = (200, "text/html", PRODUCT_B)
        result = self.scrape("/start", mode="Products", explore=True, max_depth=1, max_pages=5)
        self.assertEqual(result.pages, 2)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.records[0]["Title"], "Book B")

    def test_browser_snapshots_keep_virtualized_items_and_limit_total_rows(self):
        def fake_render(renderer, url, on_snapshot=None):
            for content in (PRODUCT_A, PRODUCT_B, PRODUCT_A):
                page = Page(url, content)
                if on_snapshot(page) is False:
                    break
            return page
        with patch("scripy_core.BrowserRenderer.render", new=fake_render):
            result = self.scrape("/dynamic", mode="Products", browser=True)
        self.assertEqual(result.pages, 1)
        self.assertEqual(len(result.records), 2)
        with patch("scripy_core.BrowserRenderer.render", new=fake_render):
            result = self.scrape("/dynamic", mode="Products", browser=True, max_records=1)
        self.assertEqual(len(result.records), 1)

    def test_auto_browser_switches_for_javascript_shell(self):
        def fake_render(renderer, url, on_snapshot=None):
            page = Page(url, PRODUCT_B)
            on_snapshot(page)
            return page
        with patch("scripy_core.BrowserRenderer.render", new=fake_render) as render:
            result = self.scrape("/dynamic", mode="Products", auto_browser=True)
        self.assertEqual(result.records[0]["Title"], "Book B")

    def test_browser_failure_keeps_static_data_and_reports_incomplete_result(self):
        with patch("scripy_core.BrowserRenderer.render", side_effect=ScrapeError("Access check")):
            result = self.scrape("/dynamic", mode="All data", auto_browser=True)
        self.assertTrue(result.records)
        self.assertTrue(result.errors)
        self.assertFalse(any(row["Type"] == "Product" for row in result.records))

    def test_gzip_pages_are_decoded(self):
        self.routes["/compressed"] = (200, "text/html", gzip.compress(PRODUCT_A.encode("utf-8")), {"Content-Encoding": "gzip"})
        result = self.scrape("/compressed", mode="Products")
        self.assertEqual(result.records[0]["Title"], "A full book title")


if __name__ == "__main__":
    unittest.main()
