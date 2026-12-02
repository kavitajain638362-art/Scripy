import json
from pathlib import Path
import tempfile
import time
import unittest

from fastapi.testclient import TestClient
from scripy_server.api import create_app
from scripy_server.audit import AuditStore
from scripy_server.settings import Settings
from tools.admin_key import ensure_key
from unittest.mock import patch

OWNER='owner_test_'+'x'*48
WORKSPACE='workspace_test_'+'y'*40


class Admin(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.settings=Settings(database=Path(self.temp.name)/'jobs.db',admin_key=OWNER,api_keys={WORKSPACE:'reader'},allowed_hosts=['testserver'])
        self.app=create_app(self.settings);self.client=TestClient(self.app)
        self.audit=AuditStore(self.app.state.store)
    def tearDown(self):self.client.close();self.temp.cleanup()
    def login(self):
        response=self.client.post('/api/v1/admin/session',json={'key':OWNER})
        self.assertEqual(response.status_code,200,response.text)
        return {'Authorization':'Bearer '+response.json()['token']}

    def test_owner_login_and_private_summary(self):
        for credential in ['',WORKSPACE,OWNER]:
            self.assertEqual(self.client.get('/api/v1/admin/summary',headers={'Authorization':'Bearer '+credential}).status_code,401)
        auth=self.login()
        self.assertEqual(self.client.get('/api/v1/admin/summary',headers=auth).status_code,200)
        events=self.client.get('/api/v1/admin/events',headers=auth).json()['events']
        self.assertTrue(any(row['action']=='admin.login' and row['actor']=='owner' for row in events))

    def test_workspace_key_cannot_sign_in_or_read_audit(self):
        self.assertEqual(self.client.post('/api/v1/admin/session',json={'key':WORKSPACE}).status_code,401)
        for path in ['summary','events','export']:
            self.assertEqual(self.client.get('/api/v1/admin/'+path,headers={'Authorization':'Bearer '+WORKSPACE}).status_code,401)

    def test_expiry_logout_and_key_rotation(self):
        auth=self.login()
        self.assertEqual(self.client.post('/api/v1/admin/logout',headers=auth).status_code,204)
        self.assertEqual(self.client.get('/api/v1/admin/events',headers=auth).status_code,401)
        auth=self.login()
        with self.app.state.store.connection(write=True) as db:db.execute('UPDATE admin_sessions SET expires=0')
        self.assertEqual(self.client.get('/api/v1/admin/events',headers=auth).status_code,401)
        auth=self.login()
        self.settings.admin_key='rotated_'+'z'*48
        self.assertEqual(self.client.get('/api/v1/admin/events',headers=auth).status_code,401)

    def test_no_development_auth_bypass(self):
        app=create_app(Settings(database=Path(self.temp.name)/'dev.db',development=True,local_guest=True,admin_key=OWNER,allowed_hosts=['testserver']))
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/v1/admin/events').status_code,401)
            self.assertEqual(client.get('/api/v1/jobs').status_code,200)

    def test_disabled_admin_fails_closed(self):
        app=create_app(Settings(database=Path(self.temp.name)/'off.db',development=True,allowed_hosts=['testserver']))
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/v1/admin/events').status_code,404)
            self.assertEqual(client.post('/api/v1/admin/session',json={'key':OWNER}).status_code,404)

    def test_login_throttle_persists_across_app_restart(self):
        for _ in range(5):
            self.assertEqual(self.client.post('/api/v1/admin/session',json={'key':'wrong'}).status_code,401)
        with TestClient(create_app(self.settings)) as client:
            response=client.post('/api/v1/admin/session',json={'key':OWNER})
            self.assertEqual(response.status_code,429)
            self.assertEqual(response.headers['retry-after'],'60')

    def test_requests_and_deletions_leave_secret_free_records(self):
        auth=self.login()
        workspace={'Authorization':'Bearer '+WORKSPACE}
        job=self.client.post('/api/v1/jobs',headers=workspace,json={'url':'https://example.com/?api_key=hidden_source_secret','loading':'standard'}).json()
        identifier=job['id']
        self.client.get(f'/api/v1/jobs/{identifier}/records?q=hidden_filter_secret',headers=workspace)
        self.client.post(f'/api/v1/jobs/{identifier}/cancel',headers=workspace)
        self.client.delete(f'/api/v1/jobs/{identifier}',headers=workspace)
        exported=self.client.get('/api/v1/admin/export',headers=auth)
        self.assertEqual(exported.status_code,200)
        for secret in [OWNER,WORKSPACE,auth['Authorization'][7:],'hidden_source_secret','hidden_filter_secret']:
            self.assertNotIn(secret,exported.text)
        rows=[json.loads(line) for line in exported.text.splitlines()]
        deleted=next(row for row in rows if row['action']=='collection.deleted')
        self.assertEqual(deleted['resource'],identifier);self.assertEqual(deleted['actor'],'workspace:reader')
        self.assertEqual(deleted['status'],204)
        self.assertTrue(any(row['action']=='collection.created' and row['resource']==identifier for row in rows))

    def test_client_activity_is_whitelisted_and_owner_scoped(self):
        auth={'Authorization':'Bearer '+WORKSPACE}
        self.assertEqual(self.client.post('/api/v1/activity',headers=auth,json={'action':'admin.login'}).status_code,422)
        self.assertEqual(self.client.post('/api/v1/activity',headers=auth,json={'action':'demo.selected','key':'secret'}).status_code,422)
        self.assertEqual(self.client.post('/api/v1/activity',headers=auth,json={'action':'record.opened','resource':'a'*32}).status_code,404)
        self.assertEqual(self.client.post('/api/v1/activity',headers=auth,json={'action':'demo.selected'}).status_code,204)
        self.assertEqual(self.audit.events(limit=1)[0]['details'],{'activity':'demo.selected'})

    def test_failure_filter_and_pagination(self):
        auth=self.login()
        self.client.get('/api/v1/jobs')
        first=self.client.get('/api/v1/admin/events?limit=1&failures=true',headers=auth).json()
        self.assertEqual(first['events'][0]['status'],401)
        more=self.client.get(f"/api/v1/admin/events?before={first['next_before']}&limit=1",headers=auth).json()
        self.assertTrue(all(row['id']<first['events'][0]['id'] for row in more['events']))

    def test_admin_dashboard_reads_do_not_log_themselves(self):
        auth=self.login();before=self.audit.summary()['events_24h']
        for _ in range(3):self.client.get('/api/v1/admin/summary',headers=auth);self.client.get('/api/v1/admin/events',headers=auth)
        self.assertEqual(self.audit.summary()['events_24h'],before)

    def test_key_cannot_be_passed_in_url(self):
        self.assertEqual(self.client.get('/api/v1/admin/events?token='+OWNER).status_code,401)
        self.assertNotIn(OWNER,json.dumps(self.audit.events()))

    def test_local_key_setup_does_not_rotate_existing_key(self):
        path=ensure_key(Path(self.temp.name)/'setup'/'database.db')
        first=path.read_bytes();self.assertGreaterEqual(len(first.strip()),32)
        self.assertEqual(ensure_key(path.parent/'database.db').read_bytes(),first)
        with self.assertRaises(ValueError):Settings(development=True,admin_key=WORKSPACE,api_keys={WORKSPACE:'reader'}).validate()

    def test_retention_and_audit_survive_job_deletion(self):
        self.audit.emit('old')
        with self.app.state.store.connection(write=True) as db:db.execute('UPDATE audit SET at=?',(time.time()-172800,))
        self.audit.emit('new')
        self.app.state.store.cleanup(30,audit_days=1)
        self.assertEqual([row['action'] for row in self.audit.events()],['new'])

    def test_static_admin_and_privacy_have_no_embedded_key(self):
        for path in ['/admin','/admin.js','/privacy']:
            response=self.client.get(path)
            self.assertEqual(response.status_code,200,path)
            self.assertNotIn(OWNER,response.text)
            self.assertEqual(response.headers['cache-control'],'no-store')

    def test_public_visit_report_is_labelled_and_bounded(self):
        response=self.client.post('/api/v1/visit',json={'page':'landing'})
        self.assertEqual(response.status_code,204)
        row=self.audit.events(limit=1)[0]
        self.assertEqual(row['actor'],'anonymous')
        self.assertEqual(row['details'],{'page':'landing','browser_reported':True})
        self.assertEqual(self.client.post('/api/v1/visit',json={'page':'landing','password':'secret'}).status_code,422)

    def test_browser_child_environment_excludes_service_and_cloud_keys(self):
        from scripy_core import browser_environment
        with patch.dict('os.environ',{'SCRIPY_ADMIN_KEY':OWNER,'SCRIPY_API_KEYS':'private','AWS_SECRET_ACCESS_KEY':'cloud_secret','PATH':'browser_path'},clear=True):
            self.assertEqual(browser_environment(),{'PATH':'browser_path'})


if __name__=='__main__':unittest.main()
