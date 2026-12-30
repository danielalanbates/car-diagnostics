import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from cardiag.connection import VehicleError
from cardiag.service import Service

SIM_VIN = "1M8GDM9AXKP042788"


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(dir=os.environ.get("CARDIAG_TEST_TMP")))
        self.service = Service(self.directory, poll_seconds=0.1)
        self.service.start()

    def tearDown(self):
        self.service.shutdown()
        shutil.rmtree(self.directory, ignore_errors=True)

    def wait_for_live_values(self, timeout=8.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self.service.state()
            if state["live"] and state["live"]["rpm"]["value"] is not None:
                return state
            time.sleep(0.1)
        self.fail("no live values arrived")

    def test_demo_session_reads_and_logs(self):
        state = self.service.connect("simulator")
        self.assertTrue(state["connected"])
        self.assertTrue(state["simulated"])
        self.assertEqual(state["vin"]["vin"], SIM_VIN)

        state = self.wait_for_live_values()
        self.assertEqual([row["code"] for row in state["stored"]], ["P0171", "P0133"])
        self.assertEqual(state["health"], "attention")
        self.assertIn("codes-stored", [f["id"] for f in state["findings"]])
        self.assertEqual(len(state["live"]), 14)
        self.assertTrue(list((self.directory / "sessions").glob("session-*.csv")))

        self.service.disconnect()
        state = self.service.state()
        self.assertFalse(state["connected"])
        self.assertEqual(state["live"], {})

    def test_unlisted_device_is_refused(self):
        state = self.service.connect("/dev/cardiag-not-here")
        self.assertFalse(state["connected"])
        self.assertIn("not in the list of serial ports", state["error"])

    def test_clear_needs_a_connection(self):
        with self.assertRaises(VehicleError):
            self.service.clear_codes()

    def test_demo_clear_reports_result(self):
        self.service.connect("simulator")
        self.wait_for_live_values()
        state = self.service.clear_codes()
        self.assertEqual(state["stored"], [])
        self.assertEqual(state["message"], "Codes cleared.")
        self.service.disconnect()


if __name__ == "__main__":
    unittest.main()
