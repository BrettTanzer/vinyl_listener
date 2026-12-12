import sys
import threading
import time
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from recognition_worker import RecognitionWorker


class RecognitionWorkerTests(unittest.TestCase):
    def test_slow_recognition_does_not_block_and_only_one_is_running(self):
        release = threading.Event()
        entered = threading.Event()

        def recognize(value):
            entered.set()
            release.wait(2)
            return value

        worker = RecognitionWorker(recognize)
        worker.start("track")
        self.assertTrue(entered.wait(1))
        self.assertTrue(worker.running)
        self.assertIsNone(worker.poll())
        with self.assertRaises(RuntimeError):
            worker.start("other")
        release.set()
        deadline = time.monotonic() + 2
        result = None
        while result is None and time.monotonic() < deadline:
            result = worker.poll()
            time.sleep(0.001)
        self.assertEqual(result, ("track", None))
        self.assertFalse(worker.running)

    def test_failure_is_delivered_to_the_caller(self):
        def fail():
            raise ValueError("unavailable")

        worker = RecognitionWorker(fail)
        worker.start()
        deadline = time.monotonic() + 2
        result = None
        while result is None and time.monotonic() < deadline:
            result = worker.poll()
            time.sleep(0.001)
        self.assertIsInstance(result[1], ValueError)


if __name__ == "__main__":
    unittest.main()
