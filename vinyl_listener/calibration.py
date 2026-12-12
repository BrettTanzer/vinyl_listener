"""Threshold calculation for signed 16-bit PCM calibration samples."""

import struct


def calibrated_threshold(data, previous_threshold, log):
    count = len(data) // 2
    if not count:
        raise ValueError("calibration sample has no PCM frames")
    samples = struct.unpack(f"{count}h", data[:count * 2])
    levels = sorted(abs(value) for value in samples)
    floor = levels[int(len(levels) * 0.95)]
    threshold = max(300, int(floor * 2.5))
    if threshold >= 32768:
        log(
            f"Calibration rejected: threshold {threshold} is at or above the "
            f"full-scale audio peak; keeping {previous_threshold}. "
            "Recalibrate with the needle lifted."
        )
        return previous_threshold
    log(f"✅ Calibration complete! Noise floor: {floor}. Threshold locked at: {threshold}")
    return threshold
