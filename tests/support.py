"""A deterministic local website for end-to-end checks."""

from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading


PRODUCT_A = '<article class="product_pod"><h3><a href="items/a.html" title="A full book title">A full...</a></h3><p class="price_color">£1,234.50</p><img src="../images/a.jpg"><p class="availability">In stock</p></article>'
PRODUCT_B = '<article class="product_pod"><h3><a href="items/b.html">Book B</a></h3><p class="price_color">₹299.00</p></article>'


@contextmanager
def website():
    calls = Counter()
    routes = {
        "/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /private\n"),
        "/catalog/": (200, "text/html", PRODUCT_A + '<li class="next"><a href="page2.html">Next</a></li>'),
        "/catalog/page2.html": (200, "text/html", PRODUCT_A + PRODUCT_B + '<a rel="next" href="/catalog/">Next</a>'),
        "/private": (200, "text/html", PRODUCT_A),
        "/empty": (200, "text/html", "<html><body></body></html>"),
        "/partial": (200, "text/html", PRODUCT_A + '<a rel="next" href="/missing">Next</a>'),
        "/challenge": (200, "text/html", '<title>Just a moment...</title><a href="/junk">Continue</a>'),
        "/binary": (200, "image/png", b"binary"),
        "/json": (200, "application/json", '{"a": 1}'),
        "/redirect": (302, "text/html", "", {"Location": "/catalog/"}),
        "/blocked-redirect": (302, "text/html", "", {"Location": "/private"}),
        "/external": (200, "text/html", PRODUCT_A + '<a rel="next" href="http://example.invalid/">Next</a>'),
        "/redirect-next": (200, "text/html", PRODUCT_A + '<a rel="next" href="/redirect-out">Next</a>'),
        "/redirect-out": (302, "text/html", "", {"Location": "http://example.invalid/"}),
        "/dynamic": (200, "text/html", '<html><head><title>Dynamic test</title></head><body><main id="items">Loading products, please wait...</main><script>setTimeout(() => { document.getElementById("items").innerHTML = ' + repr(PRODUCT_B) + '; }, 400);</script></body></html>'),
        "/virtualized": (200, "text/html", '''<html><head><title>Virtualized products</title></head><body style="min-height:8000px"><main id="items"></main><script>
            let index = 0;
            const show = () => { document.getElementById('items').innerHTML = `<article class="product_pod"><h3><a href="/products/${index}">Virtual ${index}</a></h3><p class="price">£${index + 10}</p></article>`; };
            show(); window.addEventListener('scroll', () => { if(index < 2) { index++; show(); } });
        </script></body></html>'''),
        "/load-more": (200, "text/html", '''<html><head><title>Load more products</title></head><body><main id="items"></main><button id="more" type="button">Load more</button><script>
            let count = 0;
            const add = () => { document.getElementById('items').insertAdjacentHTML('beforeend', `<article class="product_pod"><h3><a href="/products/${count}">Loaded ${count}</a></h3><p class="price">£${count + 10}</p></article>`); count++; if(count >= 3) document.getElementById('more').disabled = true; };
            add(); document.getElementById('more').addEventListener('click', add);
        </script></body></html>'''),
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls[self.path] += 1
            route = routes.get(self.path, (404, "text/plain", "Not found"))
            if callable(route):
                route = route(calls[self.path])
            status, kind, body, *extra = route
            raw = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            for key, value in (extra[0] if extra else {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", routes, calls
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
