import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from scripy_server.api import create_app, Input
from scripy_server.postgres import translate
from scripy_server.settings import Settings
from scripy_server.store import Store
from scripy_core import ScrapeError
from support import website


class RenderHosting(unittest.TestCase):
    def test_render_generated_base64_owner_key_is_supported(self):
        Settings(admin_key='B0jrphAPOY7pg92AN0c9MN4yecczLMdwnx4OkA1KFUk=').validate()

    def test_render_refuses_ephemeral_account_storage(self):
        with patch.dict(os.environ, {'RENDER':'true'}, clear=True):
            with self.assertRaisesRegex(ValueError,'DATABASE_URL'): Settings.from_env()

    def test_external_database_requires_tls_without_echoing_credentials(self):
        secret_url='postgresql://testuser:private-test-value@db.example.com/scripy'
        with self.assertRaises(ValueError) as error: Settings(database_url=secret_url).validate()
        self.assertNotIn('private-test-value',str(error.exception))
        self.assertNotIn('private-test-value',repr(Settings(database_url=secret_url)))
        Settings(database_url=secret_url+'?sslmode=require').validate()

    def test_render_sets_exact_origin_and_host(self):
        with patch.dict(os.environ, {'RENDER':'true','DATABASE_URL':'postgresql://user:testing@db.example.com/scripy?sslmode=require',
                'RENDER_EXTERNAL_URL':'https://scripy-example.onrender.com','SCRIPY_EMBEDDED_WORKER':'1'},clear=True):
            settings=Settings.from_env()
        self.assertIn('scripy-example.onrender.com',settings.allowed_hosts)
        self.assertIn('https://scripy-example.onrender.com',settings.origins)
        self.assertTrue(settings.embedded_worker)
        self.assertFalse(settings.development)

    def test_disabled_browser_keeps_automatic_http_useful(self):
        settings=Settings(browser_enabled=False)
        config=Input(url='https://example.com').collection(settings)
        self.assertFalse(config.browser or config.auto_browser)
        with self.assertRaisesRegex(ScrapeError,'unavailable'):
            Input(url='https://example.com',loading='browser').collection(settings)

    def test_parameter_translation_never_interpolates_values(self):
        self.assertEqual(translate("SELECT '?' WHERE owner LIKE 'user:%' AND id=?",True),
            "SELECT '?' WHERE owner LIKE 'user:%%' AND id=%s")

    def test_embedded_worker_collects_and_stops_with_service(self):
        with tempfile.TemporaryDirectory() as directory, website() as (root, _, __):
            settings=Settings(database=Path(directory)/'jobs.db',development=True,local_guest=True,
                allow_private=True,allowed_hosts=['testserver'],embedded_worker=True,browser_enabled=False)
            app=create_app(settings)
            with TestClient(app) as client:
                response=client.post('/api/v1/jobs',json={'url':root+'/catalog/','mode':'Products','max_pages':1,'max_records':2})
                self.assertEqual(response.status_code,202,response.text)
                identifier=response.json()['id'];deadline=time.monotonic()+15
                while time.monotonic()<deadline:
                    job=client.get('/api/v1/jobs/'+identifier).json()
                    if job['status'] in ('succeeded','failed','partial'):break
                    time.sleep(.05)
                self.assertEqual(job['status'],'succeeded',job)
                self.assertGreater(job['row_count'],0)
                self.assertFalse(client.get('/api/v1/health').json()['browser_enabled'])
            self.assertTrue(app.state.worker.shutdown.is_set())
            self.assertEqual(Store(settings.database).get('local',identifier)['row_count'],job['row_count'])
