import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from scripy_core import ScrapeConfig
from scripy_server.api import create_app
from scripy_server.settings import Settings
from scripy_server.worker import Worker
from support import website

PASSWORD='A unique test passphrase for Scripy 4829!'
NEXT='A different private passphrase for Scripy 9167!'
OWNER='owner_for_account_tests_'+'a'*40


class Accounts(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.settings=Settings(database=Path(self.temp.name)/'users.db',development=True,admin_key=OWNER,allowed_hosts=['testserver'])
        self.app=create_app(self.settings);self.client=TestClient(self.app)
    def tearDown(self):self.client.close();self.temp.cleanup()
    def register(self,name='alice',**extra):
        response=self.client.post('/api/v1/auth/register',json={'username':name,'password':PASSWORD,'session_mode':'token',**extra})
        self.assertEqual(response.status_code,201,response.text)
        return response.json()
    @staticmethod
    def headers(account):return {'Authorization':'Bearer '+account['token']}
    def login(self,name,password=PASSWORD,**extra):
        return self.client.post('/api/v1/auth/login',json={'username':name,'password':password,'session_mode':'token',**extra})

    def test_registration_hashes_credentials_and_normalizes_username(self):
        account=self.register(' Alice ')
        self.assertEqual(account['user']['username'],'alice')
        with self.app.state.store.connection() as db:user=dict(db.execute('SELECT * FROM users').fetchone())
        self.assertTrue(user['password_hash'].startswith('scrypt$131072$8$1$'))
        self.assertNotIn(PASSWORD,user['password_hash']);self.assertEqual(user['recovery_digest'],hashlib.sha256(account['recovery_code'].encode()).hexdigest())
        self.assertEqual(self.login('ALICE').status_code,200)
        self.assertEqual(self.client.post('/api/v1/auth/register',json={'username':'ALICE','password':PASSWORD}).status_code,409)

    def test_private_collections_and_exports_survive_restart(self):
        alice=self.register();bob=self.register('bob');a=self.headers(alice);b=self.headers(bob)
        job=self.client.post('/api/v1/jobs',headers=a,json={'url':'https://example.com','loading':'standard'}).json();identifier=job['id']
        store=self.app.state.store;store.claim('test');store.add_records(identifier,'test',[{'Type':'Product','Title':'Private item'}]);store.finish(identifier,'test','succeeded',pages=1)
        self.assertEqual(self.client.get('/api/v1/jobs',headers=b).json()['jobs'],[])
        for suffix in ['', '/records','/events','/report','/export']:
            self.assertEqual(self.client.get('/api/v1/jobs/'+identifier+suffix,headers=b).status_code,404)
        for action in ['cancel','resume']:
            self.assertEqual(self.client.post(f'/api/v1/jobs/{identifier}/{action}',headers=b).status_code,404)
        self.assertEqual(self.client.delete('/api/v1/jobs/'+identifier,headers=b).status_code,404)
        with TestClient(create_app(self.settings)) as restarted:
            self.assertEqual(restarted.get(f'/api/v1/jobs/{identifier}/export',headers=a).json()[0]['Title'],'Private item')
            self.assertEqual(restarted.get('/api/v1/jobs',headers=a).json()['jobs'][0]['id'],identifier)

    def test_cookie_login_restores_and_requires_csrf_origin(self):
        response=self.client.post('/api/v1/auth/register',json={'username':'cookieuser','password':PASSWORD})
        self.assertEqual(response.status_code,201)
        self.assertNotIn('token',response.json())
        cookie=response.headers['set-cookie'];self.assertIn('HttpOnly',cookie);self.assertIn('SameSite=lax',cookie);self.assertNotIn('Max-Age',cookie)
        self.assertTrue(self.client.get('/api/v1/auth/session').json()['authenticated'])
        denied=self.client.post('/api/v1/jobs',json={'url':'https://example.com'},headers={'Origin':'https://evil.example'})
        self.assertEqual(denied.status_code,403)
        allowed=self.client.post('/api/v1/jobs',json={'url':'https://example.com'},headers={'Origin':'http://testserver'})
        self.assertEqual(allowed.status_code,202)
        self.assertEqual(self.client.post('/api/v1/auth/logout',headers={'Origin':'https://evil.example'}).status_code,403)
        self.assertEqual(self.client.post('/api/v1/auth/logout').status_code,204)
        self.assertFalse(self.client.get('/api/v1/auth/session').json()['authenticated'])

    def test_production_cookie_is_secure_and_remember_is_explicit(self):
        settings=Settings(database=Path(self.temp.name)/'prod.db',allowed_hosts=['testserver'])
        with TestClient(create_app(settings),base_url='https://testserver') as client:
            response=client.post('/api/v1/auth/register',json={'username':'produser','password':PASSWORD,'remember':True})
            self.assertEqual(response.status_code,201,response.text)
            cookie=response.headers['set-cookie'];self.assertIn('Secure',cookie);self.assertIn('HttpOnly',cookie);self.assertIn('Max-Age=604800',cookie)
            self.assertTrue(client.get('/api/v1/auth/session').json()['authenticated'])

    def test_logout_and_expiry_revoke_api_access(self):
        account=self.register();auth=self.headers(account)
        self.assertEqual(self.client.post('/api/v1/auth/logout',headers=auth).status_code,204)
        self.assertEqual(self.client.get('/api/v1/jobs',headers=auth).status_code,401)
        account=self.login('alice').json()
        with self.app.state.store.connection(write=True) as db:db.execute('UPDATE user_sessions SET expires=0')
        self.assertEqual(self.client.get('/api/v1/jobs',headers=self.headers(account)).status_code,401)

    def test_password_change_revokes_other_sessions(self):
        first=self.register();second=self.login('alice').json()
        bad=self.client.post('/api/v1/auth/password',headers=self.headers(first),json={'current_password':'wrong','new_password':NEXT,'session_mode':'token'})
        self.assertEqual(bad.status_code,401)
        result=self.client.post('/api/v1/auth/password',headers=self.headers(first),json={'current_password':PASSWORD,'new_password':NEXT,'session_mode':'token'})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.client.get('/api/v1/jobs',headers=self.headers(second)).status_code,401)
        self.assertEqual(self.login('alice').status_code,401)
        self.assertEqual(self.login('alice',NEXT).status_code,200)

    def test_one_time_recovery_rotates_code_and_sessions(self):
        account=self.register()
        response=self.client.post('/api/v1/auth/recover',json={'username':'alice','password':NEXT,'recovery_code':account['recovery_code'],'session_mode':'token'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertNotEqual(response.json()['recovery_code'],account['recovery_code'])
        self.assertEqual(self.client.get('/api/v1/jobs',headers=self.headers(account)).status_code,401)
        again=self.client.post('/api/v1/auth/recover',json={'username':'alice','password':PASSWORD,'recovery_code':account['recovery_code']})
        self.assertEqual(again.status_code,401)
        self.assertEqual(self.login('alice',NEXT).status_code,200)

    def test_signin_throttle_survives_restart_and_errors_are_generic(self):
        # Keep the rate-limit window deterministic even if the host sleeps or pauses.
        with patch('scripy_server.accounts.time.time',return_value=1800000000):
            self.register()
            a=self.login('alice','wrong');b=self.login('unknown','wrong')
            self.assertEqual(a.status_code,401);self.assertEqual(a.json()['error']['message'],b.json()['error']['message'])
            for _ in range(4):self.login('alice','wrong')
            with TestClient(create_app(self.settings)) as client:
                result=client.post('/api/v1/auth/login',json={'username':'alice','password':PASSWORD})
                self.assertEqual(result.status_code,429)

    def test_registration_validation_and_closed_signups(self):
        for payload in [{'username':'a','password':PASSWORD},{'username':'validuser','password':'short'},{'username':'admin','password':PASSWORD},{'username':'validuser','password':PASSWORD,'role':'admin'}]:
            self.assertIn(self.client.post('/api/v1/auth/register',json=payload).status_code,(409,422))
        self.settings.registration_open=False
        self.assertEqual(self.client.post('/api/v1/auth/register',json={'username':'validuser','password':PASSWORD}).status_code,403)

    def test_owner_key_is_required_to_import_earlier_local_jobs(self):
        local=self.app.state.store.create('local',ScrapeConfig('https://example.com'))
        account=self.register();auth=self.headers(account)
        self.assertEqual(self.client.get('/api/v1/jobs',headers=auth).json()['jobs'],[])
        self.assertEqual(self.client.post('/api/v1/auth/import-local',headers=auth,json={'owner_key':'wrong'}).status_code,403)
        imported=self.client.post('/api/v1/auth/import-local',headers=auth,json={'owner_key':OWNER})
        self.assertEqual(imported.json()['imported_jobs'],1)
        self.assertEqual(self.client.get('/api/v1/jobs',headers=auth).json()['jobs'][0]['id'],local['id'])

    def test_user_sessions_cannot_access_admin_or_other_roles(self):
        account=self.register()
        for path in ['summary','events','export']:
            self.assertEqual(self.client.get('/api/v1/admin/'+path,headers=self.headers(account)).status_code,401)
        self.assertEqual(self.client.post('/api/v1/admin/session',json={'key':account['token']}).status_code,401)
        self.assertEqual(self.login('owner',OWNER).status_code,401)

    def test_password_recovery_tokens_and_session_secrets_stay_out_of_audit(self):
        account=self.register()
        owner=self.client.post('/api/v1/admin/session',json={'key':OWNER}).json()['token']
        exported=self.client.get('/api/v1/admin/export',headers={'Authorization':'Bearer '+owner}).text
        for secret in [PASSWORD,account['token'],account['recovery_code'],OWNER,owner]:self.assertNotIn(secret,exported)

    def test_account_collections_are_not_silently_expired(self):
        account=self.register();identity='user:'+account['user']['id']
        job=self.app.state.store.create(identity,ScrapeConfig('https://example.com'))
        self.app.state.store.cancel(identity,job['id'])
        with self.app.state.store.connection(write=True) as db:db.execute('UPDATE jobs SET updated=?',(time.time()-100*86400,))
        self.app.state.store.cleanup(30)
        self.assertIsNotNone(self.app.state.store.get(identity,job['id']))
        self.app.state.store.cleanup(30,account_days=60)
        self.assertIsNone(self.app.state.store.get(identity,job['id']))

    def test_no_automatic_local_guest_access(self):
        self.assertEqual(self.client.get('/api/v1/jobs').status_code,401)
        self.assertTrue(self.client.get('/api/v1/health').json()['auth_required'])

    def test_logged_in_user_can_replace_lost_recovery_code(self):
        account=self.register();auth=self.headers(account)
        self.assertEqual(self.client.post('/api/v1/auth/recovery-code',headers=auth,json={'current_password':'wrong'}).status_code,401)
        response=self.client.post('/api/v1/auth/recovery-code',headers=auth,json={'current_password':PASSWORD})
        self.assertEqual(response.status_code,200)
        self.assertNotEqual(response.json()['recovery_code'],account['recovery_code'])
        self.assertEqual(self.client.post('/api/v1/auth/recover',json={'username':'alice','password':NEXT,'recovery_code':account['recovery_code']}).status_code,401)
        self.assertEqual(self.client.post('/api/v1/auth/recover',json={'username':'alice','password':NEXT,'recovery_code':response.json()['recovery_code']}).status_code,200)

    def test_actual_worker_collection_belongs_to_logged_in_account(self):
        self.settings.allow_private=True
        account=self.register();auth=self.headers(account)
        with website() as (base,_,__):
            job=self.client.post('/api/v1/jobs',headers=auth,json={'url':base+'/catalog/','mode':'Products','loading':'standard','max_pages':2,'delay':.5}).json()
            Worker(self.settings).run_once()
        result=self.client.get('/api/v1/jobs/'+job['id'],headers=auth).json()
        self.assertEqual(result['status'],'succeeded');self.assertEqual(result['row_count'],2)
        self.assertEqual(len(self.client.get(f"/api/v1/jobs/{job['id']}/export",headers=auth).json()),2)


if __name__=='__main__':unittest.main()
