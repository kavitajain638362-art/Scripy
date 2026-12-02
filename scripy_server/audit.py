"""Owner sessions and bounded security audit records. Never accepts request bodies."""
import asyncio
import hashlib
import ipaddress
import json
import logging
import re
import secrets
import time
import uuid

from starlette.responses import JSONResponse


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def clean(value, limit=200):
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(value))[:limit]


class AuditStore:
    def __init__(self, store):
        self.store = store

    def emit(self, action, *, actor="anonymous", method="", path="", status=0, resource="", peer="", user_agent="", request_id="", duration_ms=0, details=None, db=None):
        values = (time.time(), clean(action,80), clean(actor,100), clean(method,10), clean(path,160), status,
            clean(resource,64), clean(peer,64), clean(user_agent), clean(request_id,40), duration_ms, json.dumps(details or {}))
        def insert(connection):
            cursor = connection.execute("INSERT INTO audit(at,action,actor,method,path,status,resource,peer,user_agent,request_id,duration_ms,details) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", values)
            connection.execute("DELETE FROM audit WHERE id<=?", (cursor.lastrowid-100000,))
            return cursor.lastrowid
        if db is not None:
            return insert(db)
        with self.store.connection(write=True) as connection:
            return insert(connection)

    def finish(self, identifier, *, actor, status, resource, duration_ms, details):
        # Details are supplied by application handlers, never copied from a request.
        with self.store.connection(write=True) as db:
            db.execute("UPDATE audit SET actor=?,status=?,resource=?,duration_ms=?,details=? WHERE id=?",
                (clean(actor,100),status,clean(resource,64),duration_ms,json.dumps(details or {}),identifier))

    def login_allowed(self, peer):
        now = time.time()
        with self.store.connection(write=True) as db:
            db.execute("DELETE FROM admin_attempts WHERE at<?", (now-60,))
            if db.execute("SELECT count(*) FROM admin_attempts WHERE peer=?", (peer,)).fetchone()[0] >= 5 or db.execute("SELECT count(*) FROM admin_attempts").fetchone()[0] >= 30:
                return False
            db.execute("INSERT INTO admin_attempts VALUES (?,?)", (peer,now))
            return True

    def create_session(self, key):
        token, expires = secrets.token_urlsafe(32), time.time()+3600
        with self.store.connection(write=True) as db:
            db.execute("DELETE FROM admin_sessions WHERE expires<?", (time.time(),))
            db.execute("INSERT INTO admin_sessions VALUES (?,?,?)", (digest(token),digest(key),expires))
        return token, expires

    def valid_session(self, token, key):
        if not key or not token or len(token)>256:
            return False
        with self.store.connection() as db:
            return db.execute("SELECT 1 FROM admin_sessions WHERE digest=? AND key_version=? AND expires>?", (digest(token),digest(key),time.time())).fetchone() is not None

    def logout(self, token):
        with self.store.connection(write=True) as db:
            db.execute("DELETE FROM admin_sessions WHERE digest=?", (digest(token),))

    @staticmethod
    def filters(before=0, since=0, action="", actor="", failures=False):
        clauses, args = ["at>=?"], [since]
        if before:
            clauses.append("id<?");args.append(before)
        if action:
            clauses.append("action=?");args.append(action)
        if actor:
            clauses.append("actor=?");args.append(actor)
        if failures:
            clauses.append("status>=400")
        return " AND ".join(clauses),args

    def events(self, *, limit=100, **filters):
        where,args = self.filters(**filters)
        with self.store.connection() as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM audit WHERE "+where+" ORDER BY id DESC LIMIT ?", [*args,limit])]
        for row in rows:
            row["details"] = json.loads(row["details"])
        return rows

    def summary(self):
        with self.store.connection() as db:
            return {
                "jobs": {row[0]:row[1] for row in db.execute("SELECT status,count(*) FROM jobs GROUP BY status")},
                "workspaces": db.execute("SELECT count(DISTINCT owner) FROM jobs").fetchone()[0],
                "records": db.execute("SELECT count(*) FROM records").fetchone()[0],
                "users": db.execute('SELECT count(*) FROM users').fetchone()[0],
                "user_labels": {'user:'+row[0]:row[1] for row in db.execute('SELECT id,username FROM users ORDER BY created DESC LIMIT 1000')},
                "events_24h": db.execute("SELECT count(*) FROM audit WHERE at>?", (time.time()-86400,)).fetchone()[0],
                "failures_24h": db.execute("SELECT count(*) FROM audit WHERE at>? AND status>=400", (time.time()-86400,)).fetchone()[0],
                "actions": [row[0] for row in db.execute("SELECT DISTINCT action FROM audit ORDER BY action")],
                "actors": [row[0] for row in db.execute("SELECT DISTINCT actor FROM audit ORDER BY actor LIMIT 200")],
                "oldest_event": db.execute("SELECT min(at) FROM audit").fetchone()[0],
            }


def classify(method, path):
    if path in ("/api/v1/health", "/api/v1/ready") or method == "OPTIONS":
        return None
    pages = {"/":"site.viewed", "/admin":"admin.page_viewed", "/admin.html":"admin.page_viewed", "/privacy":"privacy.viewed", "/privacy.html":"privacy.viewed"}
    if path in pages:
        return pages[path],path,""
    if path == "/api/v1/admin/session":
        return "admin.login",path,""
    if path.startswith('/api/v1/auth/'):
        name=path.rsplit('/',1)[-1]
        if name in ('register','login','logout','session','password','recover','recovery-code','import-local'):
            return {'register':'user.registered','login':'user.login','logout':'user.logout','session':'user.session_checked',
                'password':'user.password_changed','recover':'user.recovered','recovery-code':'user.recovery_code_rotated','import-local':'user.local_collections_imported'}[name],path,''
        return 'route.unmatched','[unmatched]',''
    if path.startswith("/api/v1/admin/"):
        suffix = path.rsplit("/",1)[-1]
        return {"logout":"admin.logout", "export":"admin.audit_export_started"}.get(suffix,"admin.read"),"/api/v1/admin/"+suffix if suffix in ("logout","export","events","summary") else "[unmatched]",""
    if path == "/api/v1/activity":
        return "site.activity",path,""
    if path == "/api/v1/visit":
        return "site.visit_reported",path,""
    if path == "/api/v1/jobs":
        return "collection.created" if method=="POST" else "collections.read",path,""
    match = re.fullmatch(r"/api/v1/jobs/([a-f0-9]{32})(?:/(cancel|resume|records|events|report|export))?",path)
    if match:
        suffix = match[2] or ""
        action = "collection.deleted" if method=="DELETE" else {"cancel":"collection.stop_requested","resume":"collection.resumed","export":"collection.export_started","report":"collection.report_viewed","records":"collection.records_read","events":"collection.events_read"}.get(suffix,"collection.read")
        return action,"/api/v1/jobs/{id}"+("/"+suffix if suffix else ""),match[1]
    if path.startswith("/api/"):
        return "route.unmatched","[unmatched]",""
    return None


class AuditMiddleware:
    def __init__(self, app, audit):
        self.app, self.audit = app,audit

    async def __call__(self, scope, receive, send):
        item = classify(scope.get("method",""),scope.get("path","")) if scope["type"]=="http" else None
        if not item:
            return await self.app(scope,receive,send)
        action,path,resource = item
        state = scope.setdefault("state",{})
        state["request_id"] = uuid.uuid4().hex
        headers = dict(scope.get("headers",[]))
        peer = (scope.get("client") or ("unknown",))[0]
        try: peer = str(ipaddress.ip_address(peer))
        except ValueError: peer = "local-test" if peer=="testclient" else "unknown"
        context = dict(method=scope["method"],path=path,resource=resource,peer=peer,
            user_agent=headers.get(b"user-agent",b"").decode("latin-1"),request_id=state["request_id"])
        started = time.monotonic()
        identifier = None
        if action != "admin.read":
            try:
                identifier = await asyncio.to_thread(self.audit.emit,action,**context)
            except Exception:
                logging.getLogger("scripy.audit").exception("audit_write_failed")
                return await JSONResponse({"error":{"message":"Security activity storage is unavailable. Try again shortly."}},status_code=503)(scope,receive,send)

        async def finish(status):
            actor = state.get("audit_actor","anonymous")
            details = state.get("audit_details",{})
            current_resource = state.get("audit_resource",resource)
            elapsed = int((time.monotonic()-started)*1000)
            if identifier:
                await asyncio.to_thread(self.audit.finish,identifier,actor=actor,status=status,resource=current_resource,duration_ms=elapsed,details=details)
            elif status>=400:
                await asyncio.to_thread(self.audit.emit,"admin.access_denied",actor=actor,status=status,duration_ms=elapsed,**context)

        sent = False
        async def audited_send(message):
            nonlocal sent
            if message["type"]=="http.response.start":
                await finish(message["status"])
                sent = True
            await send(message)
        try:
            await self.app(scope,receive,audited_send)
        except Exception:
            if not sent:
                try: await finish(500)
                except Exception: logging.getLogger("scripy.audit").exception("audit_finalize_failed")
            raise
