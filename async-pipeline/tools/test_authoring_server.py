"""Exercise the same origin checks for images, API reads and job creation."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
import unittest

from unittest.mock import patch

import cv2
import numpy as np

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

    def test_oversize_before_reading_body(self):
        for path in ("/cases", "/cases/example/prep"):
            client = HTTPConnection(*self.server.server_address, timeout=2)
            self.addCleanup(client.close)
            client.request("POST", path, headers={"Content-Length": str(40 * 1024 * 1024)})
            self.assertEqual(client.getresponse().status, 413)

    def test_invalid_page_is_rejected_before_saving(self):
        photo = cv2.imencode(".jpg", np.zeros((100, 100, 3), np.uint8))[1].tobytes()
        for path, field, invalid, label in [
            ("/cases", "board", b"", "map and diagram"),
            ("/cases", "people", b"wrong type" * 10, "people page"),
            ("/cases", "clues", b"\xff\xd8\xff" + bytes(50), "clue page"),
            ("/cases/example/prep", "board", b"bad", "replacement board"),
        ]:
            with self.subTest(field=field), patch("authoring_server.create_case") as create, \
                    patch("authoring_server.save_prep") as save:
                fields = {"people": photo, "board": photo, "source": b"camera", field: invalid}
                body = b"".join(b'--pages\r\nContent-Disposition: form-data; name="' + name.encode()
                                + b'"\r\n\r\n' + data + b'\r\n' for name, data in fields.items())
                client = HTTPConnection(*self.server.server_address, timeout=2)
                self.addCleanup(client.close)
                client.request("POST", path, body + b"--pages--\r\n",
                               {"Content-Type": "multipart/form-data; boundary=pages"})
                response = client.getresponse()
                self.assertEqual(response.status, 400)
                self.assertIn(label, response.read().decode())
                create.assert_not_called()
                save.assert_not_called()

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
