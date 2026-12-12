"""Conservative periodic-click evidence; a candidate is not confirmed runout."""

from array import array
from collections import deque
from statistics import median
import sys


class RunoutClicks:
    WINDOW_SECONDS = 10
    STEP_SECONDS = 0.02

    def __init__(self, sample_rate, channels):
        self._samples_per_step = round(sample_rate * self.STEP_SECONDS) * channels
        self._pending = array("h")
        self._levels = deque(maxlen=round(self.WINDOW_SECONDS / self.STEP_SECONDS))

    def reset(self):
        self._pending = array("h")
        self._levels.clear()

    def feed(self, pcm):
        if len(pcm) % 2:
            raise ValueError("PCM data must contain whole 16-bit samples")
        samples = array("h")
        samples.frombytes(pcm)
        if sys.byteorder != "little":
            samples.byteswap()
        self._pending.extend(samples)
        count = len(self._pending) // self._samples_per_step
        for i in range(count):
            block = self._pending[i * self._samples_per_step:(i + 1) * self._samples_per_step]
            self._levels.append(max(abs(value) for value in block))
        del self._pending[:count * self._samples_per_step]

    def candidate(self):
        if len(self._levels) < self._levels.maxlen:
            return False
        levels = list(self._levels)
        threshold = max(10, median(levels) * 3)
        events = [
            index for index, value in enumerate(levels)
            if value > threshold and (index == 0 or levels[index - 1] <= threshold)
        ]
        if len(events) < 4 or len(events) > 18:
            return False
        event_set = set(events)

        def longest(interval):
            best = 0
            for start in events:
                count, current = 1, start
                while True:
                    following = next(
                        (current + interval + delta for delta in (0, -1, 1, -2, 2)
                         if current + interval + delta in event_set),
                        None,
                    )
                    if following is None:
                        break
                    current, count = following, count + 1
                best = max(best, count)
            return best

        for lag in range(85, 96):
            count = longest(lag)
            if count < 4 or len(events) > count * 3:
                continue
            if any(longest(round(lag / divisor)) >= count + 2 for divisor in (2, 3, 4)):
                continue
            return True
        return False
