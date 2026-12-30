import unittest

from cardiag.connection import Vehicle, VehicleError
from cardiag.simulator import ELM327Simulator, SimVehicle

SIM_VIN = "1M8GDM9AXKP042788"


class VehicleOverSimulatorTests(unittest.TestCase):
    """Runs python-OBD's real init and query code against the simulated adapter."""

    @classmethod
    def setUpClass(cls):
        cls.sim = ELM327Simulator(SimVehicle())
        cls.sim.start()
        cls.vehicle = Vehicle(cls.sim.path, 38400)
        cls.vehicle.connect()

    @classmethod
    def tearDownClass(cls):
        cls.vehicle.close()
        cls.sim.stop()

    def test_identity(self):
        self.assertTrue(self.vehicle.linked)
        self.assertEqual(self.vehicle.status_text(), "Connected to vehicle")
        self.assertEqual(self.vehicle.adapter_version(), "ELM327 v1.5")
        self.assertIn("ISO 15765-4", self.vehicle.protocol_name())

    def test_vin_is_complete(self):
        self.assertEqual(self.vehicle.vin(), SIM_VIN)

    def test_stored_codes_have_descriptions(self):
        codes = self.vehicle.stored_codes()
        self.assertEqual([code for code, _ in codes], ["P0171", "P0133"])
        self.assertTrue(all(text for _, text in codes))
        self.assertEqual(self.vehicle.pending_codes(), [])

    def test_monitor_status(self):
        status = self.vehicle.monitor()
        self.assertTrue(status["mil"])
        self.assertEqual(status["dtc_count"], 2)
        names = {item["name"] for item in status["readiness"]}
        self.assertIn("MISFIRE_MONITORING", names)
        self.assertNotIn("", names)
        self.assertNotIn("None", names)

    def test_live_values(self):
        live = self.vehicle.live()
        self.assertAlmostEqual(live["rpm"], 780, delta=1)
        self.assertAlmostEqual(live["coolant"], 88, delta=0.5)
        self.assertAlmostEqual(live["voltage"], 14.1, delta=0.05)
        self.assertAlmostEqual(live["ltft1"], 11.0, delta=0.1)
        self.assertEqual(set(live), {
            "rpm", "speed", "coolant", "intake", "load", "throttle", "maf",
            "stft1", "ltft1", "stft2", "ltft2", "voltage", "fuel", "runtime",
        })


class ClearCodesTests(unittest.TestCase):
    def test_clear_removes_stored_codes_and_lamp(self):
        sim = ELM327Simulator(SimVehicle())
        sim.start()
        vehicle = Vehicle(sim.path, 38400)
        try:
            vehicle.connect()
            self.assertEqual(len(vehicle.stored_codes()), 2)
            vehicle.clear_codes()
            self.assertEqual(vehicle.stored_codes(), [])
            self.assertFalse(vehicle.monitor()["mil"])
        finally:
            vehicle.close()
            sim.stop()


class NoAdapterTests(unittest.TestCase):
    def test_missing_device_raises_vehicle_error(self):
        with self.assertRaises(VehicleError):
            Vehicle("/dev/cardiag-no-such-device", 38400).connect()


if __name__ == "__main__":
    unittest.main()
