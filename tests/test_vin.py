import unittest
from datetime import date

from cardiag.vin import check_digit, decode_vin, model_year_candidates, pick_model_year, region_for

SAMPLE = "1M8GDM9AXKP042788"  # the example VIN from the VIN standard, check digit X
TODAY = date(2026, 12, 30)


class VinTests(unittest.TestCase):
    def test_sample_vin_decodes(self):
        info = decode_vin(SAMPLE, today=TODAY)
        self.assertTrue(info.format_ok)
        self.assertTrue(info.check_digit_ok)
        self.assertEqual(info.model_year, 2019)
        self.assertEqual(info.region, "North America")

    def test_check_digit(self):
        self.assertEqual(check_digit(SAMPLE), "X")

    def test_wrong_check_digit_is_reported(self):
        info = decode_vin(SAMPLE[:8] + "0" + SAMPLE[9:], today=TODAY)
        self.assertTrue(info.format_ok)
        self.assertFalse(info.check_digit_ok)

    def test_letters_i_o_q_are_rejected(self):
        info = decode_vin("1M8GDM9AIKP042788", today=TODAY)
        self.assertFalse(info.format_ok)
        self.assertIsNone(info.check_digit_ok)

    def test_short_vin_is_rejected(self):
        self.assertFalse(decode_vin("1M8GDM9AXKP0427", today=TODAY).format_ok)

    def test_model_year_repeats_every_thirty_years(self):
        self.assertEqual(model_year_candidates("A"), [1980, 2010])
        self.assertEqual(pick_model_year("A", today=TODAY), 2010)
        self.assertEqual(pick_model_year("9", today=TODAY), 2009)
        self.assertEqual(pick_model_year("K", today=TODAY), 2019)

    def test_region_from_first_character(self):
        self.assertEqual(region_for("1"), "North America")
        self.assertEqual(region_for("J"), "Asia")
        self.assertEqual(region_for("W"), "Europe")
        self.assertIsNone(region_for("0"))


if __name__ == "__main__":
    unittest.main()
