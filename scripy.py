"""Scripy desktop app. Run with --help for the command-line interface."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from scripy_core import MODES, ScrapeConfig, ScrapeError, Scraper, export_records


def create_app():
    from scripy_ui import ScripyApp
    return ScripyApp()


def launch_desktop():
    create_app().mainloop()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scripy: collect products, tables, links or text from public web pages. Launch without arguments for the desktop app.")
    parser.add_argument("url", nargs="?", help="Website URL")
    parser.add_argument("-o", "--output", type=Path, help="Output .csv or .json (required for command-line collection)")
    mode_choices = {m.lower().replace(" ", "-"): m for m in MODES}
    parser.add_argument("--mode", choices=mode_choices, default="automatic")
    parser.add_argument("--pages", type=int, default=1, help="Page request budget, 1–1000")
    parser.add_argument("--limit", type=int, default=1000, help="Maximum rows, 1–100000")
    parser.add_argument("--delay", type=float, default=1, help="Delay between pages in seconds")
    parser.add_argument("--timeout", type=float, default=20, help="Per-request timeout in seconds")
    parser.add_argument("--selector", default="", help="CSS selector restricting extraction")
    parser.add_argument("--next-selector", default="", help="CSS selector for the Next link")
    parser.add_argument("--browser", action="store_true", help="Render JavaScript using installed Chrome/Edge")
    parser.add_argument("--auto-browser", action="store_true", help="Automatically render JavaScript shells or retry normal browser loading after a download failure")
    parser.add_argument("--show-browser", action="store_true", help="Show the browser window")
    parser.add_argument("--robots", choices=("respect", "advisory"), default="respect", help="Whether robots.txt stops collection or is logged as advice")
    parser.add_argument("--explore", action="store_true", help="Also follow content links on the same website")
    parser.add_argument("--depth", type=int, default=2, help="Maximum linked-page depth, 0–5")
    parser.add_argument("--scrolls", type=int, default=20, help="Maximum browser scroll steps, 0–200")
    parser.add_argument("--scroll-wait", type=float, default=1, help="Seconds to wait after scrolling, 0.1–10")
    args = parser.parse_args(argv)
    if not args.url:
        if len(sys.argv) > 1 and argv is None:
            parser.error("provide a URL for command-line collection")
        launch_desktop()
        return 0
    if not args.output:
        parser.error("--output is required, for example --output results.csv")
    if args.output.suffix.lower() not in (".csv", ".json"):
        parser.error("output filename must end in .csv or .json")
    try:
        config = ScrapeConfig(url=args.url, mode=mode_choices[args.mode], max_pages=args.pages, max_records=args.limit, delay=args.delay, timeout=args.timeout, selector=args.selector, next_selector=args.next_selector, browser=args.browser, headless=not args.show_browser, auto_browser=args.auto_browser, respect_robots=args.robots == "respect", explore=args.explore, max_depth=args.depth, scroll_steps=args.scrolls, scroll_wait=args.scroll_wait)
        scraper = Scraper(config, log=lambda text: print(text, file=sys.stderr))
        import signal
        signal.signal(signal.SIGINT, lambda *_: scraper.stop.set())
        result = scraper.run()
        if result.records:
            export_records(result.records, args.output)
            print(f"Saved {len(result.records)} rows to {args.output}")
        else:
            print("No rows found. Try another mode, selector, or --browser.", file=sys.stderr)
        return 130 if result.cancelled else (1 if result.errors or not result.records else 0)
    except (ScrapeError, ValueError, OSError) as exc:
        print(f"Scripy: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
