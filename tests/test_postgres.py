"""Run shared behavior tests on a real, isolated PostgreSQL database.

Set SCRIPY_TEST_POSTGRES_URL to a disposable test cluster's maintenance DB.
Each test creates/drops ONLY its own scripy_test_<uuid> database.
"""
import os
import unittest
import uuid
from unittest.mock import patch
from urllib.parse import urlsplit, urlunsplit

import test_accounts as account_tests
import test_admin as admin_tests
import test_server as server_tests
from scripy_server.store import Store

URL = os.environ.get('SCRIPY_TEST_POSTGRES_URL','')


class DatabaseFixture:
    def setUp(self):
        import psycopg
        from psycopg import sql
        name = 'scripy_test_'+uuid.uuid4().hex
        with psycopg.connect(URL, autocommit=True) as db:
            db.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
        def drop():
            with psycopg.connect(URL, autocommit=True) as db:
                db.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))
        self.addCleanup(drop)
        parsed = urlsplit(URL)
        target = urlunsplit((parsed.scheme,parsed.netloc,'/'+name,parsed.query,''))
        def factory(path): return Store(target)
        for module in ['scripy_server.api','scripy_server.worker','test_server']:
            replacement = patch(module+'.Store', side_effect=factory)
            replacement.start(); self.addCleanup(replacement.stop)
        super().setUp()


@unittest.skipUnless(URL, 'Set SCRIPY_TEST_POSTGRES_URL for real PostgreSQL integration tests.')
class PostgresAccounts(DatabaseFixture, account_tests.Accounts):
    pass


@unittest.skipUnless(URL, 'Set SCRIPY_TEST_POSTGRES_URL for real PostgreSQL integration tests.')
class PostgresAPI(DatabaseFixture, server_tests.API):
    pass


@unittest.skipUnless(URL, 'Set SCRIPY_TEST_POSTGRES_URL for real PostgreSQL integration tests.')
class PostgresAdmin(DatabaseFixture, admin_tests.Admin):
    pass


@unittest.skipUnless(URL, 'Set SCRIPY_TEST_POSTGRES_URL for real PostgreSQL integration tests.')
class PostgresQueue(DatabaseFixture, server_tests.Database):
    @unittest.skip('SQLite file backup is covered locally; PostgreSQL uses pg_dump/provider backups.')
    def test_backup_restores_records(self):
        pass
