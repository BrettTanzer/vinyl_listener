"""Audio activity gates for the network stream."""

import math
import struct
import wave


def has_sustained_music(path, threshold):
    """Reject samples dominated by silence or a brief transient."""
    with wave.open(str(path), "rb") as sample:
        if sample.getsampwidth() != 2 or sample.getcomptype() != "NONE":
            raise ValueError("recognition sample must contain uncompressed 16-bit PCM")
        rate = sample.getframerate()
        channels = sample.getnchannels()
        frames = max(1, round(rate * 0.05))
        total = active = 0
        while True:
            data = sample.readframes(frames)
            if not data:
                break
            count = len(data) // 2
            values = struct.unpack(f"<{count}h", data)
            rms = math.sqrt(sum(value * value for value in values) / count)
            total += 1
            active += rms >= threshold * 0.25
        if not total or not channels:
            raise ValueError("recognition sample is empty")
        return active / total >= 0.4


class AudioActivity:
    START_SECONDS = 2.0
    RESET_SECONDS = 20.0

    def __init__(self):
        self.reset()

    def reset(self):
        self.active = False
        self._active_for = 0.0
        self._quiet_for = 0.0
        self._resume_pending = False

    def observe(self, rms, threshold, seconds):
        if rms >= threshold * 0.25:
            self._quiet_for = 0.0
            self._active_for += seconds
            if not self.active and self._active_for >= self.START_SECONDS:
                self.active = True
                return "start"
            if self.active and self._resume_pending and self._active_for >= self.START_SECONDS:
                self._resume_pending = False
                return "resume"
        else:
            self._active_for = 0.0
            self._quiet_for += seconds
            if self.active and self._quiet_for >= 2.0:
                self._resume_pending = True
            if self.active and self._quiet_for >= self.RESET_SECONDS:
                self.active = False
                self._resume_pending = False
                return "quiet"
        return None
