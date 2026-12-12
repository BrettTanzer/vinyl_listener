import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from audio_activity import AudioActivity, has_sustained_music


def write_sample(path, values):
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(1000)
        file.writeframes(struct.pack(f"<{len(values)}h", *values))


class AudioActivityTests(unittest.TestCase):
    def test_requires_sustained_activity_and_rearms_after_extended_quiet(self):
        detector = AudioActivity()
        self.assertIsNone(detector.observe(1000, 300, 0.1))
        self.assertIsNone(detector.observe(0, 300, 0.1))
        self.assertIsNone(detector.observe(1000, 300, 1.0))
        self.assertEqual(detector.observe(1000, 300, 1.0), "start")
        self.assertIsNone(detector.observe(0, 300, 2.0))
        self.assertIsNone(detector.observe(1000, 300, 0.1))
        self.assertEqual(detector.observe(0, 300, 20.0), "quiet")
        self.assertEqual(detector.observe(1000, 300, 2.0), "start")

    def test_short_gap_rearms_only_after_music_returns(self):
        detector = AudioActivity()
        self.assertEqual(detector.observe(500, 300, 2), "start")
        self.assertIsNone(detector.observe(0, 300, 2))
        self.assertIsNone(detector.observe(500, 300, 1))
        self.assertEqual(detector.observe(500, 300, 1), "resume")
        self.assertIsNone(detector.observe(500, 300, 1))

    def test_rejects_transient_and_accepts_sustained_sample(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.wav"
            write_sample(path, [10000] * 50 + [0] * 950)
            self.assertFalse(has_sustained_music(path, 300))
            write_sample(path, [500] * 500 + [0] * 500)
            self.assertTrue(has_sustained_music(path, 300))


if __name__ == "__main__":
    unittest.main()
