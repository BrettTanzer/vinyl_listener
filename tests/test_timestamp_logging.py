import logging
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path


APP_DIR = Path(__file__).resolve().parents[1] / "vinyl_listener"
sys.path.insert(0, str(APP_DIR))
from timestamp_logging import TimestampFormatter


class TimestampLoggingTests(unittest.TestCase):
    def test_multiline_message_and_exception_have_timestamp_on_every_line(self):
        try:
            raise ValueError("problem")
        except ValueError:
            record = logging.LogRecord(
                "vinyl_listener", logging.ERROR, __file__, 1,
                "first\nsecond", (), sys.exc_info()
            )

        lines = TimestampFormatter().format(record).splitlines()
        pattern = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2} "
        self.assertTrue(all(re.match(pattern, line) for line in lines), lines)
        self.assertTrue(lines[0].endswith("first"))
        self.assertTrue(lines[1].endswith("second"))
        self.assertTrue(lines[-1].endswith("ValueError: problem"))
        self.assertEqual(len({line[:25] for line in lines}), 1)

    def test_application_logs_and_library_warnings_use_timestamped_output(self):
        script = (
            "import logging, warnings\n"
            "from timestamp_logging import configure_logging\n"
            "log = configure_logging()\n"
            "log('startup')\n"
            "logging.getLogger('aiohttp').warning('client not closed')\n"
            "warnings.warn('test warning')\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script], cwd=APP_DIR,
            capture_output=True, text=True, check=True,
            env={**os.environ, "PYTHONUTF8": "1"},
        )
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 3)
        for line in lines:
            self.assertRegex(line, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2} ")
        self.assertTrue(lines[0].endswith("startup"))
        self.assertTrue(lines[1].endswith("client not closed"))
        self.assertIn("test warning", lines[2])
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
