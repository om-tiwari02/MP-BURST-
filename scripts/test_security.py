import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import mongomock
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from app import security


class SecurityTests(unittest.TestCase):
    def test_mongo_limit_is_shared_and_expires_at_next_window(self):
        database = mongomock.MongoClient().limits
        with patch.object(security, 'mongo_enabled', return_value=True), patch.object(security, 'database', return_value=database):
            with ThreadPoolExecutor(max_workers=8) as executor:
                results = list(executor.map(lambda _: security.consume_limit('/login', 'client', now=600), range(20)))
            self.assertEqual(results.count(0), 10)
            self.assertEqual(results.count(60), 10)
            self.assertEqual(security.consume_limit('/login', 'client', now=660), 0)

    def test_sqlite_limit(self):
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        with patch.object(security, 'mongo_enabled', return_value=False), patch.object(security, 'engine', engine):
            security.initialize_limits()
            for _ in range(10):
                self.assertEqual(security.consume_limit('/login', 'client', now=600), 0)
            self.assertEqual(security.consume_limit('/login', 'client', now=610), 50)
            self.assertEqual(security.consume_limit('/login', 'client', now=660), 0)

    def test_origin_headers_and_retry_response(self):
        app = FastAPI()
        app.middleware('http')(security.protect)
        app.add_api_route('/login', lambda: {'ok': True}, methods=['POST'])
        with patch.dict('os.environ', {'APP_ENV': 'production', 'APP_BASE_URL': 'https://exam.example'}), TestClient(app, base_url='https://exam.example') as client:
            self.assertEqual(client.post('/login', headers={'Origin': 'https://elsewhere.example'}).status_code, 403)
            self.assertEqual(client.post('/login').status_code, 403)
            with patch.object(security, 'consume_limit', return_value=0):
                response = client.post('/login', headers={'Origin': 'https://exam.example'})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers['X-Frame-Options'], 'DENY')
                self.assertIn('Strict-Transport-Security', response.headers)
            with patch.object(security, 'consume_limit', return_value=30):
                response = client.post('/login', headers={'Origin': 'https://exam.example'})
                self.assertEqual(response.status_code, 429)
                self.assertEqual(response.headers['Retry-After'], '30')
            with patch.object(security, 'consume_limit', side_effect=RuntimeError):
                self.assertEqual(client.post('/login', headers={'Origin': 'https://exam.example'}).status_code, 503)


if __name__ == '__main__':
    unittest.main()
