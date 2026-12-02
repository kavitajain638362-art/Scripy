import json
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from scripy_core import ScrapeConfig, Scraper
from scripy_documents import structured, next_link
from scripy_security import NetworkPolicy, NetworkDenied, BrowserProxy
from scripy_server.api import create_app
from scripy_server.settings import Settings
from scripy_server.store import Store, Conflict, LostLease
from scripy_server.worker import Worker
from support import website

KEY_A, KEY_B = 'a' * 40, 'b' * 40


class Documents(unittest.TestCase):
    def test_json_pointer_reserved_columns_and_next(self):
        rows, link = structured('{"data":{"items":[{"Type":"user","nested":{"x":1}}]},"links":{"next":"/page2"}}', 'https://example.com/', 'application/json', json_pointer='/data/items')
        self.assertEqual(rows[0]['Data.Type'], 'user')
        self.assertEqual(rows[0]['nested.x'], 1)
        self.assertEqual(link, 'https://example.com/page2')

    def test_csv_duplicate_headers_and_zero(self):
        rows, _ = structured('name,name,Type\na,0,user\n', 'https://example.com', 'text/csv')
        self.assertEqual(len(rows[0]), 4)
        self.assertIn('0', rows[0].values())

    def test_feed(self):
        rows, _ = structured('<rss><channel><item><title>Hello</title><link>https://example.com/post</link></item></channel></rss>', 'https://example.com', 'application/rss+xml')
        self.assertEqual(rows[0]['title'], 'Hello')

    def test_entity_expansion_rejected(self):
        with self.assertRaises(ValueError):
            structured('<!DOCTYPE x [<!ENTITY e "expand">]><x>&e;</x>', 'https://example.com', 'text/xml')

    def test_link_header_and_non_object_links(self):
        self.assertEqual(next_link({'link': '</next>; rel="next"'}, base='https://example.com'), 'https://example.com/next')
        self.assertEqual(next_link({}, {'next_url':'/next', 'links': []}, 'https://example.com'), 'https://example.com/next')

    def test_named_custom_fields(self):
        from scripy_core import extract
        rows, _ = extract('<article><a href="/p">A</a><b>0</b></article>', 'https://example.com', 'Custom', selector='article', fields={'Name':{'selector':'a'}, 'URL':{'selector':'a','attribute':'href'}, 'Cost':{'selector':'b','required':True}})
        self.assertEqual(rows[0]['URL'], 'https://example.com/p')
        self.assertEqual(rows[0]['Cost'], '0')


class Network(unittest.TestCase):
    def test_private_and_mixed_dns(self):
        for addresses in [('127.0.0.1',), ('169.254.169.254',), ('::1',), ('::ffff:127.0.0.1',), ('93.184.216.34', '10.0.0.1')]:
            with self.subTest(addresses=addresses), patch('socket.getaddrinfo', return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip, 443)) for ip in addresses]), self.assertRaises(NetworkDenied):
                NetworkPolicy(True).resolve('example.com', 443)

    def test_connect_pins_literal_ip(self):
        with patch('socket.getaddrinfo', return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34',443))]) as dns, patch('socket.create_connection') as connect:
            NetworkPolicy(True).connect('example.com',443)
            self.assertEqual(dns.call_count, 1)
            self.assertEqual(connect.call_args.args[0], ('93.184.216.34',443))

    def test_budget_and_deadline(self):
        with self.assertRaises(NetworkDenied): NetworkPolicy(max_bytes=1).consume(2)
        with self.assertRaises(NetworkDenied): NetworkPolicy(deadline=time.monotonic()-1).consume()
        with self.assertRaises(NetworkDenied): NetworkPolicy(True).resolve('example.com',8000)

    def test_proxy_denies_private_connect(self):
        proxy = BrowserProxy(NetworkPolicy(True), threading.Event())
        address = proxy.start()
        try:
            from urllib.parse import urlsplit
            parsed = urlsplit(address)
            with socket.create_connection((parsed.hostname, parsed.port),2) as stream:
                stream.sendall(b'CONNECT 127.0.0.1:443 HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n')
                self.assertIn(b'403',stream.recv(1024))
        finally: proxy.close()


class Database(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/'jobs.db')
        self.config=ScrapeConfig('https://example.com', max_pages=2)
    def tearDown(self): self.temp.cleanup()
    def create(self, owner='a', **options): return self.store.create(owner,self.config,**options)['id']

    def test_idempotency_and_isolation(self):
        first=self.create(idempotency='one')
        self.assertEqual(first,self.create(idempotency='one'))
        self.assertIsNone(self.store.get('b',first))
        with self.assertRaises(Conflict): self.store.create('a',ScrapeConfig('https://different.example'),idempotency='one')

    def test_fencing_recovery_and_deduplication(self):
        identifier=self.create();self.store.claim('old')
        self.store.add_records(identifier,'old',[{'Type':'JSON','value':1}]*2)
        self.assertEqual(self.store.get('a',identifier)['row_count'],1)
        with self.store.connection(write=True) as db: db.execute('UPDATE jobs SET lease_until=0')
        self.assertEqual(self.store.claim('new')['id'],identifier)
        with self.assertRaises(LostLease): self.store.add_records(identifier,'old',[{'value':2}])
        self.store.finish(identifier,'new','succeeded',pages=1)
        self.assertEqual(Store(self.store.path).get('a',identifier)['row_count'],1)

    def test_expired_cancelling_job_reaches_terminal(self):
        identifier=self.create();self.store.claim('old');self.store.cancel('a',identifier)
        with self.store.connection(write=True) as db: db.execute('UPDATE jobs SET lease_until=0')
        self.assertIsNone(self.store.claim('new'))
        self.assertEqual(self.store.get('a',identifier)['status'],'cancelled')

    def test_resume_preserves_records(self):
        identifier=self.create();self.store.claim('w');self.store.add_records(identifier,'w',[{'x':1}])
        self.store.checkpoint(identifier,'w',{'pending':[['https://example.com/page2',0]],'pages':1})
        self.store.finish(identifier,'w','cancelled',pages=1);self.store.resume('a',identifier)
        self.assertEqual(self.store.claim('next')['checkpoint']['pages'],1)
        self.assertEqual(len(list(self.store.all_rows(identifier))),1)

    def test_snapshot_export_excludes_new_rows(self):
        identifier=self.create();self.store.claim('w');self.store.add_records(identifier,'w',[{'x':1}])
        upper=self.store.snapshot(identifier);self.store.add_records(identifier,'w',[{'y':2}])
        self.assertEqual(list(self.store.all_rows(identifier,upper=upper)),[{'x':1}])

    def test_quota_and_active_deletion(self):
        identifier=self.create(max_active=1)
        with self.assertRaises(Conflict):self.create(max_active=1)
        with self.assertRaises(Conflict):self.store.delete('a',identifier)
        self.store.cancel('a',identifier);self.assertTrue(self.store.delete('a',identifier))

    def test_simultaneous_claims_have_distinct_jobs(self):
        from concurrent.futures import ThreadPoolExecutor
        self.create();self.create()
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs=list(pool.map(self.store.claim,['one','two']))
        self.assertEqual(len({job['id'] for job in jobs}),2)

    def test_backup_restores_records(self):
        import subprocess,sys
        identifier=self.create();self.store.claim('w');self.store.add_records(identifier,'w',[{'x':1}])
        target=Path(self.temp.name)/'backup.db'
        subprocess.run([sys.executable,'tools/backup.py',str(self.store.path),str(target)],check=True,capture_output=True)
        self.assertEqual(Store(target).get('a',identifier)['row_count'],1)

    def test_oversized_record_is_rejected(self):
        identifier=self.create();self.store.claim('w')
        with self.assertRaises(ValueError):self.store.add_records(identifier,'w',[{'x':'a'*262144}])
        self.assertEqual(self.store.get('a',identifier)['row_count'],0)

    def test_repeated_worker_crashes_stop_automatic_retries(self):
        identifier=self.create()
        for index in range(3):
            self.assertIsNotNone(self.store.claim(str(index)))
            with self.store.connection(write=True) as db:db.execute('UPDATE jobs SET lease_until=0')
        self.assertIsNone(self.store.claim('fourth'))
        job=self.store.get('a',identifier)
        self.assertEqual(job['status'],'failed')
        self.assertIn('worker',job['errors'][0].lower())


class API(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.settings=Settings(database=Path(self.temp.name)/'jobs.db', api_keys={KEY_A:'a',KEY_B:'b'},allowed_hosts=['testserver','localhost'])
        self.app=create_app(self.settings);self.client=TestClient(self.app)
        self.auth={'Authorization':'Bearer '+KEY_A}
    def tearDown(self):self.client.close();self.temp.cleanup()
    def submit(self,**options):
        return self.client.post('/api/v1/jobs',headers=self.auth,json={'url':'https://example.com',**options})

    def test_static_assets_and_health(self):
        for path in ['/', '/app.js','/styles.css','/assets/spider-background.jpg','/api/v1/health']:
            self.assertEqual(self.client.get(path).status_code,200,path)
        self.assertEqual(self.client.get('/api/v1/jobs').status_code,401)
        self.assertEqual(self.client.get('/api/v1/ready',headers=self.auth).status_code,503)

    def test_all_job_routes_are_owner_scoped(self):
        identifier=self.submit().json()['id']
        other={'Authorization':'Bearer '+KEY_B}
        for suffix in ['', '/records','/events','/report','/export']:
            self.assertEqual(self.client.get('/api/v1/jobs/'+identifier+suffix,headers=other).status_code,404,suffix)
        for suffix in ['cancel','resume']:
            self.assertEqual(self.client.post(f'/api/v1/jobs/{identifier}/{suffix}',headers=other).status_code,404)
        self.assertEqual(self.client.delete('/api/v1/jobs/'+identifier,headers=other).status_code,404)

    def test_invalid_and_excessive_inputs(self):
        for settings in [{'max_pages':0},{'mode':'unknown'},{'public_only':False},{'selector':'['},{'max_records':10001},{'max_pages':True}]:
            self.assertEqual(self.submit(**settings).status_code,422,settings)
        self.assertEqual(self.client.post('/api/v1/jobs',headers=self.auth,content='x'*70000).status_code,413)

    def test_csv_formula_protection_and_filters(self):
        identifier=self.submit().json()['id'];store=self.app.state.store;store.claim('w')
        store.add_records(identifier,'w',[{'Type':'JSON','Name':'=HYPERLINK("evil")'},{'Type':'Product','Name':'safe'}])
        output=self.client.get(f'/api/v1/jobs/{identifier}/export?format=csv&kind=JSON',headers=self.auth)
        self.assertEqual(output.status_code,200);self.assertIn("'=HYPERLINK",output.text);self.assertNotIn('safe',output.text)
        output=self.client.get(f'/api/v1/jobs/{identifier}/records?q=safe',headers=self.auth).json()
        self.assertEqual(len(output['items']),1)

    def test_idempotent_api_submission(self):
        headers={**self.auth,'Idempotency-Key':'same'}
        first=self.client.post('/api/v1/jobs',headers=headers,json={'url':'https://example.com'})
        second=self.client.post('/api/v1/jobs',headers=headers,json={'url':'https://example.com'})
        self.assertEqual(first.json()['id'],second.json()['id'])

    def test_chunked_body_limit(self):
        response=self.client.post('/api/v1/jobs',headers=self.auth,content=iter([b'x'*40000,b'x'*40000]))
        self.assertEqual(response.status_code,413)

    def test_overwide_csv_suggests_json(self):
        identifier=self.submit().json()['id'];store=self.app.state.store;store.claim('w')
        store.add_records(identifier,'w',[{f'field_{row}_{column}':column for column in range(180)} for row in range(3)])
        response=self.client.get(f'/api/v1/jobs/{identifier}/export?format=csv',headers=self.auth)
        self.assertEqual(response.status_code,422)
        self.assertIn('JSON',response.json()['error']['message'])

    def test_local_development_rejects_external_origin(self):
        app=create_app(Settings(database=Path(self.temp.name)/'dev.db',development=True,local_guest=True,allowed_hosts=['testserver']))
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/v1/jobs',headers={'Origin':'https://evil.example'}).status_code,403)


class Integration(unittest.TestCase):
    def test_stop_and_resume_keeps_records_without_duplicates(self):
        with website() as (base,routes,calls):
            stop=threading.Event();checkpoints=[]
            config=ScrapeConfig(base+'/catalog/',mode='Products',max_pages=2,delay=0)
            first=Scraper(config,stop=stop,on_records=lambda _:stop.set(),on_checkpoint=checkpoints.append).run()
            self.assertTrue(first.cancelled)
            self.assertEqual(len(first.records),1)
            resumed=Scraper(config,resume_state=checkpoints[-1],initial_records=first.records).run()
            self.assertEqual(len(resumed.records),2)
            self.assertEqual(resumed.pages,2)

    def test_hosted_http_blocks_local_destination(self):
        with website() as (base,routes,calls):
            result=Scraper(ScrapeConfig(base+'/catalog/',public_only=True,respect_robots=False)).run()
            self.assertTrue(result.errors)
            self.assertEqual(sum(calls.values()),0)

    def test_api_worker_persistence_export_and_json(self):
        with tempfile.TemporaryDirectory() as directory, website() as (base,routes,calls):
            settings=Settings(database=Path(directory)/'jobs.db',development=True,local_guest=True,allow_private=True,allowed_hosts=['testserver'])
            app=create_app(settings)
            with TestClient(app) as client:
                for path,mode,expected in [('/catalog/','Products',2),('/json','All data',1)]:
                    response=client.post('/api/v1/jobs',json={'url':base+path,'mode':mode,'max_pages':2,'loading':'standard','delay':.5})
                    self.assertEqual(response.status_code,202,response.text)
                    identifier=response.json()['id'];self.assertTrue(Worker(settings).run_once())
                    job=client.get('/api/v1/jobs/'+identifier).json()
                    self.assertEqual(job['status'],'succeeded',job)
                    exported=client.get(f'/api/v1/jobs/{identifier}/export?format=json').json()
                    self.assertEqual(len(exported),expected)
                    self.assertEqual(Store(settings.database).get('local',identifier)['row_count'],expected)


if __name__=='__main__': unittest.main()
