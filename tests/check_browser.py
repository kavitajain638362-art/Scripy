"""Optional integration check using an installed Chrome/Edge browser."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripy_core import ScrapeConfig, Scraper
from support import website


with website() as (base, routes, calls):
    for path, expected, automatic in [("/dynamic", 1, True), ("/virtualized", 3, False), ("/load-more", 3, False)]:
        config = ScrapeConfig(base + path, mode="Products", browser=not automatic, auto_browser=automatic, timeout=15, delay=0, scroll_steps=8, scroll_wait=0.2)
        result = Scraper(config, log=print).run()
        assert len(result.records) == expected, result
        assert not result.errors, result.errors
        if path == "/virtualized":
            assert {row["Title"] for row in result.records} == {"Virtual 0", "Virtual 1", "Virtual 2"}
        print(f"Browser integration passed: {path}, {len(result.records)} products.", flush=True)
