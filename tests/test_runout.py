import random
import struct
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from runout import RunoutClicks


def audio(click_times=(), seconds=11, rate=1000):
    rng = random.Random(8)
    samples = [rng.randint(-5, 5) for _ in range(seconds * rate)]
    for when in click_times:
        samples[round(when * rate)] = 5000
    return struct.pack(f"<{len(samples)}h", *samples)


class RunoutClicksTests(unittest.TestCase):
    def test_periodic_clicks_are_a_candidate_even_with_unrelated_pops(self):
        detector = RunoutClicks(1000, 1)
        detector.feed(audio([0.3, 2.1, 3.9, 5.7, 7.5, 9.3, 4.7]))
        self.assertTrue(detector.candidate())

    def test_noise_and_a_few_irregular_pops_are_not_candidates(self):
        for clicks in ([], [0.3, 2.1, 5.2, 7.6]):
            with self.subTest(clicks=clicks):
                detector = RunoutClicks(1000, 1)
                detector.feed(audio(clicks))
                self.assertFalse(detector.candidate())

    def test_regular_fast_beats_do_not_claim_runout(self):
        detector = RunoutClicks(1000, 1)
        detector.feed(audio([0.2 + n * 0.45 for n in range(24)]))
        self.assertFalse(detector.candidate())

    def test_45_rpm_clicks_report_the_observed_period(self):
        detector = RunoutClicks(1000, 1)
        detector.feed(audio([0.2 + n * 4 / 3 for n in range(8)]))
        self.assertTrue(detector.candidate())
        self.assertAlmostEqual(detector.period_seconds, 4 / 3, delta=0.02)

    def test_ringing_is_one_burst_at_both_supported_speeds(self):
        for period in (1.8, 4 / 3):
            with self.subTest(period=period):
                clicks = [
                    0.3 + n * period + ringing
                    for n in range(8) for ringing in (0, 0.06, 0.12, 0.18)
                    if 0.3 + n * period + ringing < 10
                ]
                detector = RunoutClicks(1000, 1)
                detector.feed(audio(clicks))
                self.assertTrue(detector.candidate())
                self.assertAlmostEqual(detector.period_seconds, period, delta=0.02)

    def test_irregular_bursts_and_faster_45_rpm_harmonics_are_rejected(self):
        irregular = [
            when + ringing for when in (1.2, 2.9, 5.8, 8.2)
            for ringing in (0, 0.06, 0.12, 0.18)
        ]
        for clicks in (irregular, [0.1 + n * 2 / 3 for n in range(16)]):
            with self.subTest(clicks=clicks):
                detector = RunoutClicks(1000, 1)
                detector.feed(audio(clicks))
                self.assertFalse(detector.candidate())
                self.assertIsNone(detector.period_seconds)

    def test_partial_window_and_reset_do_not_report_a_candidate(self):
        detector = RunoutClicks(1000, 1)
        detector.feed(audio([0.3, 2.1, 3.9, 5.7], seconds=7))
        self.assertFalse(detector.candidate())
        detector.feed(audio([0.3, 2.1, 3.9, 5.7, 7.5, 9.3]))
        self.assertTrue(detector.candidate())
        detector.reset()
        self.assertFalse(detector.candidate())
        self.assertIsNone(detector.period_seconds)

    def test_fragmented_input_matches_whole_input(self):
        pcm = audio([0.3, 2.1, 3.9, 5.7, 7.5, 9.3])
        detector = RunoutClicks(1000, 1)
        for start in range(0, len(pcm), 74):
            detector.feed(pcm[start:start + 74])
        self.assertTrue(detector.candidate())


if __name__ == "__main__":
    unittest.main()
