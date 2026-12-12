"""Experimental, diagnostic-only gap detection."""

import math
from numbers import Real
from statistics import median


def run_shadow_diagnostic(monitor, action, log, *args):
    if monitor is None:
        return None
    try:
        getattr(monitor, action)(*args)
    except Exception as error:
        log(f"Gap shadow: disabled after diagnostic error: {error}")
        return None
    return monitor


class GapDetector:
    QUIET_RATIO = 0.30
    RESUME_RATIO = 0.45
    QUIET_HOLD_SECONDS = 2.0
    RESUME_HOLD_SECONDS = 1.0
    MAX_SAMPLE_GAP_SECONDS = 1.5

    def __init__(self, music_rms):
        if not self._valid_level(music_rms) or music_rms == 0:
            raise ValueError("music_rms must be a positive finite PCM level")
        self.music_rms = music_rms
        self._last_time = None
        self._reset()

    @staticmethod
    def _valid_level(value):
        return (
            isinstance(value, Real)
            and not isinstance(value, bool)
            and math.isfinite(value)
            and 0 <= value <= 32768
        )

    def _reset(self):
        self._quiet_start = None
        self._resume_start = None
        self._quiet = False

    def interrupt(self):
        self._reset()
        self._last_time = None

    def observe(self, timestamp, peak, rms):
        if not isinstance(timestamp, Real) or isinstance(timestamp, bool) or not math.isfinite(timestamp):
            raise ValueError("timestamp must be finite")
        if not self._valid_level(peak) or not self._valid_level(rms) or rms > peak:
            raise ValueError("peak and rms must be valid PCM levels with rms <= peak")
        if self._last_time is not None and timestamp <= self._last_time:
            raise ValueError("timestamps must increase")

        gap = self._last_time is not None and timestamp - self._last_time > self.MAX_SAMPLE_GAP_SECONDS
        if gap:
            self._reset()
        self._last_time = timestamp
        quiet_level = self.music_rms * self.QUIET_RATIO
        resume_level = self.music_rms * self.RESUME_RATIO

        if not self._quiet:
            if self._quiet_start is None:
                if rms <= quiet_level:
                    self._quiet_start = timestamp
            elif rms >= resume_level:
                self._quiet_start = None
            elif timestamp - self._quiet_start >= self.QUIET_HOLD_SECONDS:
                self._quiet = True
                return "quiet_candidate"
        elif rms >= resume_level:
            if self._resume_start is None:
                self._resume_start = timestamp
            elif timestamp - self._resume_start >= self.RESUME_HOLD_SECONDS:
                self._reset()
                return "boundary_candidate"
        else:
            self._resume_start = None
        return "insufficient_data" if gap else None


class ShadowGapMonitor:
    BASELINE_SAMPLES = 10
    SAMPLE_INTERVAL_SECONDS = 1.0

    def __init__(self, log):
        self._log = log
        self.reset()

    def reset(self):
        self._active = False
        self.boundary_at = None
        self._baseline = []
        self._detector = None
        self._last_sample = None
        self._baseline_error_reported = False

    def start(self):
        self.reset()
        self._active = True
        self._log("Gap shadow: collecting a provisional music RMS baseline after recognition.")

    def source_unavailable(self):
        if self._active:
            self._log("Gap shadow: audio unavailable; diagnostic reset until next recognition.")
            self.reset()

    def interrupt(self):
        if not self._active:
            return
        self.boundary_at = None
        self._log("Gap shadow: recognition capture interrupts observations and pending candidates.")
        if self._detector is None:
            self._baseline.clear()
        else:
            self._detector.interrupt()
        self._last_sample = None

    def observe(self, timestamp, peak, rms):
        self.boundary_at = None
        if not self._active:
            return
        if self._last_sample is not None and timestamp - self._last_sample < self.SAMPLE_INTERVAL_SECONDS:
            return
        if self._last_sample is not None and timestamp - self._last_sample > GapDetector.MAX_SAMPLE_GAP_SECONDS:
            if self._detector is None:
                self._baseline.clear()
            self._log("Gap shadow: observation gap; any pending candidate is interrupted.")
        self._last_sample = timestamp
        if not GapDetector._valid_level(peak) or not GapDetector._valid_level(rms) or rms > peak:
            self._log("Gap shadow: invalid audio levels; diagnostic reset.")
            self.reset()
            return
        if self._detector is None:
            self._baseline.append(rms)
            if len(self._baseline) < self.BASELINE_SAMPLES:
                return
            music_rms = median(self._baseline)
            self._baseline.clear()
            if music_rms <= 0:
                if not self._baseline_error_reported:
                    self._log("Gap shadow: baseline unavailable; waiting for usable audio levels.")
                    self._baseline_error_reported = True
                return
            self._detector = GapDetector(music_rms)
            self._log(f"Gap shadow: provisional music RMS baseline {music_rms:.2f}; diagnostic only.")
            return
        event = self._detector.observe(timestamp, peak, rms)
        if event == "quiet_candidate":
            self._log(f"Gap shadow: quiet candidate; rms={rms:.2f} peak={peak}.")
        elif event == "boundary_candidate":
            self.boundary_at = timestamp
            self._log(f"Gap shadow: possible boundary after quiet; rms={rms:.2f} peak={peak}.")
