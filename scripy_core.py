"""UI-independent fetching, extraction and export for Scripy."""

from __future__ import annotations

import csv
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.cookiejar import CookieJar
from http.client import HTTPException
import json
import hashlib
import math
import os
from pathlib import Path
import re
import socket
import tempfile
import threading
import time
import zlib
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, HTTPRedirectHandler, HTTPCookieProcessor, build_opener
from urllib.robotparser import RobotFileParser
from scripy_security import NetworkDenied, NetworkPolicy

try:
    from bs4 import BeautifulSoup, UnicodeDammit
    import soupsieve
except ImportError as exc:
    raise SystemExit("Scripy needs its HTML parser. Run: python -m pip install -r requirements.txt") from exc

MODES = ("All data", "Automatic", "Products", "Links", "Tables", "Text", "Images", "Structured", "Custom")
USER_AGENT = "Scripy/5.0"
MAX_BYTES = 10 * 1024 * 1024
PRICE = re.compile(r"(?:[$£€₹]|Rs\.?|USD|GBP|EUR|INR)\s*\d[\d,.]*|\d[\d,.]*\s*(?:USD|GBP|EUR|INR)", re.I)
CARD_SELECTOR = "[itemtype*='schema.org/Product'], article.product_pod, [data-testid*='product-card'], [data-product], .product-card, .productCard, .product, .product-item, .product_item, .goods-item, .goods-card, [class*='ProductCard'], [class*='product-card'], [class*='goodsItem'], [class*='productItem']"


class ScrapeError(Exception):
    """An actionable error safe to show directly to a user."""


class Cancelled(Exception):
    pass


class RobotsError(ScrapeError):
    """A collection preference, distinct from a server's HTTP access denial."""


def normalize_url(value: str) -> str:
    value = value.strip()
    if not value:
        raise ScrapeError("Enter a website URL first.")
    if len(value) > 8192:
        raise ScrapeError("The URL is too long. Use a URL shorter than 8192 characters.")
    if "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
        port = parts.port
        if port is not None and not 1 <= port <= 65535:
            raise ValueError()
        if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
            raise ValueError()
        if parts.username is not None or parts.password is not None:
            raise ScrapeError("Use a public URL without a username or password.")
        if any(ch.isspace() or ord(ch) < 32 for ch in value):
            raise ValueError()
        host = parts.hostname.encode("idna").decode("ascii").lower()
        if ":" in host:
            host = f"[{host}]"
        if port and not (parts.scheme.lower() == "http" and port == 80 or parts.scheme.lower() == "https" and port == 443):
            host += f":{port}"
        from urllib.parse import quote
        return urlunsplit((parts.scheme.lower(), host, quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~"), quote(parts.query, safe="%=&?/:@!$'()*+,;~-._"), ""))
    except (ValueError, UnicodeError) as exc:
        raise ScrapeError("Enter a valid http:// or https:// website URL, with no spaces.") from exc


def origin(url):
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}"


def absolute_url(base, value):
    if not isinstance(value, str) or not value.strip() or value.strip().startswith("#"):
        return ""
    try:
        joined = urljoin(base, value.strip().replace(" ", "%20"))
        if urlsplit(joined).scheme.lower() not in ("http", "https"):
            return ""
        return normalize_url(joined)
    except ScrapeError:
        return ""


@dataclass(frozen=True)
class ScrapeConfig:
    url: str
    mode: str = "Automatic"
    max_pages: int = 1
    max_records: int = 1000
    delay: float = 1.0
    timeout: float = 20.0
    selector: str = ""
    next_selector: str = ""
    browser: bool = False
    headless: bool = True
    auto_browser: bool = False
    respect_robots: bool = True
    explore: bool = False
    max_depth: int = 2
    scroll_steps: int = 12
    scroll_wait: float = 1.0
    fields: dict = field(default_factory=dict)
    json_pointer: str = ""
    public_only: bool = False
    max_duration: float = 900

    def __post_init__(self):
        object.__setattr__(self, "url", normalize_url(self.url))
        if self.mode not in MODES:
            raise ScrapeError("Choose an extraction mode from the list.")
        if not 1 <= self.max_pages <= 1000:
            raise ScrapeError("Max pages must be between 1 and 1000.")
        if not 1 <= self.max_records <= 100000:
            raise ScrapeError("Max rows must be between 1 and 100000.")
        if not math.isfinite(self.delay) or not 0 <= self.delay <= 300:
            raise ScrapeError("Delay must be between 0 and 300 seconds.")
        if not math.isfinite(self.timeout) or not 1 <= self.timeout <= 120:
            raise ScrapeError("Timeout must be between 1 and 120 seconds.")
        if not 0 <= self.max_depth <= 5:
            raise ScrapeError("Linked-page depth must be between 0 and 5.")
        if not 0 <= self.scroll_steps <= 200:
            raise ScrapeError("Browser scroll steps must be between 0 and 200.")
        if not math.isfinite(self.scroll_wait) or not 0.1 <= self.scroll_wait <= 10:
            raise ScrapeError("Browser scroll wait must be between 0.1 and 10 seconds.")
        if not math.isfinite(self.max_duration) or not 1 <= self.max_duration <= 3600:
            raise ScrapeError("Collection time limit must be between 1 and 3600 seconds.")
        if self.json_pointer and (not self.json_pointer.startswith("/") or len(self.json_pointer) > 500):
            raise ScrapeError("JSON pointer must start with / and be shorter than 500 characters.")
        if not isinstance(self.fields, dict) or len(self.fields) > 20:
            raise ScrapeError("Custom fields must be an object with at most 20 named columns.")
        for name, rule in self.fields.items():
            if not isinstance(name, str) or not name.strip() or len(name) > 80 or name in ("Type", "Source URL", "Collected at") or not isinstance(rule, dict):
                raise ScrapeError("Custom fields need non-empty column names; Type and provenance names are reserved.")
            if set(rule) - {"selector", "attribute", "multiple", "required"}:
                raise ScrapeError("Field rules support selector, attribute, multiple and required only.")
            if any(key in rule and not isinstance(rule[key], bool) for key in ("multiple", "required")):
                raise ScrapeError("Field multiple and required settings must be true or false.")
            selector = rule.get("selector", "")
            if not isinstance(selector, str) or len(selector) > 500:
                raise ScrapeError("Field selectors must be strings shorter than 500 characters.")
            try:
                if selector:
                    soupsieve.compile(selector)
            except soupsieve.SelectorSyntaxError as exc:
                raise ScrapeError(f"Invalid field selector for {name}: {exc}") from exc
            if not isinstance(rule.get("attribute", "text"), str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_:-]*", rule.get("attribute", "text")):
                raise ScrapeError("Field attributes must be plain attribute names, text or html.")
        for selector in (self.selector, self.next_selector):
            if selector:
                try:
                    soupsieve.compile(selector)
                except soupsieve.SelectorSyntaxError as exc:
                    raise ScrapeError(f"Invalid CSS selector: {exc}") from exc
        if self.mode == "Custom" and not self.selector:
            raise ScrapeError("Custom mode needs a Content CSS selector in Advanced options.")


@dataclass
class ScrapeResult:
    records: list[dict] = field(default_factory=list)
    pages: int = 0
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
    limited: bool = False


@dataclass
class Page:
    url: str
    html: str
    content_type: str = "text/html"
    headers: dict = field(default_factory=dict)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HttpClient:
    def __init__(self, timeout, stop, log, network=None):
        self.timeout, self.stop, self.log = timeout, stop, log
        self.network = network
        self.opener = build_opener(*(network.handlers() if network else []), HTTPCookieProcessor(CookieJar()), NoRedirect())

    def wait(self, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.network:
                self.network.consume()
            if self.stop.wait(min(.25, max(0, deadline-time.monotonic()))):
                raise Cancelled()

    def get(self, url, *, html_only=True, before_request=None):
        redirects = 0
        attempt = 0
        while True:
            if self.stop.is_set():
                raise Cancelled()
            if self.network:
                self.network.consume()
            if before_request:
                before_request(url)
            request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8", "Accept-Encoding": "identity"})
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    kind = response.headers.get_content_type()
                    if html_only and kind not in ("text/html", "application/xhtml+xml"):
                        raise ScrapeError(f"This URL returns {kind}, not a web page. Use a page URL instead.")
                    declared = response.headers.get("Content-Length", "")
                    if declared.isdigit() and int(declared) > MAX_BYTES:
                        raise ScrapeError("The page exceeds the 10 MB download limit. Choose a smaller page.")
                    chunks, size = [], 0
                    deadline = time.monotonic() + self.timeout
                    while True:
                        if self.stop.is_set():
                            raise Cancelled()
                        if time.monotonic() > deadline:
                            raise ScrapeError("The page took too long to download. Try again or increase the timeout.")
                        chunk = response.read1(65536)
                        if not chunk:
                            break
                        size += len(chunk)
                        if self.network:
                            self.network.consume(len(chunk))
                        if size > MAX_BYTES:
                            raise ScrapeError("The page exceeds the 10 MB download limit. Choose a smaller page.")
                        chunks.append(chunk)
                    raw = b"".join(chunks)
                    encoding = response.headers.get("Content-Encoding", "").lower().strip()
                    if encoding in ("gzip", "deflate"):
                        try:
                            decoder = zlib.decompressobj(16 + zlib.MAX_WBITS if encoding == "gzip" else zlib.MAX_WBITS)
                            raw = decoder.decompress(raw, MAX_BYTES + 1)
                        except zlib.error as exc:
                            raise ScrapeError("The website returned damaged compressed content. Try browser rendering.") from exc
                        if len(raw) > MAX_BYTES or decoder.unconsumed_tail:
                            raise ScrapeError("The decompressed page exceeds the 10 MB limit.")
                        if not decoder.eof:
                            raise ScrapeError("The website returned an incomplete compressed page. Try again.")
                    elif encoding not in ("", "identity"):
                        raise ScrapeError(f"The website uses unsupported {encoding} compression. Choose browser rendering.")
                    charset = response.headers.get_content_charset()
                    decoded = UnicodeDammit(raw, [charset] if charset else [], is_html=html_only).unicode_markup
                    return Page(url, decoded or "", kind, {key.lower(): value for key, value in response.headers.items()})
            except HTTPError as exc:
                code, headers = exc.code, exc.headers
                exc.close()
                if code in (301, 302, 303, 307, 308) and headers.get("Location"):
                    redirects += 1
                    if redirects > 5:
                        raise ScrapeError("The website redirected too many times. Check the URL.") from exc
                    url = absolute_url(url, headers["Location"])
                    if not url:
                        raise ScrapeError("The website redirected to an unsupported URL.") from exc
                    continue
                if code in (429, 500, 502, 503, 504) and attempt < 2:
                    attempt += 1
                    retry_after = headers.get("Retry-After", "")
                    wait = 2 ** attempt
                    if retry_after:
                        try:
                            wait = float(retry_after)
                        except ValueError:
                            try:
                                wait = (parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds()
                            except (ValueError, TypeError, OverflowError):
                                pass
                        if not math.isfinite(wait) or wait > 60:
                            raise ScrapeError("The website asked for a longer pause. Try again later.") from exc
                    self.log(f"HTTP {code}: retry {attempt}/2 in {max(0, wait):g}s…")
                    self.wait(max(0, wait))
                    continue
                messages = {401: "This page requires sign-in. Use a public page or an official API.", 403: "The website refused access. Try an allowed public page or its official API.", 404: "Page not found. Check the URL.", 429: "The website is rate limiting requests. Try again later with a longer delay."}
                error = ScrapeError(messages.get(code, f"The website returned HTTP {code}. Try again later."))
                error.status = code
                raise error from exc
            except (URLError, TimeoutError, socket.timeout, OSError, HTTPException) as exc:
                if attempt < 2:
                    attempt += 1
                    self.log(f"Connection interrupted. Retry {attempt}/2…")
                    self.wait(2 ** attempt)
                    continue
                raise ScrapeError(f"Could not connect to {url}. Check your internet connection and the URL. ({exc})") from exc


class RobotsPolicy:
    def __init__(self, client, log):
        self.client, self.log = client, log
        self.cache = {}

    def check(self, url):
        host = origin(url)
        if host not in self.cache:
            robot_url = host + "/robots.txt"
            parser = RobotFileParser(robot_url)
            try:
                # Rules may be hosted at a canonical HTTPS URL or on a CDN.
                page = self.client.get(robot_url, html_only=False)
                if re.search(r"<\s*(?:!doctype|html)\b", page.html, re.I):
                    raise RobotsError("The website returned HTML for robots.txt, so its rules could not be verified.")
                parser.parse(page.html.splitlines())
            except ScrapeError as exc:
                if getattr(exc, "status", None) == 404:
                    parser.parse([])
                elif getattr(exc, "status", None) in (401, 403):
                    parser.disallow_all = True
                else:
                    raise RobotsError(f"Could not verify this website's robots.txt rules: {exc}") from exc
            self.cache[host] = parser
        parser = self.cache[host]
        if not parser.can_fetch(USER_AGENT, url):
            raise RobotsError(f"robots.txt asks Scripy not to collect {url}.")
        delays = [parser.crawl_delay(USER_AGENT) or 0]
        rate = parser.request_rate(USER_AGENT)
        if rate and rate.requests:
            delays.append(rate.seconds / rate.requests)
        return max(delays)


def clean_text(node):
    return " ".join(node.stripped_strings) if node else ""


def link_for(node, base):
    link = node if node.name == "a" else node.select_one("a[href]")
    return absolute_url(base, link.get("href")) if link else ""


def image_for(node, base):
    image = node if node.name == "img" else node.select_one("img")
    if not image:
        return ""
    src = image.get("data-src") or image.get("data-original") or image.get("src")
    if (not src or src.startswith("data:")) and image.get("srcset"):
        src = image["srcset"].split(",")[0].strip().split(" ")[0]
    return absolute_url(base, src)


def embedded_products(soup, base):
    """Read product-shaped objects from public JSON without evaluating script code."""
    rows = []
    budget = 100000

    def pick(value, *names):
        mapped = {str(k).replace("_", "").casefold(): v for k, v in value.items()}
        for name in names:
            found = mapped.get(name.replace("_", "").casefold())
            if found is not None and found != "":
                return found
        return ""

    def visit(value, depth=0):
        nonlocal budget
        budget -= 1
        if budget < 0 or depth > 40:
            return
        if isinstance(value, list):
            for child in value:
                visit(child, depth + 1)
        elif isinstance(value, dict):
            title = pick(value, "productName", "goodsName", "spuName", "name", "title")
            price = pick(value, "salePrice", "sellingPrice", "price", "retailPrice", "minPrice")
            url = pick(value, "productUrl", "goodsUrl", "detailUrl", "url", "href")
            image = pick(value, "imageUrl", "mainImage", "coverImage", "image", "images", "thumbnail")
            if isinstance(image, list):
                image = image[0] if image else ""
            if isinstance(image, dict):
                image = pick(image, "url", "src", "imageUrl")
            currency = pick(value, "currency", "priceCurrency", "currencyCode")
            if isinstance(price, dict):
                currency = currency or pick(price, "currency", "currencyCode")
                price = pick(price, "amount", "value", "salePrice", "price")
            # Require several product attributes to avoid treating arbitrary app state as products.
            if isinstance(title, str) and isinstance(price, (str, int, float)) and price != "" and (absolute_url(base, url) or absolute_url(base, image)):
                rows.append({"Type": "Product", "Title": title, "Price": str(price), "Currency": str(currency), "URL": absolute_url(base, url) or base, "Image URL": absolute_url(base, image), "SKU": str(pick(value, "sku", "skuId", "goodsId", "productId", "spuId")), "Brand": str(pick(value, "brandName", "brand")), "Description": str(pick(value, "description", "productDescription"))})
            for child in value.values():
                if isinstance(child, (dict, list)):
                    visit(child, depth + 1)

    for script in soup.select("script"):
        body = script.string or ""
        try:
            if script.get("type", "").lower() == "application/json" or script.get("id") == "__NEXT_DATA__":
                visit(json.loads(body))
            elif not script.get("src"):
                match = re.search(r"(?:window\.)?(?:__INITIAL_STATE__|__PRELOADED_STATE__|__NUXT__|\$preData)\s*=\s*", body)
                if match:
                    value, _ = json.JSONDecoder().raw_decode(body[match.end():].lstrip())
                    visit(value)
        except (ValueError, TypeError, RecursionError):
            continue
    return rows


def _structured_products(soup, base):
    rows = []
    def visit(value):
        if isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            types = value.get("@type", [])
            if isinstance(types, str):
                types = [types]
            if not isinstance(types, list):
                types = []
            if any(str(t).rsplit("/", 1)[-1] == "Product" for t in types) and value.get("name"):
                offer = value.get("offers") or {}
                if isinstance(offer, list):
                    offer = next((item for item in offer if isinstance(item, dict)), {})
                if not isinstance(offer, dict):
                    offer = {}
                price = offer.get("price", offer.get("lowPrice", ""))
                image = value.get("image", "")
                if isinstance(image, list):
                    image = image[0] if image else ""
                if isinstance(image, dict):
                    image = image.get("url", "")
                rows.append({"Type": "Product", "Title": str(value["name"]), "Price": str(price), "Currency": str(offer.get("priceCurrency", "")), "URL": absolute_url(base, value.get("url") or offer.get("url")) or base, "Image URL": absolute_url(base, image), "Availability": str(offer.get("availability", "")).rsplit("/", 1)[-1]})
            for key, child in value.items():
                if key not in ("offers", "image"):
                    visit(child)
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            visit(json.loads(script.string or script.get_text()))
        except (ValueError, TypeError, RecursionError):
            continue
    return rows


def products(soup, base, selector="", strict=False):
    cards = soup.select(selector or CARD_SELECTOR)
    if selector and strict:
        scoped = []
        for root in cards:
            scoped.extend([root] if soupsieve.match(CARD_SELECTOR, root) else root.select(CARD_SELECTOR))
        cards = scoped
    if not cards and not selector:
        # Layout-independent fallback: product detail links with an image or price.
        inferred = set()
        for anchor in soup.select("a[href]"):
            href = absolute_url(base, anchor.get("href"))
            if not href or not re.search(r"/(?:products?|details?|goods|item|catalogue)/", urlsplit(href).path, re.I):
                continue
            candidate = anchor
            for parent in [anchor, *list(anchor.parents)[:3]]:
                text = clean_text(parent)
                if len(text) > 1500:
                    break
                if PRICE.search(text):
                    candidate = parent
                    break
            if not candidate.select_one("img") and not PRICE.search(clean_text(candidate)):
                continue
            if id(candidate) not in inferred:
                inferred.add(id(candidate))
                cards.append(candidate)
    structured = (_structured_products(soup, base) + embedded_products(soup, base)) if not selector else []
    rows = list(structured)
    seen = {(row["URL"], row["Title"].casefold()) for row in rows}
    for card in cards:
        if card.name in ("button", "input", "select", "option"):
            continue
        if not selector:
            nested = [child for child in card.select(CARD_SELECTOR) if child.name not in ("button", "input", "select", "option") and child.select_one("a[href]") and (child.select_one("h1,h2,h3,h4") or PRICE.search(clean_text(child)))]
            if len(nested) > 1 or any(child.select_one("img") and PRICE.search(clean_text(child)) for child in nested):
                continue
        title_node = card.select_one("[itemprop='name'], h1, h2, h3, h4, .product-title, .product-name, [class*='product-name'], [class*='ProductName']")
        title_link = title_node.select_one("a") if title_node else None
        title = ((title_link.get("title") or title_link.get("aria-label")) if title_link else "") or clean_text(title_node)
        if not title:
            image = card.select_one("img")
            title = (image.get("alt", "") if image else "") or clean_text(card)[:200]
        if not title:
            continue
        price_node = next((node for css in ("[itemprop='price']", ".price_color", ".price", "[class*='Price']", "[class*='price']") if (node := card.select_one(css)) is not None), None)
        price = (price_node.get("content") or clean_text(price_node)) if price_node else ""
        match = PRICE.search(price or clean_text(card))
        if match:
            price = match.group(0)
        url = link_for(title_node, base) if title_node else ""
        url = url or link_for(card, base) or base
        identity = (url, title.casefold())
        if identity in seen:
            continue
        seen.add(identity)
        currency = card.select_one("[itemprop='priceCurrency']")
        currency_text = currency.get("content", clean_text(currency)) if currency else ""
        if not currency_text:
            currency_text = next((code for symbol, code in (("£", "GBP"), ("€", "EUR"), ("₹", "INR"), ("Rs", "INR"), ("USD", "USD"), ("GBP", "GBP"), ("EUR", "EUR"), ("INR", "INR")) if symbol in price), "")
        stock = card.select_one("[itemprop='availability'], .availability")
        rows.append({"Type": "Product", "Title": title, "Price": price, "Currency": currency_text, "URL": url, "Image URL": image_for(card, base), "Availability": (stock.get("href") or stock.get("content") or clean_text(stock)).rsplit("/", 1)[-1] if stock else ""})
    return rows


def image_rows(soup, base, selector=""):
    roots = soup.select(selector) if selector else [soup]
    rows, seen = [], set()
    for root in roots:
        for image in ([root] if root.name == "img" else root.select("img")):
            url = image_for(image, base)
            if not url or url in seen:
                continue
            seen.add(url)
            rows.append({"Type": "Image", "Title": image.get("alt") or image.get("title") or "", "URL": url, "Image URL": url, "Width": image.get("width", ""), "Height": image.get("height", "")})
    return rows


def metadata_rows(soup, base):
    description = soup.select_one('meta[name="description"], meta[property="og:description"]')
    canonical = soup.select_one('link[rel~="canonical"]')
    language = soup.html.get("lang", "") if soup.html else ""
    page = {"Type": "Page", "Title": clean_text(soup.title), "Description": description.get("content", "") if description else "", "URL": base, "Canonical URL": absolute_url(base, canonical.get("href")) if canonical else "", "Language": language}
    rows = [page]
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            value = json.loads(script.string or script.get_text())
        except (ValueError, TypeError):
            continue
        rows.append({"Type": "Structured data", "URL": base, "Data": json.dumps(value, ensure_ascii=False)})
    for node in soup.select("video[src], audio[src], video source[src], audio source[src]"):
        url = absolute_url(base, node.get("src"))
        if url:
            parent = node.find_parent(["video", "audio"])
            rows.append({"Type": (parent.name if parent else node.name).title(), "URL": url})
    return rows


def needs_browser(html, mode, rows, selector=""):
    soup = BeautifulSoup(html, "html.parser")
    if not soup.select_one('script:not([type="application/ld+json"]):not([type="application/json"])'):
        return False
    if mode in ("Products", "Custom", "Images"):
        return not rows
    if selector and not soup.select(selector):
        return True
    for node in soup.select("script,style,noscript,template"):
        node.decompose()
    content = clean_text(soup.body or soup)
    return len(content) < 400 or "enable javascript" in content.casefold()


def links(soup, base, selector=""):
    roots = soup.select(selector) if selector else [soup]
    rows, seen = [], set()
    for root in roots:
        for a in ([root] if root.name == "a" and root.has_attr("href") else root.select("a[href]")):
            url = absolute_url(base, a["href"])
            if not url or url in seen:
                continue
            seen.add(url)
            rows.append({"Type": "Link", "Title": clean_text(a) or a.get("aria-label") or a.get("title") or url, "URL": url, "Image URL": image_for(a, base)})
    return rows


def tables(soup, base, selector=""):
    roots = soup.select(selector) if selector else [soup]
    all_tables = []
    for root in roots:
        for table in ([root] if root.name == "table" else root.select("table")):
            if not any(table is other for other in all_tables):
                all_tables.append(table)
    records = []
    for index, table in enumerate(all_tables, 1):
        grid, spans, heading_rows = [], {}, []
        for ri, tr in enumerate(tr for tr in table.select("tr") if tr.find_parent("table") is table):
            row, col = [], 0
            cells = tr.find_all(["th", "td"], recursive=False)
            if not cells:
                continue
            def consume_spans():
                nonlocal col
                while (ri, col) in spans:
                    row.append(spans[(ri, col)])
                    col += 1
            for cell in cells:
                consume_spans()
                text = clean_text(cell)
                try:
                    colspan = min(100, max(1, int(cell.get("colspan", 1))))
                    rowspan = min(100, max(1, int(cell.get("rowspan", 1))))
                except (ValueError, TypeError):
                    colspan = rowspan = 1
                for offset in range(colspan):
                    row.append(text)
                    for ahead in range(1, rowspan):
                        spans[(ri + ahead, col + offset)] = text
                col += colspan
            consume_spans()
            grid.append(row)
            heading_rows.append(all(cell.name == "th" for cell in cells))
        if not grid:
            continue
        width = max(map(len, grid))
        has_header = heading_rows[0]
        raw_headers = grid[0] if has_header else []
        used = {"Type", "Table", "Source URL", "Collected at"}
        headers = []
        for ci in range(width):
            label = (raw_headers[ci] if ci < len(raw_headers) else "") or f"Column {ci + 1}"
            unique, n = label, 2
            while unique in used:
                unique = f"{label} ({n})"
                n += 1
            used.add(unique)
            headers.append(unique)
        for row in grid[1:] if has_header else grid:
            if any(row):
                records.append({"Type": "Table row", "Table": index, **{header: row[i] if i < len(row) else "" for i, header in enumerate(headers)}})
    return records


def text_rows(soup, base, selector="", custom=False):
    for node in soup.select("script, style, noscript, template"):
        node.decompose()
    if selector:
        nodes = soup.select(selector)
    else:
        root = soup.select_one("main, article, [role='main']") or soup.body or soup
        nodes = root.select("h1, h2, h3, h4, p, li, blockquote")
        nodes = [n for n in nodes if not n.find_parent(["nav", "footer", "header"])]
        selected = {id(node) for node in nodes}
        for node in root.select("div,span,section"):
            direct = " ".join(str(text).strip() for text in node.find_all(string=True, recursive=False)).strip()
            if len(direct) >= 30 and not node.find_parent(["nav", "footer", "header"]) and not any(id(parent) in selected for parent in node.parents):
                nodes.append(node)
                selected.add(id(node))
        if not nodes:
            nodes = [root]
    return [{"Type": "Custom" if custom else "Text", "Element": node.name, "Text": clean_text(node), "URL": link_for(node, base), "Image URL": image_for(node, base)} for node in nodes if clean_text(node)]


def extract(html, base_url, mode="Automatic", selector="", fields=None):
    soup = BeautifulSoup(html, "html.parser")
    declared_base = soup.select_one("base[href]")
    base = absolute_url(base_url, declared_base.get("href")) if declared_base else base_url
    base = base or base_url
    if fields and mode == "Custom":
        from scripy_documents import custom_fields
        rows = custom_fields(soup, base, selector, fields, absolute_url)
    elif mode == "All data":
        meta = metadata_rows(soup, base) if not selector else []
        rows = (products(soup, base, selector, strict=True) + tables(soup, base, selector)
                + links(soup, base, selector) + image_rows(soup, base, selector)
                + text_rows(soup, base, selector) + meta)
    elif mode == "Automatic":
        if selector and not soup.select(selector):
            return [], soup
        rows = products(soup, base, selector, strict=True) or tables(soup, base, selector) or links(soup, base, selector)
    elif mode == "Products":
        rows = products(soup, base, selector)
    elif mode == "Links":
        rows = links(soup, base, selector)
    elif mode == "Tables":
        rows = tables(soup, base, selector)
    elif mode == "Images":
        rows = image_rows(soup, base, selector)
    elif mode == "Structured":
        rows = [row for row in metadata_rows(soup, base) if row["Type"] == "Structured data"]
    else:
        rows = text_rows(soup, base, selector, custom=mode == "Custom")
    return rows, soup


def extract_page(page, config):
    from scripy_documents import HTML_TYPES, structured
    if page.content_type in HTML_TYPES:
        return extract(page.html, page.url, config.mode, config.selector, config.fields)
    try:
        rows, next_url = structured(page.html, page.url, page.content_type, json_pointer=config.json_pointer, limit=config.max_records, headers=page.headers)
    except ValueError as exc:
        raise ScrapeError(str(exc)) from exc
    soup = BeautifulSoup("", "html.parser")
    if next_url:
        soup.append(soup.new_tag("a", href=next_url, rel="next"))
    return rows, soup


def find_next(soup, base, selector=""):
    candidates = soup.select(selector) if selector else soup.select('a[rel~="next"], link[rel~="next"], li.next a, .pagination .next a, a.next, a[aria-label*="Next"], a[aria-label*="next"]')
    if not candidates and not selector:
        candidates = [a for a in soup.select("a[href]") if clean_text(a).casefold() in ("next", "next page", "next ›", "next »", "›", "»")]
    for candidate in candidates:
        if candidate.get("aria-disabled") == "true" or "disabled" in candidate.get("class", []) or candidate.find_parent(class_="disabled"):
            continue
        anchor = candidate if candidate.has_attr("href") else candidate.select_one("a[href]")
        url = absolute_url(base, anchor.get("href")) if anchor else ""
        if url:
            return url
    return ""


def detect_challenge(html):
    soup = BeautifulSoup(html[:200000], "html.parser")
    title = clean_text(soup.title).casefold()
    title_check = any(phrase in title for phrase in ("just a moment", "access denied", "verify you are human", "attention required", "security check")) or bool(re.fullmatch(r"captcha(?: verification)?[.!\s]*", title))
    short_error_page = len(clean_text(soup.body or soup)) < 2500 and not soup.select_one("article, table, " + CARD_SELECTOR)
    if title_check and short_error_page or soup.select_one("#challenge-running, #challenge-form, #cf-challenge-running"):
        raise ScrapeError("The website returned an access check instead of content. Use an allowed public page or the website's API.")


def browser_environment():
    # Website browser processes do not need service keys or cloud credentials.
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "TEMP", "TMP", "TMPDIR", "DISPLAY", "WAYLAND_DISPLAY",
        "XDG_RUNTIME_DIR", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "FONTCONFIG_PATH",
        "SSL_CERT_FILE", "SSL_CERT_DIR"}
    return {name:value for name,value in os.environ.items() if name.upper() in allowed}


class BrowserRenderer:
    def __init__(self, config, stop, log, network=None):
        self.config, self.stop, self.log = config, stop, log
        self.page = None
        self.runtime = self.browser = self.context = self.proxy = None
        self.network = network or NetworkPolicy(config.public_only, deadline=time.monotonic()+config.max_duration)

    def _launch(self):
        from scripy_security import BrowserProxy
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise ScrapeError("Install browser support with: python -m pip install -r requirements-browser.txt") from exc
        try:
            self.runtime = sync_playwright().start()
            args = ["--disable-quic", "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"]
            proxy = None
            if self.network.public_only:
                self.proxy = BrowserProxy(self.network, self.stop)
                proxy = {"server": self.proxy.start()}
                args.append("--proxy-bypass-list=<-loopback>")
            channels = ("msedge", "chrome", None) if os.name == "nt" else (None,)
            last = None
            for channel in channels:
                try:
                    self.browser = self.runtime.chromium.launch(channel=channel, headless=self.config.headless,
                        chromium_sandbox=True, proxy=proxy, args=args, env=browser_environment())
                    break
                except Exception as exc:
                    last = exc
            if not self.browser:
                raise ScrapeError("No supported browser could start. Install Chrome/Edge or run: python -m playwright install chromium") from last
            self.context = self.browser.new_context(accept_downloads=False, service_workers="block")
            self.page = self.context.new_page()
            self.page.set_default_timeout(self.config.timeout * 1000)
            self.page.on("popup", lambda popup: popup.close())
        except ScrapeError:
            self.close()
            raise
        except Exception as exc:
            self.close()
            raise ScrapeError("The browser runtime could not start. Reinstall browser support and check available memory.") from exc

    def render(self, url, on_snapshot=None):
        if not self.page:
            self._launch()
        if self.stop.is_set():
            raise Cancelled()
        self.log("Rendering JavaScript…")
        try:
            from playwright.sync_api import TimeoutError as BrowserTimeout
            try:
                response = self.page.goto(url, wait_until="domcontentloaded", timeout=self.config.timeout*1000)
                loaded = response is not None
                if response and response.status >= 400:
                    raise ScrapeError(f"The browser received HTTP {response.status}; the website did not provide the requested page.")
            except BrowserTimeout:
                loaded = False
            if loaded is False and not self.page.content():
                raise ScrapeError("The browser could not load this page. Try again or increase the timeout.")
            if loaded is False:
                self.log("Page load timed out; collecting the content already rendered.")
            deadline = time.monotonic() + min(self.config.timeout, 10)
            previous, stable = "", 0
            while time.monotonic() < deadline:
                if self.stop.wait(0.5):
                    raise Cancelled()
                self.network.consume()
                html = self.page.content()
                selector = self.config.selector
                parsed = BeautifulSoup(html, "html.parser")
                if selector:
                    ready = bool(parsed.select(selector))
                elif self.config.mode == "Products":
                    ready = bool(parsed.select(CARD_SELECTOR))
                else:
                    ready = len(clean_text(parsed.body)) > 80
                stable = stable + 1 if html == previous and ready else 0
                previous = html
                if stable >= 3:
                    break
            latest = None

            def publish():
                nonlocal latest
                self.network.consume()
                current = Page(normalize_url(self.page.url), self.page.content())
                if len(current.html.encode("utf-8")) > MAX_BYTES:
                    raise ScrapeError("The rendered page exceeds the 10 MB limit. Collect a smaller section.")
                detect_challenge(current.html)
                changed = latest is None or current.html != latest.html
                latest = current
                keep_going = True
                if on_snapshot and changed:
                    keep_going = on_snapshot(current) is not False
                return changed, keep_going

            _, keep_going = publish()
            unchanged = 0
            clicks = 0
            for step in range(self.config.scroll_steps if keep_going else 0):
                if self.stop.is_set():
                    raise Cancelled()
                # Incremental movement also works with virtualized lists. Capture before
                # the next movement so rows removed from the DOM remain in the export.
                clicked = self.page.evaluate(r"""(canClick) => {
                    if (canClick) {
                        for (const button of document.querySelectorAll('button, a[role="button"]')) {
                            if (!button.disabled && button.getAttribute('aria-disabled') !== 'true'
                                && button.getClientRects().length && !button.closest('form')
                                && /^(load|show|view)\s+more(\s+(products|items|results))?$/i.test(button.textContent.trim())) {
                                button.click(); return true;
                            }
                        }
                    }
                    window.scrollBy(0, Math.max(500, window.innerHeight * 0.85));
                    let moved = 0;
                    for (const element of document.querySelectorAll('main, section, div')) {
                        if (element.clientHeight > 200 && element.scrollHeight > element.clientHeight + 100
                            && /auto|scroll/.test(getComputedStyle(element).overflowY)
                            && element.getClientRects().length) {
                            element.scrollTop += element.clientHeight * 0.85;
                            if (++moved >= 5) break;
                        }
                    }
                    return false;
                }""", clicks < 5)
                if clicked:
                    clicks += 1
                    self.log(f"Loading more items ({clicks}/5)…")
                if self.stop.wait(self.config.scroll_wait):
                    raise Cancelled()
                changed, keep_going = publish()
                if not keep_going:
                    break
                unchanged = 0 if changed or clicked else unchanged + 1
                if unchanged >= 3:
                    self.log("No new rendered content after three checks.")
                    break
                if (step + 1) % 5 == 0:
                    self.log(f"Browser collection: {step + 1}/{self.config.scroll_steps} scroll steps.")
            return latest
        except (Cancelled, ScrapeError):
            raise
        except Exception as exc:
            raise ScrapeError(f"Browser could not read this page: {exc}") from exc

    def close(self):
        for resource, method in ((self.context, "close"), (self.browser, "close"), (self.runtime, "stop"), (self.proxy, "close")):
            if resource is None:
                continue
            try:
                getattr(resource, method)()
            except Exception:
                pass
        self.page = self.context = self.browser = self.runtime = self.proxy = None


def crawl_links(soup, base):
    """Find content pages, leaving account actions and downloads out of exploration."""
    from urllib.parse import parse_qsl, urlencode
    found = []
    seen = set()
    denied = re.compile(r"(?:^|[/_?=&-])(?:logout|log-out|login|signin|signout|register|checkout|cart|basket|delete|remove|unsubscribe|add-to-cart|wishlist|account)(?:$|[/_?=&-])", re.I)
    for anchor in soup.select("a[href]"):
        if anchor.has_attr("download"):
            continue
        url = absolute_url(base, anchor.get("href"))
        if not url or origin(url) != origin(base) or denied.search(urlsplit(url).path + "?" + urlsplit(url).query):
            continue
        parts = urlsplit(url)
        if re.search(r"\.(?:jpg|jpeg|png|webp|gif|svg|ico|pdf|zip|mp4|mp3|css|js|csv|xlsx?|docx?|json|xml)$", parts.path, re.I):
            continue
        query = [(key, val) for key, val in parse_qsl(parts.query, keep_blank_values=True) if not key.casefold().startswith("utm_") and key.casefold() not in ("fbclid", "gclid")]
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
        if url not in seen:
            seen.add(url)
            priority = 0 if re.search(r"/(?:products?|details?|goods|item|catalogue)/", parts.path, re.I) else 1
            found.append((priority, url))
    return [url for _, url in sorted(found, key=lambda pair: pair[0])]


def record_key(row):
    content = {key: value for key, value in row.items() if key not in ("Source URL", "Collected at")}
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class Scraper:
    def __init__(self, config, *, stop=None, log=None, on_records=None, on_checkpoint=None, resume_state=None, initial_records=None):
        self.config = config
        self.stop = stop if stop is not None else threading.Event()
        self.log = log or (lambda _: None)
        self.on_records = on_records or (lambda _: None)
        self.on_checkpoint = on_checkpoint or (lambda _: None)
        self.resume_state = resume_state or {}
        self.initial_records = initial_records or []

    def run(self):
        state = self.resume_state
        result = ScrapeResult(records=list(self.initial_records), pages=state.get("pages", 0))
        network = NetworkPolicy(self.config.public_only, deadline=time.monotonic()+self.config.max_duration)
        client = HttpClient(self.config.timeout, self.stop, self.log, network)
        robots = RobotsPolicy(client, self.log)
        browser = BrowserRenderer(self.config, self.stop, self.log, network) if self.config.browser or self.config.auto_browser else None
        visited = set(state.get("visited", []))
        seen = {record_key(row) for row in result.records}
        scheduled = set(state.get("scheduled", [self.config.url]))
        pending = deque((url, depth) for url, depth in state.get("pending", [(self.config.url, 0)]))
        crawl_origin = state.get("origin")
        attempts = state.get("attempts", 0)
        active = None
        page_recorded = False
        last_request = {}
        advisory_warned = set()
        unavailable_rules = set()

        def check_rules(url):
            host = origin(url)
            if host in unavailable_rules:
                return 0
            try:
                return robots.check(url)
            except RobotsError as exc:
                if self.config.respect_robots:
                    raise
                if host not in advisory_warned:
                    self.log(f"Robots advisory (collection continues): {exc}")
                    advisory_warned.add(host)
                if host not in robots.cache:
                    unavailable_rules.add(host)
                return 0

        def before_request(url):
            if crawl_origin and origin(url) != crawl_origin:
                raise ScrapeError("A linked page redirected to another website. Skipped to keep collection on the original website.")
            delay = max(self.config.delay, check_rules(url))
            host = origin(url)
            remaining = delay - (time.monotonic() - last_request.get(host, -float("inf")))
            if remaining > 0:
                client.wait(remaining)
            last_request[host] = time.monotonic()

        def enqueue(url, depth, *, first=False):
            if url and url not in scheduled and origin(url) == crawl_origin and len(pending) < min(5000, self.config.max_pages*20):
                scheduled.add(url)
                if first:
                    pending.appendleft((url, depth))
                else:
                    pending.append((url, depth))

        def checkpoint():
            pending_state = ([active] if active else []) + list(pending)
            self.on_checkpoint({"pending": pending_state, "visited": sorted(visited - ({active[0]} if active else set())),
                "scheduled": sorted(scheduled), "origin": crawl_origin,
                "attempts": attempts-int(active is not None), "pages": result.pages-int(active is not None and page_recorded)})

        try:
            while pending and attempts < self.config.max_pages:
                network.consume()
                if len(result.records) >= self.config.max_records:
                    result.limited = True
                    break
                if self.stop.is_set():
                    raise Cancelled()
                target, depth = pending.popleft()
                if target in visited:
                    continue
                visited.add(target)
                attempts += 1
                active = (target, depth)
                self.log(f"Page {attempts}/{self.config.max_pages}: {target}")
                page_recorded = False
                latest_page = latest_soup = None

                def capture(page):
                    nonlocal crawl_origin, page_recorded, latest_page, latest_soup
                    if crawl_origin and origin(page.url) != crawl_origin:
                        raise ScrapeError("The browser navigated to another website. Check the page URL.")
                    check_rules(page.url)
                    if page.content_type in ("text/html", "application/xhtml+xml"):
                        detect_challenge(page.html)
                    crawl_origin = crawl_origin or origin(page.url)
                    visited.add(page.url)
                    scheduled.add(page.url)
                    rows, soup = extract_page(page, self.config)
                    latest_page, latest_soup = page, soup
                    batch = []
                    for row in rows:
                        if len(result.records) + len(batch) >= self.config.max_records:
                            break
                        identity = record_key(row)
                        if identity in seen:
                            continue
                        seen.add(identity)
                        batch.append({**row, "Source URL": page.url, "Collected at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
                    result.records.extend(batch)
                    if not page_recorded:
                        result.pages += 1
                        page_recorded = True
                    if batch:
                        self.on_records(batch)
                        self.log(f"Collected {len(batch)} new rows ({len(result.records)} total).")
                    return len(result.records) < self.config.max_records

                try:
                    if self.config.browser:
                        before_request(target)
                        browser.render(target, on_snapshot=capture)
                    else:
                        try:
                            page = client.get(target, html_only=False, before_request=before_request)
                            if page.url != target and page.url in visited:
                                self.log("Redirect points to a visited page. Skipped.")
                                active = None
                                checkpoint()
                                continue
                            if page.content_type in ("text/html", "application/xhtml+xml"):
                                detect_challenge(page.html)
                        except RobotsError:
                            raise
                        except ScrapeError as exc:
                            if not browser or getattr(exc, "status", None) == 404:
                                raise
                            self.log(f"Standard download could not read this page; trying the browser: {exc}")
                            browser.render(target, on_snapshot=capture)
                        else:
                            rows, _ = extract_page(page, self.config)
                            render = browser and page.content_type in ("text/html", "application/xhtml+xml") and needs_browser(page.html, self.config.mode, rows, self.config.selector)
                            capture(page)
                            if render and len(result.records) < self.config.max_records:
                                self.log("JavaScript content detected. Switching to browser collection.")
                                browser.render(page.url, on_snapshot=capture)
                except ScrapeError as exc:
                    if not result.pages and not result.records and not pending:
                        raise
                    result.errors.append(f"{target}: {exc}")
                    self.log(f"Page could not be fully collected; completed rows are kept: {exc}")
                    if not self.config.explore:
                        break
                    if latest_soup is None:
                        active = None
                        checkpoint()
                        continue
                if len(result.records) >= self.config.max_records:
                    self.log("Row limit reached.")
                    result.limited = True
                    active = None
                    checkpoint()
                    break
                if self.stop.is_set():
                    raise Cancelled()
                if latest_soup is not None:
                    base_tag = latest_soup.select_one("base[href]")
                    base = absolute_url(latest_page.url, base_tag.get("href")) if base_tag else latest_page.url
                    next_url = find_next(latest_soup, base or latest_page.url, self.config.next_selector)
                    enqueue(next_url, depth, first=True)
                    if self.config.explore and depth < self.config.max_depth:
                        for url in crawl_links(latest_soup, base or latest_page.url):
                            enqueue(url, depth + 1)
                if not pending:
                    self.log("No more unvisited content links within the selected scope.")
                active = None
                checkpoint()
            if pending and attempts >= self.config.max_pages:
                self.log(f"Page budget reached. {len(pending)} discovered links remain; increase Max pages to collect more.")
                result.limited = True
        except Cancelled:
            result.cancelled = True
            self.log("Stopped. Completed rows are ready to export.")
        except ScrapeError as exc:
            if not result.pages:
                raise
            result.errors.append(str(exc))
            self.log(f"Stopped with completed rows preserved: {exc}")
        except NetworkDenied as exc:
            result.errors.append(str(exc))
            result.limited = True
            self.log(str(exc))
        finally:
            try:
                checkpoint()
            finally:
                if browser:
                    browser.close()
        return result


def export_records(records, path):
    """Atomic writes; CSV cells are escaped for safe opening in spreadsheets."""
    path = Path(path).expanduser().absolute()
    fmt = path.suffix.lower()
    if fmt not in (".csv", ".json"):
        raise ValueError("Choose a filename ending in .csv or .json.")
    if not records:
        raise ValueError("There are no rows to export.")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig" if fmt == ".csv" else "utf-8", newline="", dir=path.parent, prefix=".scripy-", suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            if fmt == ".json":
                json.dump(records, file, ensure_ascii=False, indent=2)
                file.write("\n")
            else:
                fields = list(dict.fromkeys(key for row in records for key in row))
                def safe(value):
                    if isinstance(value, (dict, list)):
                        value = json.dumps(value, ensure_ascii=False)
                    if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))):
                        return "'" + value
                    return value
                writer = csv.writer(file)
                writer.writerow([safe(key) for key in fields])
                for row in records:
                    writer.writerow([safe(row.get(key, "")) for key in fields])
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
