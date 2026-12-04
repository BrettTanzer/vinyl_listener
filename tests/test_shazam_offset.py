import math
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from shazam_offset import first_match_offset


class ShazamOffsetTests(unittest.TestCase):
    def test_extracts_first_raw_match_offset(self):
        response = {"matches": [{"offset": 12.2389}, {"offset": 12.7}]}
        self.assertEqual(first_match_offset(response), 12.2389)
        self.assertEqual(first_match_offset({"matches": [{"offset": -0.5}]}), -0.5)

    def test_missing_or_invalid_offsets_are_not_used(self):
        for response in (
            None, {}, {"matches": []}, {"matches": [None]},
            {"matches": [{}]}, {"matches": [{"offset": True}]},
            {"matches": [{"offset": "12.2"}]}, {"matches": [{"offset": math.nan}]},
            {"matches": [{"offset": math.inf}]}, {"matches": [{"offset": 10**400}]},
        ):
            with self.subTest(response=response):
                self.assertIsNone(first_match_offset(response))


if __name__ == "__main__":
    unittest.main()
