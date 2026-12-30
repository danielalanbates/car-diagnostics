import contextlib
import io
import os
import shutil
import socket
import tempfile
import unittest
from pathlib import Path

from cardiag.cli import main
from cardiag.logbook import SessionLog


class CliTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(dir=os.environ.get("CARDIAG_TEST_TMP")))

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_scan_against_simulator(self):
        code, out, _ = self.run_cli("scan", "--simulate")
        self.assertEqual(code, 0)
        self.assertIn("1M8GDM9AXKP042788", out)
        self.assertIn("check digit OK", out)
        self.assertIn("P0171  System Too Lean", out)
        self.assertIn("Health: attention", out)

    def test_scan_needs_a_source(self):
        code, _, err = self.run_cli("scan")
        self.assertEqual(code, 2)
        self.assertIn("--port", err)

    def test_summary_reads_a_session(self):
        log = SessionLog(self.directory)
        log.write({"rpm": 800.0, "coolant": 60.0})
        log.write({"rpm": 820.0, "coolant": 61.0})
        log.close()
        code, out, _ = self.run_cli("summary", str(log.path))
        self.assertEqual(code, 0)
        self.assertIn("2 readings", out)
        self.assertIn("rpm", out)

    def test_serve_reports_a_busy_port(self):
        blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        try:
            port = blocker.getsockname()[1]
            code, _, err = self.run_cli("serve", "--port", str(port), "--data-dir", str(self.directory))
            self.assertEqual(code, 1)
            self.assertIn("already in use", err)
        finally:
            blocker.close()

    def test_ports_lists_without_error(self):
        code, _, _ = self.run_cli("ports")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
