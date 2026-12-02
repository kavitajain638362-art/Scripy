# Web release checks

Install `requirements.lock`, then run `python tools/check.py --browser`. Node.js is required for the JavaScript syntax check. The standard suite uses local fixtures, temporary databases and in-process API clients; it does not scrape third-party sites. Browser checks use an installed Chrome/Edge on Windows or `python -m playwright install --with-deps chromium` on Linux.

For development tooling install `requirements-dev.txt`. Run `pip-audit -r requirements.lock` for dependency advisories. Docker staging checks are documented in `deploy/README.md`. The desktop/packaged checks below apply to the legacy desktop build and need the full checkout or appropriate binary.

# Verification

From the repository root:

```powershell
python -m unittest discover -s tests -v
python tests/check_desktop.py
python tests/check_browser.py
python tests/check_packaged.py
```

The unit / HTTP suite runs offline against a temporary local website. The desktop integration check requires Tk and an active desktop. The browser integration check requires optional browser dependencies and installed Chrome or Edge; it checks automatic fallback, delayed JavaScript products, virtualized lists and Load more buttons. The packaged check requires a completed Windows build and tests both engines through the executable itself. Test pages are served on loopback only.

For a live public-site check:

```powershell
python scripy.py https://books.toscrape.com/ --mode products --pages 2 --output books.csv
```

Expected: 40 products, with full titles, GBP price strings, source URLs, and image URLs. Live checks need network access and may be affected by changes to the website.

For broader live verification and real CSV / JSON exports:

```powershell
python tests/check_live.py --site all
```

This reads ten bookshop listing pages, three quote pages, and the reported Urbanic URL. Timestamped exports and `report.json` are saved under `scraped_data_v3/`. The report distinguishes actual product counts from other records and lists incomplete or blocked pages. Urbanic may return a browser access check even when its initial public HTML can be read; metadata-only results are not counted as scraped products.
