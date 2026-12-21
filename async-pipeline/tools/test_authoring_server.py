"""Exercise the same origin checks for images, API reads and job creation."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
import unittest

from authoring_server import Handler


class LocalApiTest(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, origin=None):
        client = HTTPConnection(*self.server.server_address, timeout=2)
        self.addCleanup(client.close)
        client.request(method, path, headers={"Origin": origin} if origin else {})
        return client.getresponse()

    def test_vite_and_cli(self):
        for origin in ("http://localhost:5180", "http://[::1]:5180", "http://127.0.0.1:5180", None):
            with self.subTest(origin=origin):
                response = self.request("GET", "/health", origin)
                self.assertEqual(response.status, 200)
                self.assertEqual(response.getheader("Access-Control-Allow-Origin"), origin)

    def test_other_origins_are_rejected_before_processing(self):
        for method, path in (("GET", "/library"), ("POST", "/cases"), ("OPTIONS", "/scan")):
            with self.subTest(method=method):
                response = self.request(method, path, "https://example.org")
                self.assertEqual(response.status, 403)
                self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))


if __name__ == "__main__":
    unittest.main()
