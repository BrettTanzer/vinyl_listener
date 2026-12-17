import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
import catalog_selection
from catalog_selection import CatalogSelectionMonitor


TEST_KEY = "test_" + "x" * 40


class SelectionHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get("Authorization")))
        if self.server.status == 302:
            self.send_response(302)
            self.send_header("Location", "/redirect-target")
            self.end_headers()
            return
        self.send_response(self.server.status)
        self.end_headers()
        self.wfile.write(self.server.body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.requests.append((self.path, self.headers.get("Authorization"), body))
        self.send_response(self.server.status)
        self.end_headers()
        self.wfile.write(self.server.match_body)

    def log_message(self, format, *args):
        pass


class CatalogSelectionTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), SelectionHandler)
        self.server.status = 200
        self.server.body = b'{"record": null}'
        self.server.match_body = b'{"status": "unresolved", "record": null, "matching_vinyl_ids": []}'
        self.server.requests = []
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/playback/selection"
        self.logs = []
        self.monitor = CatalogSelectionMonitor(TEST_KEY, self.logs.append)

    def test_selection_refresh_retains_stale_data_on_failure_and_recovers(self):
        record = {"copy": {"vinyl_id": "VINYL-0001"}, "discs": []}
        with patch.object(catalog_selection, "SELECTION_URL", self.url):
            self.monitor.refresh()
            self.assertEqual(self.monitor.snapshot(), ("empty", None))
            self.server.body = json.dumps({"record": record}).encode()
            self.monitor.refresh()
            status, received = self.monitor.snapshot()
            self.assertEqual((status, received), ("selected", record))
            received["copy"]["vinyl_id"] = "changed"
            self.assertEqual(self.monitor.snapshot()[1], record)
            self.server.status = 403
            self.monitor.refresh()
            self.monitor.refresh()
            self.assertEqual(self.monitor.snapshot(), ("selected", record))
            self.assertEqual(self.logs.count("Catalog unavailable: HTTP 403."), 1)
            self.server.status = 200
            self.monitor.refresh()
            self.assertEqual(self.monitor.snapshot(), ("selected", record))
        self.assertTrue(all(header == f"Bearer {TEST_KEY}" for _, header in self.server.requests))
        self.assertNotIn(TEST_KEY, " ".join(self.logs))

    def test_redirect_is_not_followed_and_malformed_response_is_unavailable(self):
        with patch.object(catalog_selection, "SELECTION_URL", self.url):
            self.server.status = 302
            self.monitor.refresh()
            self.assertEqual(self.monitor.snapshot(), ("unavailable", None))
            self.assertEqual(len(self.server.requests), 1)
            self.server.status = 200
            self.server.body = b'{"record": {"copy": {}}}'
            self.monitor.refresh()
            self.assertEqual(self.monitor.snapshot(), ("unavailable", None))
            self.assertIn("invalid or oversized", self.logs[-1])

    def test_network_failure_and_invalid_keys_are_reported_without_secrets(self):
        with patch.object(self.monitor._opener, "open", side_effect=URLError(TEST_KEY)):
            self.monitor.refresh()
        self.assertEqual(self.monitor.snapshot(), ("unavailable", None))
        self.assertNotIn(TEST_KEY, " ".join(self.logs))
        for key in ("short", "x" * 31 + " ", "x" * 31 + "\n", None):
            with self.subTest(key=key), self.assertRaises(ValueError):
                CatalogSelectionMonitor(key, self.logs.append)

    def test_monitor_runs_in_background_and_stops(self):
        updated = threading.Event()
        monitor = CatalogSelectionMonitor(TEST_KEY, lambda message: updated.set())
        with patch.object(catalog_selection, "SELECTION_URL", self.url):
            monitor.start()
            try:
                self.assertTrue(updated.wait(3))
                self.assertEqual(monitor.snapshot(), ("empty", None))
            finally:
                monitor.stop()
        self.assertFalse(monitor._thread.is_alive())

    def test_recognition_resolution_becomes_authoritative_after_match(self):
        record = {"copy": {"vinyl_id": "VINYL-0003"}, "discs": []}
        self.server.match_body = json.dumps(
            {
                "status": "exact",
                "record": record,
                "matching_vinyl_ids": ["VINYL-0003"],
            }
        ).encode()
        with patch.object(catalog_selection, "MATCH_URL", self.url):
            resolved = self.monitor.resolve(
                "Billy Joel", "Travellin' Prayer", "USAAA0000001"
            )
        self.assertEqual(resolved, record)
        self.assertEqual(self.monitor.snapshot(), ("selected", record))
        request_path, header, body = self.server.requests[-1]
        self.assertEqual(request_path, "/api/playback/selection")
        self.assertEqual(header, f"Bearer {TEST_KEY}")
        self.assertEqual(
            json.loads(body),
            {
                "artist": "Billy Joel",
                "title": "Travellin' Prayer",
                "isrc": "USAAA0000001",
            },
        )

    def test_probable_resolution_is_adopted_as_selected_record(self):
        record = {"copy": {"vinyl_id": "VINYL-0003"}, "discs": []}
        self.server.match_body = json.dumps(
            {
                "status": "probable",
                "record": record,
                "matching_vinyl_ids": ["VINYL-0003"],
            }
        ).encode()
        with patch.object(catalog_selection, "MATCH_URL", self.url):
            self.assertEqual(
                self.monitor.resolve("Billy Joel", "Travellin' Prayer"),
                record,
            )
        self.assertEqual(self.monitor.snapshot(), ("selected", record))
        self.assertIn("(Probable)", self.logs[-1])

    def test_unresolved_recognition_disables_stale_manual_selection(self):
        manual = {"copy": {"vinyl_id": "VINYL-0002"}, "discs": []}
        self.server.body = json.dumps({"record": manual}).encode()
        with patch.object(catalog_selection, "SELECTION_URL", self.url), \
                patch.object(catalog_selection, "MATCH_URL", self.url):
            self.monitor.refresh()
            self.assertEqual(self.monitor.snapshot(), ("selected", manual))
            self.assertIsNone(self.monitor.resolve("Billy Joel", "Travellin' Prayer"))
            self.assertEqual(self.monitor.snapshot(), ("unresolved", None))

    def test_resolution_failure_preserves_last_exact_record(self):
        record = {"copy": {"vinyl_id": "VINYL-0003"}, "discs": []}
        self.server.match_body = json.dumps(
            {"status": "exact", "record": record, "matching_vinyl_ids": ["VINYL-0003"]}
        ).encode()
        with patch.object(catalog_selection, "MATCH_URL", self.url):
            self.assertEqual(
                self.monitor.resolve("Billy Joel", "Travellin' Prayer"),
                record,
            )
            with patch.object(self.monitor._opener, "open", side_effect=URLError("timeout")):
                self.assertEqual(
                    self.monitor.resolve("Billy Joel", "Travellin' Prayer"),
                    record,
                )
        self.assertEqual(self.monitor.snapshot(), ("selected", record))


if __name__ == "__main__":
    unittest.main()
