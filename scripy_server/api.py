"""Access-controlled API and static website, with an optional managed worker."""
from collections import deque
from contextlib import asynccontextmanager
import asyncio
import csv
import hashlib
import io
import ipaddress
import json
import logging
from pathlib import Path
import threading
import time
from typing import Annotated
from urllib.parse import urlsplit
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from scripy_core import MODES, ScrapeConfig, ScrapeError
from .settings import Settings
from .store import Conflict, Store
from .audit import AuditMiddleware, AuditStore
from .admin import router as admin_router
from .accounts import Accounts


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Annotated[StrictStr, Field(min_length=1, max_length=2048)]
    mode: StrictStr = "All data"
    max_pages: Annotated[StrictInt, Field(ge=1, le=100)] = 10
    max_records: Annotated[StrictInt, Field(ge=1, le=10000)] = 1000
    delay: Annotated[float, Field(ge=0.5, le=60, allow_inf_nan=False)] = 1
    timeout: Annotated[float, Field(ge=1, le=30, allow_inf_nan=False)] = 15
    loading: StrictStr = "automatic"
    respect_robots: StrictBool = True
    explore: StrictBool = False
    max_depth: Annotated[StrictInt, Field(ge=0, le=3)] = 1
    scroll_steps: Annotated[StrictInt, Field(ge=0, le=50)] = 12
    scroll_wait: Annotated[float, Field(ge=0.2, le=5, allow_inf_nan=False)] = 1
    max_duration: Annotated[float, Field(ge=5, le=900, allow_inf_nan=False)] = 300
    selector: Annotated[StrictStr, Field(max_length=500)] = ""
    next_selector: Annotated[StrictStr, Field(max_length=500)] = ""
    json_pointer: Annotated[StrictStr, Field(max_length=500)] = ""
    fields: dict = Field(default_factory=dict)

    def collection(self, settings):
        if self.mode not in MODES or self.loading not in ("automatic", "standard", "browser"):
            raise ScrapeError("Choose a supported extraction mode and loading method.")
        if self.loading == 'browser' and not settings.browser_enabled:
            raise ScrapeError('Browser rendering is unavailable on this service. Choose Automatic or Standard loading for public pages and data feeds.')
        return ScrapeConfig(url=self.url, mode=self.mode, max_pages=self.max_pages, max_records=self.max_records,
            delay=self.delay, timeout=self.timeout, selector=self.selector, next_selector=self.next_selector,
            browser=self.loading == "browser", auto_browser=self.loading == "automatic" and settings.browser_enabled, respect_robots=self.respect_robots,
            explore=self.explore, max_depth=self.max_depth, scroll_steps=self.scroll_steps, scroll_wait=self.scroll_wait,
            max_duration=self.max_duration, json_pointer=self.json_pointer, fields=self.fields, public_only=not settings.allow_private)


class PayloadTooLarge(Exception):
    pass


class RequestLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        length = dict(scope["headers"]).get(b"content-length", b"0")
        try:
            if int(length) > 65536:
                raise PayloadTooLarge()
        except (ValueError, PayloadTooLarge):
            return await JSONResponse({"error": {"code": "body_too_large", "message": "Request body exceeds 64 KB."}}, status_code=413)(scope, receive, send)
        size, chunks = 0, []
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            size += len(message.get("body", b""))
            if size > 65536:
                return await JSONResponse({"error": {"code": "body_too_large", "message": "Request body exceeds 64 KB."}}, status_code=413)(scope, receive, send)
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
        delivered = False
        async def buffered():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()
        await self.app(scope, buffered, send)


def create_app(settings=None):
    settings = (settings or Settings.from_env()).validate()
    store = Store(settings.database_url or settings.database)
    audit = AuditStore(store)
    accounts = Accounts(settings,store)
    @asynccontextmanager
    async def lifespan(app):
        if settings.embedded_worker:
            from .worker import Worker
            worker = Worker(settings, store)
            thread = threading.Thread(target=worker.run, daemon=True, name='scripy-worker')
            app.state.worker = worker
            thread.start()
            try:
                yield
            finally:
                worker.stop()
                await asyncio.to_thread(thread.join, 30)
        else:
            yield
    app = FastAPI(title="Scripy API", version="5.0.0", lifespan=lifespan, docs_url="/api/docs" if settings.development else None, redoc_url=None, openapi_url="/api/openapi.json" if settings.development else None)
    app.state.store, app.state.settings = store, settings
    app.state.worker = None
    digests = {hashlib.sha256(key.encode()).hexdigest(): owner for key, owner in settings.api_keys.items()}
    rate_lock, reads = threading.Lock(), {}
    header_config = Path(__file__).resolve().parents[1] / "web" / "vercel.json"
    static_headers = {item["key"]: item["value"] for item in json.loads(header_config.read_text(encoding="utf-8"))["headers"][0]["headers"]} if header_config.exists() else {}

    def owner(request: Request, authorization: Annotated[str | None, Header()] = None):
        token,bearer = accounts.token(request,authorization)
        user = accounts.session(token) if token else None
        if user:
            if not bearer and request.method not in ('GET','HEAD','OPTIONS'):
                accounts.csrf(request)
            identity = 'user:'+user['id']
        elif token:
            identity = digests.get(hashlib.sha256(token.encode()).hexdigest()) if bearer else None
            if identity is None:
                raise HTTPException(401,'Your session expired. Sign in again.',headers={'WWW-Authenticate':'Bearer'})
        elif settings.development and settings.local_guest:
            client = request.client.host if request.client else ""
            try:
                local = ipaddress.ip_address(client).is_loopback
            except ValueError:
                local = client == "testclient"
            supplied_origin = request.headers.get("origin")
            if supplied_origin:
                local = local and urlsplit(supplied_origin).hostname in ("localhost", "127.0.0.1", "::1")
            if not local:
                raise HTTPException(403, "Local development access is limited to loopback clients and origins.")
            identity = "local"
        else:
            raise HTTPException(401,'Sign in to your account.',headers={'WWW-Authenticate':'Bearer'})
        request.state.audit_actor = identity if user else 'workspace:'+identity
        now = time.monotonic()
        with rate_lock:
            bucket = reads.setdefault(identity, deque())
            while bucket and bucket[0] < now-60:
                bucket.popleft()
            if len(bucket) >= 600:
                raise HTTPException(429, "Too many requests. Try again shortly.", headers={"Retry-After": "30"})
            bucket.append(now)
        return identity

    def owned(identity, identifier):
        job = store.get(identity, identifier)
        if job is None:
            raise HTTPException(404, "Collection not found.")
        return job

    @app.middleware("http")
    async def request_metadata(request, call_next):
        identifier = getattr(request.state, 'request_id', '') or uuid.uuid4().hex
        request.state.request_id = identifier
        response = await call_next(request)
        response.headers.update({"X-Request-ID": identifier, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
        if not request.url.path.startswith("/api/"):
            response.headers.update(static_headers)
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return JSONResponse({"error": {"code": f"http_{exc.status_code}", "message": str(exc.detail), "request_id": getattr(request.state, "request_id", "")}}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        issues = [".".join(str(part) for part in item["loc"]) + ": " + item["msg"] for item in exc.errors()]
        return JSONResponse({"error": {"code": "invalid_settings", "message": "; ".join(issues)[:2000]}}, status_code=422)

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse({"error": {"code": "conflict", "message": str(exc)}}, status_code=409)

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        identifier = getattr(request.state, "request_id", "")
        logging.getLogger("scripy.api").exception("request_failed id=%s", identifier)
        return JSONResponse({"error": {"code": "internal_error", "message": "The service encountered an error. Retry or contact the operator with the request ID.", "request_id": identifier}}, status_code=500)

    @app.get("/api/v1/health")
    def health():
        return {"status": "ok", "version": "5.0.0", "auth_required": not (settings.development and settings.local_guest),
            'accounts_enabled':settings.accounts_enabled,'registration_open':settings.accounts_enabled and settings.registration_open,
            'account_retention_days':settings.account_retention_days,'max_saved_jobs':settings.max_jobs,
            'browser_enabled':settings.browser_enabled,'worker_ready':store.worker_ready()}

    @app.get("/api/v1/ready")
    def ready(identity=Depends(owner)):
        available = store.worker_ready()
        return JSONResponse({"worker_ready": available, "browser_enabled": settings.browser_enabled}, status_code=200 if available else 503)

    @app.get("/api/v1/jobs")
    def jobs(identity=Depends(owner)):
        return {"jobs": store.jobs(identity)}

    @app.post("/api/v1/jobs", status_code=202)
    def create(payload: Input, request: Request, identity=Depends(owner), idempotency_key: Annotated[str | None, Header()] = None):
        if idempotency_key and (len(idempotency_key) > 100 or not all(char.isalnum() or char in "_-" for char in idempotency_key)):
            raise HTTPException(422, "Invalid submission ID.")
        try:
            config = payload.collection(settings)
        except (ScrapeError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        job = store.create(identity, config, idempotency=idempotency_key, max_active=settings.max_active, max_jobs=settings.max_jobs)
        if app.state.worker: app.state.worker.wake.set()
        request.state.audit_resource = job['id']
        request.state.audit_details = {'mode':config.mode,'max_pages':config.max_pages,'max_records':config.max_records}
        return job

    @app.get("/api/v1/jobs/{identifier}")
    def get(identifier: str, identity=Depends(owner)):
        job = owned(identity, identifier)
        job["types"] = store.counts(identifier)
        return job

    @app.post("/api/v1/jobs/{identifier}/cancel")
    def cancel(identifier: str, identity=Depends(owner)):
        owned(identity, identifier)
        return store.cancel(identity, identifier)

    @app.post("/api/v1/jobs/{identifier}/resume", status_code=202)
    def resume(identifier: str, identity=Depends(owner)):
        owned(identity, identifier)
        job = store.resume(identity, identifier, settings.max_active)
        if app.state.worker: app.state.worker.wake.set()
        return job

    @app.delete("/api/v1/jobs/{identifier}", status_code=204)
    def delete(identifier: str, identity=Depends(owner)):
        owned(identity, identifier)
        store.delete(identity, identifier)

    @app.get("/api/v1/jobs/{identifier}/records")
    def records(identifier: str, after: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=500), q: str = Query("", max_length=200), kind: str = Query("", max_length=80), identity=Depends(owner)):
        job = owned(identity, identifier)
        items = store.rows(identifier, after=after, limit=limit, query=q, kind=kind)
        return {"items": items, "next_cursor": items[-1]["cursor"] if items else after, "saved_count": job["row_count"]}

    @app.get("/api/v1/jobs/{identifier}/events")
    def events(identifier: str, after: int = Query(0, ge=0), identity=Depends(owner)):
        owned(identity, identifier)
        return {"events": store.events(identifier, after)}

    @app.get("/api/v1/jobs/{identifier}/report")
    def report(identifier: str, identity=Depends(owner)):
        job = owned(identity, identifier)
        return {**job, "types": store.counts(identifier), "scope": "Configured page, row and duration budgets; availability is not a guarantee of complete site coverage."}

    @app.get("/api/v1/jobs/{identifier}/export")
    def export(identifier: str, format: str = Query("json", pattern="^(json|csv|jsonl)$"), q: str = Query("", max_length=200), kind: str = Query("", max_length=80), identity=Depends(owner)):
        owned(identity, identifier)
        def safe(value):
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))):
                return "'" + value
            return value
        upper = store.snapshot(identifier)
        names = []
        if format == "csv":
            seen = set()
            for row in store.all_rows(identifier, q, kind, upper):
                for name in row:
                    if name not in seen:
                        seen.add(name)
                        names.append(name)
                        if len(names) > 500:
                            raise HTTPException(422, "These records exceed 500 distinct CSV columns. Filter by record type or export JSON instead.")
        def stream():
            if format in ("json", "jsonl"):
                if format == "json":
                    yield "["
                first = True
                for row in store.all_rows(identifier, q, kind, upper):
                    if format == "json" and not first:
                        yield ",\n"
                    yield json.dumps(row, ensure_ascii=False) + ("\n" if format == "jsonl" else "")
                    first = False
                if format == "json":
                    yield "]\n"
            else:
                buffer = io.StringIO(newline="")
                writer = csv.writer(buffer)
                yield "\ufeff"
                writer.writerow([safe(name) for name in names])
                yield buffer.getvalue()
                buffer.seek(0); buffer.truncate(0)
                for row in store.all_rows(identifier, q, kind, upper):
                    writer.writerow([safe(row.get(name, "")) for name in names])
                    yield buffer.getvalue()
                    buffer.seek(0); buffer.truncate(0)
        media = {"json": "application/json", "csv": "text/csv", "jsonl": "application/x-ndjson"}[format]
        return StreamingResponse(stream(), media_type=media, headers={"Content-Disposition": f'attachment; filename="scripy-{identifier}.{format}"'})

    app.include_router(admin_router(settings,store,audit,owner))
    app.include_router(accounts.router())
    app.add_middleware(RequestLimit)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(CORSMiddleware, allow_origins=settings.origins, allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type", "Idempotency-Key"], expose_headers=["X-Request-ID"], allow_credentials=True)
    app.add_middleware(AuditMiddleware,audit=audit)
    web = Path(__file__).resolve().parents[1] / "web"
    if web.exists():
        @app.get("/")
        def index():
            return FileResponse(web / "index.html")
        @app.get('/admin')
        def admin_page():
            return FileResponse(web / 'admin.html')
        @app.get('/privacy')
        def privacy_page():
            return FileResponse(web / 'privacy.html')
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    return app
