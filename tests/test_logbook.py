import os
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from cardiag.logbook import SessionLog, read_session, summarize

SCRATCH = Path(os.environ["CARDIAG_TEST_TMP"]) if os.environ.get("CARDIAG_TEST_TMP") else None


class SessionLogTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(dir=SCRATCH))

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_round_trip_and_summary(self):
        log = SessionLog(self.directory / "sessions", started=datetime(2026, 12, 30, 9, 0, 0))
        log.write({"rpm": 800.0, "coolant": 80.0})
        log.write({"rpm": 900.0, "coolant": 82.0})
        log.close()
        self.assertEqual(log.path.name, "session-20261230-090000.csv")
        rows = read_session(log.path)
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0]["maf"])
        stats = summarize(rows)
        self.assertEqual(stats["rpm"]["max"], 900.0)
        self.assertAlmostEqual(stats["rpm"]["avg"], 850.0)
        self.assertEqual(stats["rpm"]["n"], 2.0)
        self.assertNotIn("maf", stats)


if __name__ == "__main__":
    unittest.main()
