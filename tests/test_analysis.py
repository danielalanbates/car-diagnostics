import unittest

from cardiag.analysis import assess, code_severity, health, warmup_findings


def healthy(**overrides):
    reading = {
        "rpm": 780, "speed": 0, "coolant": 90, "voltage": 14.2,
        "stft1": 1.0, "ltft1": 2.0, "stft2": 0, "ltft2": 0,
        "mil": False, "stored": [], "pending": [],
        "readiness": [{"name": "MISFIRE_MONITORING", "available": True, "complete": True}],
    }
    reading.update(overrides)
    return reading


def pairs(findings):
    return {(f.id, f.severity) for f in findings}


class CodeSeverityTests(unittest.TestCase):
    def test_misfire_is_alert(self):
        self.assertEqual(code_severity("P0301", True), "alert")

    def test_fuel_trim_is_warn(self):
        self.assertEqual(code_severity("P0171", False), "warn")

    def test_evaporative_leak_is_info(self):
        self.assertEqual(code_severity("P0455", True), "info")

    def test_unknown_code_follows_the_lamp(self):
        self.assertEqual(code_severity("P1234", True), "warn")
        self.assertEqual(code_severity("P1234", False), "info")


class AssessTests(unittest.TestCase):
    def test_healthy_reading_is_all_clear(self):
        findings = assess(healthy())
        self.assertEqual([f.id for f in findings], ["all-clear"])
        self.assertEqual(health(findings), "ok")

    def test_stored_code_needs_attention(self):
        findings = assess(healthy(mil=True, stored=[("P0171", "System Too Lean")]))
        self.assertIn(("codes-stored", "warn"), pairs(findings))
        self.assertEqual(health(findings), "attention")

    def test_low_charging_voltage_while_running_is_alert(self):
        findings = assess(healthy(voltage=11.6))
        self.assertIn(("charging", "alert"), pairs(findings))
        self.assertEqual(health(findings), "action")

    def test_voltage_is_ignored_with_engine_off(self):
        findings = assess(healthy(rpm=0, speed=None, voltage=12.4))
        self.assertNotIn("charging", [f.id for f in findings])

    def test_overheating_is_alert(self):
        self.assertIn(("coolant", "alert"), pairs(assess(healthy(coolant=112))))

    def test_large_fuel_trim_is_alert(self):
        self.assertIn(("fuel-trim-b1", "alert"), pairs(assess(healthy(stft1=12.0, ltft1=14.0))))

    def test_incomplete_monitor_is_information_only(self):
        findings = assess(healthy(readiness=[{"name": "CATALYST_MONITORING", "available": True, "complete": False}]))
        self.assertIn(("readiness", "info"), pairs(findings))
        self.assertEqual(health(findings), "ok")

    def test_lamp_without_codes_needs_attention(self):
        self.assertIn("mil-without-codes", [f.id for f in assess(healthy(mil=True))])


class WarmupTests(unittest.TestCase):
    def test_reaching_operating_temperature_is_reported(self):
        samples = [{"t": t, "rpm": 800, "coolant": c} for t, c in [(0, 20), (300, 60), (420, 81)]]
        findings = warmup_findings(samples)
        self.assertEqual([f.id for f in findings], ["warmup"])
        self.assertIn("7.0 min", findings[0].title)

    def test_slow_warm_up_is_flagged(self):
        samples = [{"t": t, "rpm": 800, "coolant": 60} for t in range(0, 701, 60)]
        self.assertEqual([(f.id, f.severity) for f in warmup_findings(samples)], [("warmup-slow", "warn")])

    def test_too_little_data_gives_no_finding(self):
        self.assertEqual(warmup_findings([]), [])


if __name__ == "__main__":
    unittest.main()
