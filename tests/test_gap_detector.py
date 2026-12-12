import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from gap_detector import GapDetector, ShadowGapMonitor, run_shadow_diagnostic


class GapDetectorTests(unittest.TestCase):
    def test_confirmed_bleach_gaps_have_sustained_low_rms_observations(self):
        cases = [
            (6316.81, [(0, 11359, 1049.30), (1, 6502, 754.80), (2, 6866, 1517.96), (3, 5958, 1465.38)]),
            (4007.79, [(0, 1234, 249.27), (1, 882, 231.28), (2, 2470, 389.42)]),
        ]
        for music_rms, observations in cases:
            with self.subTest(music_rms=music_rms):
                detector = GapDetector(music_rms)
                results = [detector.observe(*observation) for observation in observations]
                self.assertIn("quiet_candidate", results)
                self.assertNotIn("boundary_candidate", results)

    def test_peak_click_does_not_reset_low_rms_candidate(self):
        detector = GapDetector(6000)
        observations = [(0, 3000, 1000), (1, 32767, 1000), (2, 3000, 1000)]
        self.assertEqual([detector.observe(*item) for item in observations], [None, None, "quiet_candidate"])

    def test_short_drop_during_music_does_not_reach_hold(self):
        detector = GapDetector(6000)
        observations = [(0, 10000, 4000), (1, 2000, 1000), (2, 10000, 4000),
                        (3, 10000, 4000)]
        self.assertEqual([detector.observe(*item) for item in observations], [None] * 4)

    def test_recorded_end_of_side_fade_is_not_classified_as_runout(self):
        detector = GapDetector(5519.18)
        observations = [
            (0, 18399, 3988.73), (1, 18064, 3795.75), (2, 18979, 3517.25),
            (3, 24457, 3182.07), (4, 15204, 2878.59), (5, 12819, 2535.84),
            (6, 10625, 2214.39), (7, 11734, 2011.49), (8, 11370, 1578.18),
        ]
        self.assertEqual([detector.observe(*item) for item in observations], [None] * len(observations))

    def test_boundary_is_only_a_candidate_after_sustained_audio_resumes(self):
        detector = GapDetector(6000)
        observations = [(0, 2000, 1000), (1, 2000, 1000), (2, 2000, 1000),
                        (3, 10000, 4000), (4, 10000, 4000)]
        self.assertEqual(
            [detector.observe(*item) for item in observations],
            [None, None, "quiet_candidate", None, "boundary_candidate"],
        )

    def test_missing_observations_cannot_complete_a_hold(self):
        detector = GapDetector(6000)
        self.assertIsNone(detector.observe(0, 2000, 1000))
        self.assertEqual(detector.observe(3, 2000, 1000), "insufficient_data")
        self.assertIsNone(detector.observe(4, 2000, 1000))
        self.assertEqual(detector.observe(5, 2000, 1000), "quiet_candidate")
        self.assertEqual(detector.observe(8, 10000, 4000), "insufficient_data")
        self.assertIsNone(detector.observe(9, 10000, 4000))

    def test_invalid_inputs_are_rejected(self):
        for reference in (0, -1, float("nan"), True):
            with self.subTest(reference=reference), self.assertRaises(ValueError):
                GapDetector(reference)
        detector = GapDetector(6000)
        detector.observe(1, 2000, 1000)
        for observation in ((1, 2000, 1000), (2, 500, 1000), (2, 32769, 1000), (2, 2000, float("nan"))):
            with self.subTest(observation=observation), self.assertRaises(ValueError):
                detector.observe(*observation)


class ShadowGapMonitorTests(unittest.TestCase):
    def test_disabled_or_failed_diagnostics_do_not_propagate(self):
        messages = []
        self.assertIsNone(run_shadow_diagnostic(None, "observe", messages.append, 0, 0, 0))
        self.assertEqual(messages, [])

        class BrokenMonitor:
            def observe(self, *args):
                raise RuntimeError("test failure")

        self.assertIsNone(run_shadow_diagnostic(BrokenMonitor(), "observe", messages.append, 0, 0, 0))
        self.assertIn("disabled after diagnostic error", messages[-1])

    def test_baseline_and_candidates_are_logged_after_recognition(self):
        messages = []
        monitor = ShadowGapMonitor(messages.append)
        monitor.observe(0, 10000, 6000)
        self.assertEqual(messages, [])
        monitor.start()
        for timestamp in range(10):
            monitor.observe(timestamp, 10000, 6000)
        self.assertIn("baseline 6000.00", messages[-1])
        for observation in [(10, 3000, 1000), (11, 32767, 1000), (12, 3000, 1000),
                            (13, 10000, 4000), (14, 10000, 4000)]:
            monitor.observe(*observation)
        self.assertTrue(any("quiet candidate" in message for message in messages))
        self.assertTrue(any("possible boundary" in message for message in messages))
        self.assertEqual(monitor.boundary_at, 14)
        monitor.observe(15, 10000, 4000)
        self.assertIsNone(monitor.boundary_at)

    def test_missing_data_interrupts_candidate_and_unavailable_source_resets(self):
        messages = []
        monitor = ShadowGapMonitor(messages.append)
        monitor.start()
        for timestamp in range(10):
            monitor.observe(timestamp, 10000, 6000)
        monitor.observe(10, 2000, 1000)
        monitor.observe(11, 2000, 1000)
        monitor.observe(14, 2000, 1000)
        self.assertTrue(any("observation gap" in message for message in messages))
        self.assertFalse(any("quiet candidate" in message for message in messages))
        monitor.source_unavailable()
        count = len(messages)
        monitor.source_unavailable()
        monitor.observe(15, 10000, 6000)
        self.assertEqual(len(messages), count)
        self.assertIn("until next recognition", messages[-1])

    def test_recognition_capture_interrupts_pending_candidate(self):
        messages = []
        monitor = ShadowGapMonitor(messages.append)
        monitor.start()
        for timestamp in range(10):
            monitor.observe(timestamp, 10000, 6000)
        monitor.observe(10, 2000, 1000)
        monitor.observe(11, 2000, 1000)
        monitor.interrupt()
        monitor.observe(30, 2000, 1000)
        self.assertIn("recognition capture interrupts", messages[-1])
        self.assertFalse(any("quiet candidate" in message for message in messages))

    def test_invalid_or_zero_baseline_does_not_stop_normal_operation(self):
        messages = []
        monitor = ShadowGapMonitor(messages.append)
        monitor.start()
        for timestamp in range(10):
            monitor.observe(timestamp, 0, 0)
        self.assertIn("baseline unavailable", messages[-1])
        for timestamp in range(10, 20):
            monitor.observe(timestamp, 0, 0)
        self.assertEqual(sum("baseline unavailable" in message for message in messages), 1)
        for timestamp in range(20, 30):
            monitor.observe(timestamp, 10000, 6000)
        self.assertIn("baseline 6000.00", messages[-1])
        monitor.observe(30, 500, 1000)
        self.assertIn("invalid audio levels", messages[-1])


if __name__ == "__main__":
    unittest.main()
