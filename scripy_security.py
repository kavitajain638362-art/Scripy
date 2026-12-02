"""Public-network egress controls shared by HTTP fetching and browser workers."""
from __future__ import annotations

from http.client import HTTPConnection, HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import select
import socket
import threading
import time
from urllib.parse import urlsplit
from urllib.request import HTTPHandler, HTTPSHandler, ProxyHandler


class NetworkDenied(ValueError):
    pass


class NetworkPolicy:
    def __init__(self, public_only=False, *, max_bytes=100 * 1024 * 1024, max_requests=2000, deadline=None):
        self.public_only = public_only
        self.max_bytes, self.max_requests, self.deadline = max_bytes, max_requests, deadline
        self.bytes = self.requests = 0
        self.lock = threading.Lock()

    def consume(self, size=0, request=False):
        with self.lock:
            if self.deadline and time.monotonic() >= self.deadline:
                raise NetworkDenied("The collection time limit was reached. Completed records are preserved.")
            self.bytes += size
            self.requests += int(request)
            if self.bytes > self.max_bytes or self.requests > self.max_requests:
                raise NetworkDenied("The collection network budget was reached. Reduce pages or collect a smaller scope.")

    def resolve(self, host, port):
        self.consume(request=True)
        if self.public_only and port not in (80, 443):
            raise NetworkDenied("Hosted collection only supports public HTTP and HTTPS ports.")
        if not host or host.endswith(".") and not host.rstrip("."):
            raise NetworkDenied("Invalid destination host.")
        hostname = host.rstrip(".").casefold()
        if self.public_only and (hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal", ".onion"))):
            raise NetworkDenied("Private and local network destinations are not available to hosted collection.")
        try:
            addresses = list(dict.fromkeys(item[4][0] for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
        except OSError as exc:
            raise NetworkDenied("The destination hostname could not be resolved.") from exc
        if not addresses:
            raise NetworkDenied("The destination has no usable network address.")
        if self.public_only:
            for address in addresses:
                parsed = ipaddress.ip_address(address.split("%", 1)[0])
                mapped = getattr(parsed, "ipv4_mapped", None)
                if not parsed.is_global or mapped is not None and not mapped.is_global:
                    raise NetworkDenied("Private, loopback, link-local and reserved network addresses are blocked.")
        return addresses

    def connect(self, host, port, timeout=20, source_address=None):
        # Resolve once, validate every returned address, then connect to that literal IP.
        # Never perform a second hostname lookup between validation and TCP connect.
        last = None
        for address in self.resolve(host, port):
            try:
                return socket.create_connection((address, port), timeout, source_address)
            except OSError as exc:
                last = exc
        raise last or NetworkDenied("Could not connect to the public destination.")

    def handlers(self):
        policy = self

        class PinnedHTTP(HTTPConnection):
            def connect(self):
                self.sock = policy.connect(self.host, self.port, self.timeout, self.source_address)

        class PinnedHTTPS(HTTPSConnection):
            def connect(self):
                # HTTPSConnection wraps with the original host as SNI and validates its
                # certificate; only its TCP address is pinned.
                self._create_connection = lambda address, timeout, source_address=None: policy.connect(self.host, self.port, timeout, source_address)
                super().connect()

        class GuardedHTTP(HTTPHandler):
            def http_open(self, req):
                return self.do_open(PinnedHTTP, req)

        class GuardedHTTPS(HTTPSHandler):
            def https_open(self, req):
                return self.do_open(PinnedHTTPS, req, context=self._context)

        return [ProxyHandler({}), GuardedHTTP(), GuardedHTTPS()]


class BrowserProxy:
    """Per-job forward proxy that pins browser TCP destinations after validation.

    TLS stays end to end: CONNECT tunnels bytes without inspecting/decrypting them.
    The browser does not resolve or connect to website hosts outside this proxy.
    """
    def __init__(self, policy, stop):
        self.policy, self.stop = policy, stop
        self.sockets = set()
        self.lock = threading.Lock()
        owner = self

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            request_queue_size = 32
            slots = threading.BoundedSemaphore(32)

            def process_request(self, request, address):
                if not self.slots.acquire(timeout=1):
                    request.close()
                    return
                super().process_request(request, address)

            def process_request_thread(self, request, address):
                try:
                    super().process_request_thread(request, address)
                finally:
                    self.slots.release()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self):
                super().setup()
                self.connection.settimeout(20)

            def log_message(self, *_):
                pass

            def do_CONNECT(self):
                try:
                    target = urlsplit("//" + self.path)
                    if target.username or target.password or target.path or target.query:
                        raise NetworkDenied("Invalid CONNECT target.")
                    remote = owner.policy.connect(target.hostname, target.port or 443)
                    self.send_response(200, "Connection established")
                    self.end_headers()
                    owner.relay(self.connection, remote)
                except (OSError, ValueError):
                    self.close_connection = True
                    try:
                        self.send_error(403, "Destination unavailable")
                    except OSError:
                        pass

            def do_GET(self):
                self.forward()

            def do_HEAD(self):
                self.forward()

            def do_POST(self):
                self.forward()

            def forward(self):
                try:
                    target = urlsplit(self.path)
                    if target.scheme != "http" or target.username or target.password or not target.hostname:
                        raise NetworkDenied("Unsupported proxy target.")
                    # The browser may POST its site's public API; payloads are streamed
                    # through the same byte/time budget, never retained in job logs.
                    remote = owner.policy.connect(target.hostname, target.port or 80)
                    path = target.path or "/"
                    if target.query:
                        path += "?" + target.query
                    headers = [(key, value) for key, value in self.headers.items() if key.lower() not in ("proxy-authorization", "proxy-connection", "connection", "host")]
                    headers += [("Host", target.netloc), ("Connection", "close")]
                    raw = f"{self.command} {path} HTTP/1.1\r\n" + "".join(f"{key}: {value}\r\n" for key, value in headers) + "\r\n"
                    remote.sendall(raw.encode("latin-1"))
                    length = int(self.headers.get("Content-Length", 0))
                    if length < 0 or length > 2 * 1024 * 1024 or self.headers.get("Transfer-Encoding"):
                        remote.close()
                        raise NetworkDenied("Unsupported request body.")
                    while length:
                        body = self.rfile.read(min(length, 65536))
                        if not body:
                            break
                        owner.policy.consume(len(body))
                        remote.sendall(body)
                        length -= len(body)
                    owner.relay(self.connection, remote, bidirectional=False)
                except (OSError, ValueError):
                    self.close_connection = True
                    try:
                        self.send_error(403, "Destination unavailable")
                    except OSError:
                        pass
                finally:
                    self.close_connection = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_port}"

    def relay(self, client, remote, bidirectional=True):
        with self.lock:
            self.sockets.update((client, remote))
        deadline = time.monotonic() + 120
        try:
            readers = [client, remote] if bidirectional else [remote]
            while not self.stop.is_set() and time.monotonic() < deadline:
                self.policy.consume()
                ready, _, _ = select.select(readers, [], [], .25)
                for stream in ready:
                    data = stream.recv(65536)
                    if not data:
                        return
                    self.policy.consume(len(data))
                    (remote if stream is client else client).sendall(data)
        except (OSError, ValueError):
            pass
        finally:
            remote.close()
            with self.lock:
                self.sockets.difference_update((client, remote))

    def close(self):
        with self.lock:
            for stream in self.sockets.copy():
                try:
                    stream.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                stream.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
