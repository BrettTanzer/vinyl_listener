"""Audio-led recognition and provisional same-side playback projection."""

import math
import struct
from statistics import median

from audio_activity import AudioActivity
from projected_playback import create_projection
from runout import RunoutClicks


class FocusedPlayback:
    DISPLAY_QUIET_SECONDS = 5.0

    def __init__(self, sample_rate, channels):
        self.rate = sample_rate
        self.channels = channels
        self.activity = AudioActivity()
        self.clicks = RunoutClicks(sample_rate, channels)
        self.epoch = 0
        self.projection = None
        self.selection = None
        self.generation = None
        self.baseline = None
        self.quiet_for = 0.0
        self.resume_gap_seconds = 0.0
        self.last_click_check = 0.0
        self.click_hits = 0
        self.reported_runout = False
        self.source_state = "listening"
        self.display_quiet_for = 0.0
        self.display_active_for = 0.0

    def reset(self):
        self.epoch += 1
        self.activity.reset()
        self.clicks.reset()
        self.projection = None
        self.selection = None
        self.generation = None
        self.baseline = None
        self.quiet_for = 0.0
        self.resume_gap_seconds = 0.0
        self.last_click_check = 0.0
        self.click_hits = 0
        self.reported_runout = False
        self.source_state = "listening"
        self.display_quiet_for = 0.0
        self.display_active_for = 0.0

    def complete(
        self,
        epoch,
        generation,
        selection,
        result,
        sample_start,
        sample_end,
        now,
        resolved_selection=None,
    ):
        if (epoch != self.epoch or generation != self.generation
                or not self.activity.active or self.quiet_for >= 2):
            return False, "audio changed during recognition"
        if selection != self.selection:
            return False, "Catalog selection changed during recognition"
        adopted_selection = resolved_selection or selection
        self.selection = adopted_selection
        status, record = adopted_selection
        self.projection, reason = create_projection(
            status, record, result, sample_start, sample_end, now, generation
        )
        return True, reason

    def observe(self, pcm, now, generation, selection, threshold):
        events = []
        if self.generation is not None and generation != self.generation:
            self.reset()
            events.append(("reset", "audio stream changed"))
        self.generation = generation
        if self.selection is not None and selection != self.selection:
            self.epoch += 1
            self.projection = None
            events.append(("reset", "Catalog selection changed"))
        self.selection = selection
        if not pcm:
            return events
        if len(pcm) % (2 * self.channels):
            raise ValueError("audio data contains an incomplete PCM frame")
        count = len(pcm) // 2
        values = struct.unpack(f"<{count}h", pcm)
        frame_size = max(self.channels, round(self.rate * 0.02) * self.channels)
        levels = [
            math.sqrt(sum(value * value for value in frame) / len(frame))
            for start in range(0, count, frame_size)
            for frame in (values[start:start + frame_size],)
        ]
        rms = median(levels)
        seconds = count / (self.rate * self.channels)
        quiet_threshold = max(threshold * 0.25, (self.baseline or 0) * 0.3)
        previous_display_quiet = self.display_quiet_for
        if rms < quiet_threshold:
            self.display_quiet_for += seconds
            self.resume_gap_seconds = max(
                self.resume_gap_seconds, self.display_quiet_for
            )
            self.display_active_for = 0.0
        else:
            self.display_quiet_for = 0.0
            self.display_active_for += seconds
        action = self.activity.observe(rms, threshold, seconds)
        previous_source_state = self.source_state
        if self.activity.active and self.display_active_for >= self.activity.START_SECONDS:
            self.source_state = "music"
            self.reported_runout = False
        elif self.source_state == "music" and self.display_quiet_for >= self.DISPLAY_QUIET_SECONDS:
            self.source_state = "quiet"
        if self.activity.active and self.baseline and rms >= self.baseline * 0.5:
            self.baseline = self.baseline * 0.95 + rms * 0.05
        if self.baseline and rms < self.baseline * 0.3:
            self.quiet_for += seconds
        else:
            if self.quiet_for > 0:
                self.resume_gap_seconds = max(
                    self.resume_gap_seconds,
                    self.quiet_for,
                )
            self.quiet_for = 0.0
        self.clicks.feed(pcm)

        reconciled = False
        display_resumed = (
            previous_source_state == "quiet" and self.source_state == "music"
        )
        if (
            (action == "resume" or display_resumed)
            and self.projection is not None
            and self.resume_gap_seconds >= 5
        ):
            projected, reason = self.projection.advance(
                *selection, generation, now, force_boundary=True
            )
            if projected is not None:
                events.append(("projected", projected))
                reconciled = True
            elif reason:
                events.append(("projection_stopped", reason))
            self.resume_gap_seconds = 0.0
        elif action == "resume" or display_resumed:
            self.resume_gap_seconds = 0.0

        if action == "start" or (
            action == "resume"
            and not reconciled
            and (self.projection is None or not self.projection.near_track_end(now))
        ):
            self.epoch += 1
            self.projection = None
            self.clicks.reset()
            self.baseline = rms
            self.reported_runout = False
            events.append(("recognize", self.epoch))
        elif action == "quiet":
            self.epoch += 1
            self.projection = None
            self.baseline = None
            if self.source_state != "runout":
                self.source_state = "listening"
            events.append(("reset", "extended quiet; needle position is unknown"))

        if (
            self.projection is not None
            and (
                self.display_quiet_for == 0
                or not self.projection.has_next_track()
            )
        ):
            projected, reason = self.projection.advance(*selection, generation, now)
            if projected:
                events.append(("projected", projected))
            if reason:
                events.append(("projection_stopped", reason))
                if reason != "projected side ended; runout is not confirmed":
                    self.projection = None
        projection_near_end = (
            self.projection is not None
            and self.projection.runout_timing_trusted
            and self.projection.near_side_end(now)
        )
        pattern_only_fallback = self.projection is None and self.activity.active
        runout_context = projection_near_end or (
            pattern_only_fallback and self.quiet_for >= 2
        )
        if runout_context:
            if now - self.last_click_check >= 1:
                self.last_click_check = now
                self.click_hits = self.click_hits + 1 if self.clicks.candidate() else 0
                required_hits = 2 if projection_near_end else 3
                if self.click_hits >= required_hits and not self.reported_runout:
                    self.reported_runout = True
                    self.source_state = "runout"
                    events.append(("runout_candidate", self.clicks.period_seconds))
        else:
            self.click_hits = 0
        return events
