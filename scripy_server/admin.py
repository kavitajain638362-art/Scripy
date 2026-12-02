"""Admin routes require an expiring owner session, including in development."""
import hmac
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictStr

from .audit import digest

ACTIVITIES = Literal['workspace.opened','home.opened','demo.selected','preset.maximum_selected','help.opened',
    'collection.opened','record.opened','collection.filter_changed','collection.settings_reused',
    'workspace.connected','workspace.disconnected','workspace.connection_opened']


class Login(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: Annotated[StrictStr,Field(max_length=256)]


class Activity(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: ACTIVITIES
    resource: Annotated[StrictStr,Field(pattern=r'^([a-f0-9]{32})?$')] = ''


class Visit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    page: Literal['landing','workspace']


def router(settings, store, audit, workspace_owner):
    routes = APIRouter(prefix='/api/v1')

    @routes.post('/visit',status_code=204)
    def visit(payload: Visit,request: Request):
        # This also covers a static frontend hosted separately from the API.
        request.state.audit_details = {'page':payload.page,'browser_reported':True}

    def require_admin(request: Request, authorization: Annotated[str | None,Header()] = None):
        if not settings.admin_key:
            raise HTTPException(404,'Admin access is not configured.')
        token = authorization[7:] if authorization and authorization.startswith('Bearer ') else ''
        if not audit.valid_session(token,settings.admin_key):
            raise HTTPException(401,'Sign in with your owner key.',headers={'WWW-Authenticate':'Bearer'})
        request.state.audit_actor = 'owner'
        return token

    @routes.post('/admin/session')
    def login(payload: Login, request: Request):
        if not settings.admin_key:
            raise HTTPException(404,'Admin access is not configured.')
        peer = request.client.host if request.client else 'unknown'
        if not audit.login_allowed(peer):
            raise HTTPException(429,'Too many sign-in attempts. Wait one minute and try again.',headers={'Retry-After':'60'})
        if not hmac.compare_digest(digest(payload.key),digest(settings.admin_key)):
            raise HTTPException(401,'Invalid owner key.')
        token,expires = audit.create_session(settings.admin_key)
        request.state.audit_actor = 'owner'
        return {'token':token,'expires':expires}

    @routes.post('/admin/logout',status_code=204)
    def logout(token=Depends(require_admin)):
        audit.logout(token)

    @routes.get('/admin/summary')
    def summary(token=Depends(require_admin)):
        return {**audit.summary(),'worker_ready':store.worker_ready(),'audit_retention_days':settings.audit_days,'audit_event_cap':100000}

    @routes.get('/admin/events')
    def events(before: int=Query(0,ge=0), since: float=Query(0,ge=0), action: str=Query('',max_length=80),
        actor: str=Query('',max_length=100),failures: bool=False,limit: int=Query(100,ge=1,le=200),token=Depends(require_admin)):
        rows = audit.events(before=before,since=since,action=action,actor=actor,failures=failures,limit=limit)
        return {'events':rows,'next_before':rows[-1]['id'] if len(rows)==limit else None}

    @routes.get('/admin/export')
    def export(since: float=Query(0,ge=0),action: str=Query('',max_length=80),actor: str=Query('',max_length=100),
        failures: bool=False,token=Depends(require_admin)):
        # Freeze the high-water mark so new traffic cannot prolong an export.
        head = audit.events(limit=1)
        upper = head[0]['id']+1 if head else 1
        def stream():
            before=upper
            while batch := audit.events(before=before,since=since,action=action,actor=actor,failures=failures,limit=200):
                for row in batch:
                    yield json.dumps(row,ensure_ascii=False)+'\n'
                before=batch[-1]['id']
        return StreamingResponse(stream(),media_type='application/x-ndjson',headers={'Content-Disposition':'attachment; filename="scripy-security-audit.jsonl"'})

    @routes.post('/activity',status_code=204)
    def activity(payload: Activity, request: Request, identity=Depends(workspace_owner)):
        if payload.resource and store.get(identity,payload.resource) is None:
            raise HTTPException(404,'Collection not found.')
        request.state.audit_resource = payload.resource
        request.state.audit_details = {'activity':payload.action}

    return routes
