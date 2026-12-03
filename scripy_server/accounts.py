"""Private user workspaces, memory-hard password hashes and revocable sessions."""
import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
from typing import Annotated, Literal
import uuid

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

COOKIE = 'scripy_session'
PASSWORD_SLOTS = threading.BoundedSemaphore(1)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt=None):
    if not PASSWORD_SLOTS.acquire(timeout=.1):
        raise HTTPException(429,'Sign-in is busy. Try again shortly.',headers={'Retry-After':'5'})
    try:
        salt = salt or secrets.token_bytes(16)
        value = hashlib.scrypt(password.encode('utf-8'),salt=salt,n=131072,r=8,p=1,maxmem=256*1024*1024,dklen=32)
        return 'scrypt$131072$8$1$'+base64.b64encode(salt).decode()+'$'+base64.b64encode(value).decode()
    finally:
        PASSWORD_SLOTS.release()


DUMMY = password_hash('dummy-account-check-unique-passphrase',b'scripy-dummy-salt')


def check_password(password, stored):
    try:
        algorithm,n,r,p,salt,_ = stored.split('$')
        if (algorithm,n,r,p)!=('scrypt','131072','8','1'):
            return False
        return hmac.compare_digest(password_hash(password,base64.b64decode(salt,validate=True)),stored)
    except (ValueError,TypeError):
        return False


def username(value):
    value = value.strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{2,31}',value):
        raise HTTPException(422,'Use 3–32 letters, numbers, underscores or hyphens for your username.')
    return value


class Credentials(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: Annotated[StrictStr,Field(min_length=1,max_length=64)]
    password: Annotated[StrictStr,Field(min_length=1,max_length=128)]
    remember: StrictBool = False
    session_mode: Literal['browser','token'] = 'browser'


class Recover(Credentials):
    recovery_code: Annotated[StrictStr,Field(min_length=1,max_length=128)]


class Change(BaseModel):
    model_config = ConfigDict(extra='forbid')
    current_password: Annotated[StrictStr,Field(min_length=1,max_length=128)]
    new_password: Annotated[StrictStr,Field(min_length=15,max_length=128)]
    session_mode: Literal['browser','token'] = 'browser'


class ImportLocal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    owner_key: Annotated[StrictStr,Field(max_length=256)]


class RecoveryKey(BaseModel):
    model_config = ConfigDict(extra='forbid')
    current_password: Annotated[StrictStr,Field(min_length=1,max_length=128)]


class Accounts:
    def __init__(self,settings,store):
        self.settings,self.store = settings,store

    @staticmethod
    def public(user):
        return {'id':user['id'],'username':user['username'],'created':user['created']}

    def session(self,token):
        if not self.settings.accounts_enabled or not token or len(token)>256:
            return None
        with self.store.connection() as db:
            row=db.execute('SELECT users.*,user_sessions.expires AS session_expires FROM users JOIN user_sessions ON user_sessions.user_id=users.id WHERE user_sessions.digest=? AND user_sessions.expires>?',(digest(token),time.time())).fetchone()
            return dict(row) if row else None

    def throttle(self,kind,peer,subject):
        now=time.time();window=3600 if kind=='register' else 60
        with self.store.connection(write=True) as db:
            db.execute('DELETE FROM user_auth_attempts WHERE at<?',(now-86400,))
            total=db.execute('SELECT count(*) FROM user_auth_attempts WHERE kind=? AND at>?',(kind,now-window)).fetchone()[0]
            local=db.execute('SELECT count(*) FROM user_auth_attempts WHERE kind=? AND peer=? AND at>?',(kind,peer,now-window)).fetchone()[0]
            account=db.execute('SELECT count(*) FROM user_auth_attempts WHERE kind=? AND subject=? AND at>?',(kind,subject,now-window)).fetchone()[0]
            if total>=(100 if kind=='register' else 60) or local>=(10 if kind=='register' else 15) or account>=5:
                raise HTTPException(429,'Too many account attempts. Try again later.',headers={'Retry-After':str(window)})
            db.execute('INSERT INTO user_auth_attempts VALUES (?,?,?,?)',(kind,peer,subject,now))

    def issue(self,db,user_id,remember=False):
        token=secrets.token_urlsafe(32);now=time.time();expires=now+(604800 if remember else 86400)
        db.execute('DELETE FROM user_sessions WHERE expires<?',(now,))
        db.execute('INSERT INTO user_sessions VALUES (?,?,?,?)',(digest(token),user_id,expires,now))
        db.execute('DELETE FROM user_sessions WHERE user_id=? AND digest NOT IN (SELECT digest FROM user_sessions WHERE user_id=? ORDER BY created DESC LIMIT 10)',(user_id,user_id))
        return token,expires

    @staticmethod
    def token(request,authorization=None):
        authorization=authorization if authorization is not None else request.headers.get('authorization')
        if authorization is not None:
            if not authorization.startswith('Bearer ') or len(authorization)>512:
                raise HTTPException(401,'Sign in to your account.')
            return authorization[7:],True
        return request.cookies.get(COOKIE,''),False

    def origin(self,request):
        scheme=request.url.scheme if self.settings.development else 'https'
        return scheme+'://'+request.headers.get('host','')

    def csrf(self,request):
        origin=request.headers.get('origin')
        if origin is not None and origin not in {self.origin(request),*self.settings.origins}:
            raise HTTPException(403,'This origin is not allowed to change your account or collections.')
        if not origin and request.headers.get('sec-fetch-site')=='cross-site':
            raise HTTPException(403,'Cross-site account requests are not allowed.')

    def require(self,request):
        token,bearer=self.token(request)
        user=self.session(token)
        if user is None:
            raise HTTPException(401,'Sign in to your account.')
        if not bearer and request.method not in ('GET','HEAD','OPTIONS'):
            self.csrf(request)
        request.state.audit_actor='user:'+user['id']
        return user,token

    def response(self,response,user,token,expires,mode,remember=False,**extra):
        data={'user':self.public(user),'expires':expires,**extra}
        if mode=='token':
            data['token']=token
        else:
            response.set_cookie(COOKIE,token,httponly=True,secure=not self.settings.development,samesite='lax',path='/api/v1',max_age=604800 if remember else None)
        return data

    def router(self):
        router=APIRouter(prefix='/api/v1/auth')
        def enabled():
            if not self.settings.accounts_enabled:
                raise HTTPException(404,'User accounts are not enabled.')

        @router.post('/register',status_code=201)
        def register(payload:Credentials,request:Request,response:Response):
            enabled();self.csrf(request)
            if not self.settings.registration_open:
                raise HTTPException(403,'New registrations are currently closed.')
            name=username(payload.username)
            self.throttle('register',request.client.host if request.client else '',name)
            if name in {'admin','administrator','owner','root','system','support'}:
                raise HTTPException(409,'This username is unavailable.')
            if len(payload.password)<15:
                raise HTTPException(422,'Choose a unique passphrase with at least 15 characters.')
            stored=password_hash(payload.password);recovery=secrets.token_urlsafe(32);identifier=uuid.uuid4().hex
            try:
                with self.store.connection(write=True) as db:
                    if db.execute('SELECT count(*) FROM users').fetchone()[0]>=self.settings.max_users:
                        raise HTTPException(409,'Account registration is full. Contact the site owner.')
                    db.execute('INSERT INTO users VALUES (?,?,?,?,?)',(identifier,name,stored,digest(recovery),time.time()))
                    user=dict(db.execute('SELECT * FROM users WHERE id=?',(identifier,)).fetchone())
                    token,expires=self.issue(db,identifier,payload.remember)
            except sqlite3.IntegrityError:
                raise HTTPException(409,'This username is unavailable.') from None
            request.state.audit_actor='user:'+identifier
            return self.response(response,user,token,expires,payload.session_mode,payload.remember,recovery_code=recovery)

        @router.post('/login')
        def login(payload:Credentials,request:Request,response:Response):
            enabled();self.csrf(request)
            name=username(payload.username)
            self.throttle('login',request.client.host if request.client else '',name)
            with self.store.connection() as db:
                row=db.execute('SELECT * FROM users WHERE username=?',(name,)).fetchone()
                user=dict(row) if row else None
            matches=check_password(payload.password,user['password_hash'] if user else DUMMY)
            if not user or not matches:
                raise HTTPException(401,'Username or password is incorrect.')
            with self.store.connection(write=True) as db:
                # Password changes cannot race verification to create an old-password session.
                current=db.execute('SELECT password_hash FROM users WHERE id=?',(user['id'],)).fetchone()
                if not current or current[0]!=user['password_hash']:
                    raise HTTPException(401,'Username or password is incorrect.')
                token,expires=self.issue(db,user['id'],payload.remember)
            request.state.audit_actor='user:'+user['id']
            return self.response(response,user,token,expires,payload.session_mode,payload.remember)

        @router.get('/session')
        def session(request:Request):
            enabled();token,_=self.token(request);user=self.session(token)
            if user:
                request.state.audit_actor='user:'+user['id']
            return {'authenticated':bool(user),'user':self.public(user) if user else None,'expires':user['session_expires'] if user else 0}

        @router.post('/logout',status_code=204)
        def logout(request:Request,response:Response):
            enabled();token,bearer=self.token(request)
            if not bearer:self.csrf(request)
            user=self.session(token)
            if user:request.state.audit_actor='user:'+user['id']
            with self.store.connection(write=True) as db:db.execute('DELETE FROM user_sessions WHERE digest=?',(digest(token),))
            response.delete_cookie(COOKIE,path='/api/v1',secure=not self.settings.development,httponly=True,samesite='lax')

        @router.post('/password')
        def change(payload:Change,request:Request,response:Response):
            enabled();user,_=self.require(request)
            self.throttle('password',request.client.host if request.client else '',user['id'])
            if not check_password(payload.current_password,user['password_hash']):
                raise HTTPException(401,'Current password is incorrect.')
            stored=password_hash(payload.new_password)
            with self.store.connection(write=True) as db:
                if not db.execute('UPDATE users SET password_hash=? WHERE id=? AND password_hash=?',(stored,user['id'],user['password_hash'])).rowcount:
                    raise HTTPException(409,'The account changed. Sign in again.')
                db.execute('DELETE FROM user_sessions WHERE user_id=?',(user['id'],))
                token,expires=self.issue(db,user['id'])
            return self.response(response,user,token,expires,payload.session_mode)

        @router.post('/recover')
        def recover(payload:Recover,request:Request,response:Response):
            enabled();self.csrf(request);name=username(payload.username)
            self.throttle('recover',request.client.host if request.client else '',name)
            if len(payload.password)<15:
                raise HTTPException(422,'Choose a unique passphrase with at least 15 characters.')
            with self.store.connection() as db:
                row=db.execute('SELECT * FROM users WHERE username=?',(name,)).fetchone()
                user=dict(row) if row else None
            if not hmac.compare_digest(digest(payload.recovery_code.strip()),user['recovery_digest'] if user else digest('missing')) or user is None:
                raise HTTPException(401,'Username or recovery code is incorrect.')
            stored=password_hash(payload.password);recovery=secrets.token_urlsafe(32)
            with self.store.connection(write=True) as db:
                if not db.execute('UPDATE users SET password_hash=?,recovery_digest=? WHERE id=? AND recovery_digest=?',(stored,digest(recovery),user['id'],user['recovery_digest'])).rowcount:
                    raise HTTPException(401,'Username or recovery code is incorrect.')
                db.execute('DELETE FROM user_sessions WHERE user_id=?',(user['id'],))
                token,expires=self.issue(db,user['id'],payload.remember)
            request.state.audit_actor='user:'+user['id']
            return self.response(response,user,token,expires,payload.session_mode,payload.remember,recovery_code=recovery)

        @router.post('/recovery-code')
        def replace_recovery(payload:RecoveryKey,request:Request):
            enabled();user,_=self.require(request)
            self.throttle('recovery-code',request.client.host if request.client else '',user['id'])
            if not check_password(payload.current_password,user['password_hash']):
                raise HTTPException(401,'Current password is incorrect.')
            code=secrets.token_urlsafe(32)
            with self.store.connection(write=True) as db:
                if not db.execute('UPDATE users SET recovery_digest=? WHERE id=? AND password_hash=? AND recovery_digest=?',(digest(code),user['id'],user['password_hash'],user['recovery_digest'])).rowcount:
                    raise HTTPException(409,'The account changed. Sign in again.')
            return {'recovery_code':code}

        @router.post('/import-local')
        def import_local(payload:ImportLocal,request:Request):
            enabled();user,_=self.require(request)
            self.throttle('import',request.client.host if request.client else '',user['id'])
            if not self.settings.admin_key or not hmac.compare_digest(digest(payload.owner_key),digest(self.settings.admin_key)):
                raise HTTPException(403,'The separate owner key is required to import earlier local collections.')
            identity='user:'+user['id']
            with self.store.connection(write=True) as db:
                count=db.execute("SELECT count(*) FROM jobs WHERE owner='local'").fetchone()[0]
                current=db.execute('SELECT count(*) FROM jobs WHERE owner=?',(identity,)).fetchone()[0]
                if count+current>self.settings.max_jobs:
                    raise HTTPException(409,'The imported collections would exceed your saved-job quota.')
                active=db.execute("SELECT count(*) FROM jobs WHERE owner IN ('local',?) AND status IN ('queued','running','cancelling')",(identity,)).fetchone()[0]
                if active>self.settings.max_active:
                    raise HTTPException(409,'Stop earlier active collections before importing them into this account.')
                # Old submission keys are cleared so unrelated submissions never collide.
                db.execute("UPDATE jobs SET owner=?,idem=NULL WHERE owner='local'",(identity,))
            request.state.audit_details={'imported_jobs':count}
            return {'imported_jobs':count}

        return router
