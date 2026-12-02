"""Structured document and user-defined field extraction, with bounded output."""
import csv
import io
import json
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

RESERVED = {"Type", "Source URL", "Collected at"}
JSON_TYPES = {"application/json", "application/ld+json"}
XML_TYPES = {"application/xml", "text/xml", "application/rss+xml", "application/atom+xml"}
CSV_TYPES = {"text/csv", "application/csv", "text/tab-separated-values"}
HTML_TYPES = {"text/html", "application/xhtml+xml"}
SUPPORTED_TYPES = HTML_TYPES | JSON_TYPES | XML_TYPES | CSV_TYPES | {"text/plain"}


def pointer(value, path):
    if not path:
        return value
    if not path.startswith("/"):
        raise ValueError("JSON pointer must start with /, for example /data/items.")
    try:
        for part in path.split("/")[1:]:
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list) and not re.fullmatch(r"0|[1-9][0-9]*", part):
                raise ValueError("Invalid array index.")
            value = value[int(part)] if isinstance(value, list) else value[part]
        return value
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        raise ValueError("The JSON pointer did not match this response.") from exc


def flatten(value, prefix="", depth=0):
    if depth > 30:
        raise ValueError("The response is nested too deeply to export safely.")
    if not isinstance(value, dict):
        return {prefix or "Value": value}
    row = {}
    for key, child in value.items():
        label = f"{prefix}.{key}" if prefix else str(key)
        if label in RESERVED:
            label = "Data." + label
        if isinstance(child, dict):
            row.update(flatten(child, label, depth + 1))
        else:
            row[label] = child
        if len(row) > 200:
            raise ValueError("This response has more than 200 columns. Select a narrower JSON pointer.")
    return row


def web_url(base, value):
    if not isinstance(value, str):
        return ""
    result = urljoin(base, value)
    return result if urlsplit(result).scheme in ("http", "https") else ""


def next_link(headers, value=None, base=""):
    link = headers.get("link", "")
    for item in link.split(","):
        match = re.search(r'<([^>]+)>\s*;[^,]*\brel\s*=\s*["\']?next\b', item, re.I)
        if match:
            return web_url(base, match.group(1))
    if isinstance(value, dict):
        links = value.get("links")
        candidate = value.get("next") or value.get("next_url") or (links.get("next") if isinstance(links, dict) else None)
        if isinstance(candidate, dict):
            candidate = candidate.get("href") or candidate.get("url")
        return web_url(base, candidate)
    return ""


def structured(text, url, mime, *, json_pointer="", limit=1000, headers=None):
    mime = mime.split(";", 1)[0].lower()
    headers = headers or {}
    try:
        if mime in JSON_TYPES or mime.endswith("+json"):
            document = json.loads(text.lstrip("\ufeff"))
            value = pointer(document, json_pointer)
            if not json_pointer:
                for _ in range(5):
                    if not isinstance(value, dict):
                        break
                    candidate = next((value[key] for key in ("items", "results", "records", "products", "data") if isinstance(value.get(key), (list, dict))), None)
                    if candidate is None:
                        break
                    value = candidate
            values = value if isinstance(value, list) else [value]
            rows = [{"Type": "JSON", **flatten(item)} for item in values[:limit]]
            return rows, next_link(headers, document, url)
        if mime in CSV_TYPES or mime == "text/plain" and urlsplit(url).path.lower().endswith((".csv", ".tsv")):
            dialect = "excel-tab" if mime == "text/tab-separated-values" or urlsplit(url).path.lower().endswith(".tsv") else "excel"
            reader = csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), dialect=dialect)
            raw = next(reader, [])
            if not raw or len(raw) > 200:
                raise ValueError("CSV needs a header row with at most 200 columns.")
            names, used = [], set(RESERVED)
            for index, label in enumerate(raw):
                label = label.strip() or f"Column {index + 1}"
                unique, suffix = label, 2
                while unique in used:
                    unique = f"{label} ({suffix})"
                    suffix += 1
                names.append(unique)
                used.add(unique)
            rows = []
            for values in reader:
                if not values:
                    continue
                if len(values) > len(names):
                    raise ValueError("CSV contains rows wider than its header. Check the delimiter.")
                rows.append({"Type": "CSV", **{name: values[i] if i < len(values) else "" for i, name in enumerate(names)}})
                if len(rows) >= limit:
                    break
            return rows, next_link(headers, base=url)
        if mime in XML_TYPES or mime.endswith("+xml"):
            root = ElementTree.fromstring(text)
            local = lambda tag: tag.rsplit("}", 1)[-1]
            entries = [node for node in root.iter() if local(node.tag) in ("item", "entry")]
            rows = []
            if entries:
                for entry in entries[:limit]:
                    values = {}
                    for child in entry:
                        key = local(child.tag)
                        value = " ".join(child.itertext()).strip()
                        if key == "link":
                            value = web_url(url, child.get("href") or value)
                        if key in ("description", "summary", "content"):
                            value = BeautifulSoup(value, "html.parser").get_text(" ", strip=True)
                        values[key] = value
                    rows.append({"Type": "Feed", **flatten(values)})
            else:
                def xml_value(node, depth=0):
                    if depth > 30:
                        raise ValueError("XML is nested too deeply.")
                    if not list(node):
                        return " ".join(node.itertext()).strip()
                    result = {"@" + key: val for key, val in node.attrib.items()}
                    for child in node:
                        key, value = local(child.tag), xml_value(child, depth + 1)
                        if key in result:
                            result[key] = [*result[key], value] if isinstance(result[key], list) else [result[key], value]
                        else:
                            result[key] = value
                    return result
                children = list(root)
                items = children if children and len({local(child.tag) for child in children}) == 1 else [root]
                rows = [{"Type": "XML", **flatten(xml_value(node))} for node in items[:limit]]
            return rows, next_link(headers, base=url)
        if mime == "text/plain":
            return ([{"Type": "Text", "Text": text.strip()}] if text.strip() else []), ""
        raise ValueError(f"Unsupported response type: {mime}. Supported: HTML, JSON, CSV, XML, feeds and plain text.")
    except (json.JSONDecodeError, csv.Error, ElementTree.ParseError, DefusedXmlException, RecursionError) as exc:
        raise ValueError(f"The response could not be parsed as {mime}: {exc}") from exc


def custom_fields(soup, url, record_selector, rules, resolve):
    rows = []
    for record in soup.select(record_selector):
        row, valid = {"Type": "Custom"}, True
        for name, rule in rules.items():
            selector = rule.get("selector", "")
            elements = [record] if selector in ("", ":scope") else record.select(selector)
            values = []
            for element in elements:
                attribute = rule.get("attribute", "text")
                value = element.get_text(" ", strip=True) if attribute == "text" else str(element.decode_contents()) if attribute == "html" else element.get(attribute, "")
                if attribute in ("href", "src", "data-src"):
                    value = resolve(url, value)
                if isinstance(value, list):
                    value = " ".join(value)
                if value:
                    values.append(value)
                if not rule.get("multiple") and values:
                    break
            if rule.get("required") and not values:
                valid = False
                break
            row[name] = values if rule.get("multiple") else values[0] if values else ""
        if valid:
            rows.append(row)
    return rows
