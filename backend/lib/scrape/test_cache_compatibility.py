import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from requests_cache import CachedSession

from .scrape import LimitedCachedSession


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.server.requests += 1
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Set-Cookie', 'fixture=1; Path=/')
        self.end_headers()
        self.wfile.write(b'{"fixture":true}')


class ScraperCacheCompatibilityTests(unittest.TestCase):
    def test_sqlite_cache_round_trips_response_and_cookies(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            ThreadingHTTPServer(('127.0.0.1', 0), FixtureHandler) as server,
        ):
            server.requests = 0
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                for session_type, options in (
                    (CachedSession, {}),
                    (LimitedCachedSession, {'per_second': 10}),
                ):
                    with self.subTest(session=session_type.__name__):
                        server.requests = 0
                        url = f'http://127.0.0.1:{server.server_port}/fixture'
                        cache = Path(tmp) / session_type.__name__
                        with session_type(str(cache), backend='sqlite', **options) as session:
                            initial = session.get(url, timeout=3)
                            cached = session.get(url, timeout=3)
                        self.assertEqual(initial.json(), {'fixture': True})
                        self.assertEqual(cached.json(), initial.json())
                        self.assertFalse(initial.from_cache)
                        self.assertTrue(cached.from_cache)
                        self.assertEqual(cached.cookies.get('fixture'), '1')
                        self.assertEqual(server.requests, 1)
            finally:
                server.shutdown()
                worker.join(timeout=3)
