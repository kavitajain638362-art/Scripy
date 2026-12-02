"""Opt-in live checks with real exports and an honest completeness report."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripy_core import ScrapeConfig, ScrapeError, Scraper, export_records


parser = argparse.ArgumentParser()
parser.add_argument("--site", choices=("books", "quotes", "urbanic", "all"), default="books")
parser.add_argument("--output", type=Path, default=Path("scraped_data_v3"))
args = parser.parse_args()
folder = args.output / datetime.now().strftime("%Y%m%d_%H%M%S")
folder.mkdir(parents=True, exist_ok=True)
cases = {
    "books": ("https://books.toscrape.com/", 10),
    "quotes": ("https://quotes.toscrape.com/", 3),
    "urbanic": ("https://uk.urbanic.com/campaign/tops-286", 1),
}
report = {}
for name, (url, pages) in cases.items():
    if args.site not in (name, "all"):
        continue
    config = ScrapeConfig(url, mode="All data", max_pages=pages, max_records=25000, delay=1, timeout=25, auto_browser=True, respect_robots=False, scroll_steps=20)
    try:
        result = Scraper(config, log=lambda message: print(message, flush=True)).run()
        counts = dict(Counter(row["Type"] for row in result.records))
        if result.records:
            export_records(result.records, folder / f"{name}.json")
            export_records(result.records, folder / f"{name}.csv")
        report[name] = {"url": url, "pages": result.pages, "rows": len(result.records), "types": counts, "errors": result.errors, "cancelled": result.cancelled}
    except ScrapeError as exc:
        report[name] = {"url": url, "pages": 0, "rows": 0, "types": {}, "errors": [str(exc)]}
    print(name, json.dumps(report[name], ensure_ascii=True), flush=True)
    (folder / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
print("Exports and completeness report:", folder.resolve(), flush=True)
