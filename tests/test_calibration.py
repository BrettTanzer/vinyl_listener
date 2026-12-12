import struct
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from calibration import calibrated_threshold


class CalibrationTests(unittest.TestCase):
    def test_quiet_and_valid_samples_still_set_threshold(self):
        messages = []
        self.assertEqual(calibrated_threshold(struct.pack("<h", 41), 500, messages.append), 300)
        self.assertEqual(calibrated_threshold(struct.pack("<h", 1000), 500, messages.append), 2500)

    def test_full_scale_threshold_keeps_previous_threshold_and_warns(self):
        messages = []
        audio = struct.pack("<h", 13432)
        self.assertEqual(calibrated_threshold(audio, 500, messages.append), 500)
        self.assertIn("33580", messages[-1])
        self.assertIn("needle lifted", messages[-1])
        self.assertEqual(calibrated_threshold(audio, 4802, messages.append), 4802)
        self.assertEqual(calibrated_threshold(struct.pack("<h", -32768), 500, messages.append), 500)

    def test_empty_samples_are_not_calibrated_as_silence(self):
        with self.assertRaises(ValueError):
            calibrated_threshold(b"", 500, lambda message: None)


if __name__ == "__main__":
    unittest.main()
