# Scripy

Collect useful data from public web pages without writing code. Scripy is a desktop app with a live preview, filtering, pagination, and CSV / JSON exports. A command-line interface uses the same engine.

## Start on Windows

Double-click **`dist/scripy-v4.2.exe`**, or **`start_scripy.bat`**. The packaged app includes its Python dependencies, artwork and fonts. JavaScript rendering additionally needs an installed Chrome or Edge browser. Previous executables are kept separately.

The neon start screen opens first. Choose **Start scraping** (or press Enter) to enter the workspace, or **Try a demo** to prefill a practice website. The original Scripy wording is paired with pixel menu lettering and a striped, beveled pink Scripy heading based on the supplied typography reference. Bundled Press Start 2P and Audiowide faces are loaded privately on Windows; no font installation is needed. See `assets/typography.md` for the wordmark, prompt and font credits. The main workspace uses the supplied spider artwork behind matching pink and black panels. **Start screen** returns to the menu without clearing your settings or results. **Ctrl+L** focuses the URL, and **Alt+Home** returns to the start screen. Settings scroll on shorter windows; Advanced options opens in a separate window. **Your exports** opens the last export folder after a successful save.

1. Paste a page URL, or click **Try a demo** to use a public practice bookshop.
2. Click **Maximum data** for broad collection, or choose a specific extraction mode. The preset collects all data types, explores linked content to depth 2, tries browser rendering automatically, and sets limits of 25 pages / 25,000 rows / 30 scroll steps. Increase the limits if needed.
3. Click **Collect data**. Results appear while pages and browser scroll snapshots are collected.
4. Filter the results if needed; double-click a row to see its full contents.
5. Choose **CSV ↓** or **JSON ↓**. Exports include every matching row, even when the preview's 500-row limit is reached. Clear the filter to export everything.

**Stop** cancels waits and keeps completed pages. An in-flight request or browser startup may need time to finish. Closing the app during a run waits for cleanup.

## Extraction options

| Mode | Useful for |
| --- | --- |
| All data | Combines products, tables, links, images, readable text, page metadata, JSON-LD and media URLs |
| Automatic | Tries recognizable products, then HTML tables, then links |
| Products | Product cards, recognizable product detail links, Schema.org Product JSON-LD, and product-shaped public JSON app data; title, price, currency, URLs, and available SKU / brand / description fields |
| Links | Unique HTTP/HTTPS links with text and image URLs |
| Tables | HTML table rows; preserves columns and expands common rowspan/colspan cells |
| Text | Headings, paragraphs, list items, and quotes in the main content |
| Images | Unique ordinary and lazy-loaded image URLs with alt text and declared dimensions |
| Custom | One text/link/image record per matching CSS element |

Every record includes the source page and a UTC collection timestamp. Exact duplicate records are removed across pages. Relative links and images resolve against the actual page URL, including HTML `<base>` tags.

Under **Advanced options**, set a **Content CSS selector** to restrict extraction, such as `.product_pod`. **Custom** mode requires one. A **Next-page CSS selector**, such as `li.next a`, overrides automatic Next-link detection. Select the link or its container. Use JSON when exporting mixed types; CSV contains the union of columns, with blank cells where a field does not apply.

**Page type: Automatic** starts with a standard download and switches to the browser for JavaScript shells, empty product results on scripted pages, or supported download failures. **JavaScript (browser)** renders directly. The browser uses a separate temporary profile, captures content before and after each incremental scroll, and tries visible Load more / Show more / View more buttons up to five times. Items already captured remain available when a virtualized list removes them from the DOM. It stops after three unchanged checks or the configured scroll / row limit. Advanced options control the scroll budget and wait time; slow sites may need a longer wait. Standard mode does not need a browser.

**Explore linked pages** follows content links on the same origin as well as Next links. Next links get priority, and common account, cart, logout, action and download links are excluded from exploration. Max pages bounds page attempts, including failures; it is not a count of all network requests made by a browser. Depth limits exploration; Next links stay at the same depth. A failed discovered page does not discard successful pages or stop other queued links.

**Stop on robots rules** controls Scripy's own collection policy. It is unchecked by default in the desktop app: robots.txt restrictions or unavailable rules are logged as advice while public-page collection continues. Check it to enforce the rules. This preference does not bypass server HTTP errors, authentication or access checks. The command line defaults to strict rules; use `--robots advisory` explicitly to match the desktop default.

## Setup from source

Use Python 3.10+ with Tk support (included with the standard Windows Python installer):

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripy.py
```

Optional JavaScript support:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-browser.txt
```

On Linux, install your distribution's `python3-tk` package for the desktop interface. The command-line interface does not import Tk.

## Command line

```powershell
python scripy.py https://books.toscrape.com/ --mode products --pages 2 --output books.csv
python scripy.py https://example.com/ --mode links --output links.json
python scripy.py https://example.com/catalog/ --mode custom --selector ".item" --browser --output items.csv
python scripy.py https://books.toscrape.com/ --mode all-data --pages 25 --limit 25000 --explore --auto-browser --scrolls 30 --robots advisory --output everything.json
python scripy.py --help
```

Options include `--pages` (up to 1,000), `--limit` (up to 100,000), `--delay`, `--timeout`, `--selector`, `--next-selector`, `--browser`, `--auto-browser`, `--show-browser`, `--robots`, `--explore`, `--depth`, `--scrolls`, and `--scroll-wait`. Ctrl+C requests cancellation and saves completed records. Exit status: `0` success, `1` no data / failure / partial result, `2` command usage error, `130` cancellation. Existing output files are replaced on successful export. Empty results do not overwrite files.

## Reliability and limits

- Requests have timeouts, a 10 MB response limit, gzip / deflate decoding, and up to two retries for temporary network failures, HTTP 429, and selected server errors. Retry-After delays up to 60 seconds are honored; longer delays stop the run.
- `robots.txt` rules, Crawl-delay, and Request-rate are checked using the `Scripy` user agent. Enforcement is optional as described above. Missing robots.txt (404) permits collection. The configurable page delay defaults to one second.
- Pagination and exploration stay on the same origin after the initial URL resolves, avoid visited pages, and obey the configured limits. Links in exported data may point elsewhere. Browser subresources are handled by the browser and are not individually checked against robots.txt.
- A failure on a later page preserves the completed records and shows a warning. CSV uses UTF-8 with a BOM for Excel. Potential spreadsheet formulas are prefixed with an apostrophe in CSV, including column headings; JSON preserves original values. Exports use a temporary file and atomic replacement.
- Automatic extraction is a starting point. Website layouts vary; use a specific mode and CSS selector when needed. Table extraction targets ordinary HTML tables, not canvas grids or every complex multi-level header layout.
- Login walls, CAPTCHAs, and access-denied pages are reported as errors. There is no universal protection bypass. Use a website's supported API when public collection is unavailable. If browser rendering fails after a static page was read, the available static records are kept and the result is marked incomplete. Page metadata alone is not a successful product extraction; review the logged result-type counts and warnings.

## Tests and Windows build

```powershell
python -m unittest discover -s tests -v
python -m pip install -r requirements-dev.txt
python -m PyInstaller --noconfirm --clean --workpath build/v4 scripy.spec
```

The build creates `dist/scripy-v4.2.exe` without replacing previous executables. `assets/` contains the supplied background, custom wordmark, native app icon and font files with their licenses; these are bundled into the executable. The landing screen's wireframe landscape is drawn directly by the interface. Core tests use a local HTTP server; they cover extraction, URL resolution, exploration, pagination, robots preferences, retries, cancellation, partial failures, and export handling. Optional integration checks are documented in `tests/README.md`.

Built with [Beautiful Soup](https://www.crummy.com/software/BeautifulSoup/bs4/doc/) and optional [DrissionPage](https://www.drissionpage.cn/dp40docs/ChromiumPage/create_page_obj/).
