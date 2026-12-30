import http.client
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from cardiag.server import create_server
from cardiag.service import Service

JSON_HEADERS = {"Content-Type": "application/json", "X-Cardiag-Request": "1"}


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = Path(tempfile.mkdtemp(dir=os.environ.get("CARDIAG_TEST_TMP")))
        cls.service = Service(cls.directory, poll_seconds=0.2)
        cls.service.start()
        cls.server = create_server(cls.service, port=0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.service.shutdown()
        shutil.rmtree(cls.directory, ignore_errors=True)

    def request(self, method, path, body=None, headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        sent = {"Host": host or f"127.0.0.1:{self.port}"}
        sent.update(headers or {})
        conn.request(method, path, body=body, headers=sent)
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response.status, dict(response.getheaders()), data

    def post_json(self, path, payload, headers=None):
        return self.request("POST", path, body=json.dumps(payload).encode(), headers=headers or JSON_HEADERS)

    def test_index_page_and_security_headers(self):
        status, headers, data = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Car Diagnostics", data)
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_static_assets(self):
        for name in ("app.js", "app.css", "logo.svg"):
            status, _, _ = self.request("GET", f"/static/{name}")
            self.assertEqual(status, 200, name)
        _, headers, _ = self.request("GET", "/static/app.js")
        self.assertIn("javascript", headers["Content-Type"])

    def test_missing_and_traversal_paths_are_not_served(self):
        self.assertEqual(self.request("GET", "/static/missing.js")[0], 404)
        self.assertEqual(self.request("GET", "/static/../cli.py")[0], 404)
        self.assertEqual(self.request("GET", "/nothing-here")[0], 404)

    def test_foreign_host_is_refused(self):
        self.assertEqual(self.request("GET", "/api/state", host="evil.example")[0], 403)

    def test_state_and_ports_are_json(self):
        status, _, data = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(data)["connected"])
        status, _, data = self.request("GET", "/api/ports")
        ports = json.loads(data)["ports"]
        self.assertEqual(status, 200)
        self.assertEqual(ports[0]["path"], "simulator")

    def test_post_needs_the_request_header_and_json_type(self):
        body = json.dumps({"port": "simulator"}).encode()
        self.assertEqual(self.request("POST", "/api/connect", body=body, headers={
            "Content-Type": "application/json"})[0], 403)
        self.assertEqual(self.request("POST", "/api/connect", body=body, headers={
            "Content-Type": "text/plain", "X-Cardiag-Request": "1"})[0], 403)

    def test_cross_origin_post_is_refused(self):
        headers = dict(JSON_HEADERS, Origin="http://evil.example")
        self.assertEqual(self.post_json("/api/connect", {"port": "simulator"}, headers)[0], 403)

    def test_bad_bodies_are_refused(self):
        self.assertEqual(self.request("POST", "/api/connect", body=b"{nope", headers=JSON_HEADERS)[0], 400)
        self.assertEqual(self.request("POST", "/api/connect", body=b"[1, 2]", headers=JSON_HEADERS)[0], 400)
        big = b"{" + b" " * 5000 + b"}"
        self.assertEqual(self.request("POST", "/api/connect", body=big, headers=JSON_HEADERS)[0], 413)

    def test_connect_clear_and_disconnect(self):
        status, _, data = self.post_json("/api/connect", {"port": "simulator"})
        self.assertEqual(status, 200)
        state = json.loads(data)
        self.assertTrue(state["connected"])
        self.assertTrue(state["simulated"])

        status, _, _ = self.post_json("/api/clear-codes", {})
        self.assertEqual(status, 400)  # the confirmation word is required
        status, _, data = self.post_json("/api/clear-codes", {"confirm": "CLEAR"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["stored"], [])

        status, _, data = self.post_json("/api/disconnect", {})
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(data)["connected"])


if __name__ == "__main__":
    unittest.main()
