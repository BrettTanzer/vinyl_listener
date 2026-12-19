import copy
import struct
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from focused_playback import FocusedPlayback
from test_projected_playback import record, recognition


def pcm(value, seconds=1, rate=1000):
    return struct.pack(f"<{rate * seconds}h", *([value] * (rate * seconds)))


class FocusedPlaybackTests(unittest.TestCase):
    def setUp(self):
        self.tracker = FocusedPlayback(1000, 1)
        self.selection = ("selected", record())

    def observe(self, data, now, selection=None, generation=1):
        return self.tracker.observe(data, now, generation, selection or self.selection, 300)

    def start(self):
        self.assertEqual(self.observe(pcm(500), 1), [])
        self.assertEqual(self.observe(pcm(500), 2), [("recognize", 1)])

    def test_recognition_projects_without_a_gap_or_another_request(self):
        self.start()
        accepted, reason = self.tracker.complete(
            1, 1, self.selection, recognition(), 2, 14, 15
        )
        self.assertTrue(accepted)
        self.assertIsNone(reason)
        self.assertEqual(self.observe(pcm(500), 160), [])
        events = self.observe(pcm(500), 171)
        self.assertEqual(events[0][0], "projected")
        self.assertEqual(events[0][1].title, "Chapel of Love")

    def test_result_after_quiet_or_selection_change_is_discarded(self):
        self.start()
        self.observe(pcm(0, 20), 22)
        accepted, reason = self.tracker.complete(1, 1, self.selection, recognition(), 2, 14, 23)
        self.assertFalse(accepted)
        self.assertIn("audio changed", reason)

        self.start_again()
        other = copy.deepcopy(self.selection)
        other[1]["copy"]["vinyl_id"] = "VINYL-0003"
        self.observe(pcm(500), 25, selection=other)
        accepted, reason = self.tracker.complete(3, 1, self.selection, recognition(), 24, 25, 26)
        self.assertFalse(accepted)

    def test_completed_recognition_adopts_resolved_catalog_selection(self):
        self.start()
        resolved = copy.deepcopy(self.selection)
        resolved[1]["copy"]["vinyl_id"] = "VINYL-0003"

        accepted, _ = self.tracker.complete(
            1,
            1,
            self.selection,
            recognition(),
            2,
            14,
            15,
            resolved,
        )

        self.assertTrue(accepted)
        self.assertEqual(self.tracker.selection, resolved)
        self.assertEqual(self.observe(pcm(500), 16, selection=resolved), [])

    def start_again(self):
        self.assertEqual(self.observe(pcm(500, 2), 24), [("recognize", 3)])

    def test_stream_reconnect_cancels_an_outstanding_result(self):
        self.start()
        events = self.observe(pcm(500), 3, generation=2)
        self.assertIn(("reset", "audio stream changed"), events)
        accepted, _ = self.tracker.complete(1, 1, self.selection, recognition(), 2, 3, 4)
        self.assertFalse(accepted)

    def test_result_arriving_after_audio_goes_quiet_is_discarded(self):
        self.start()
        self.observe(pcm(0, 3), 5)
        accepted, reason = self.tracker.complete(1, 1, self.selection, recognition(), 2, 4, 5)
        self.assertFalse(accepted)
        self.assertIn("audio changed", reason)

    def test_quiet_then_resumption_away_from_expected_transition_reidentifies(self):
        self.start()
        self.tracker.complete(1, 1, self.selection, recognition(), 2, 14, 15)
        self.observe(pcm(0, 3), 30)
        self.assertEqual(self.observe(pcm(500, 2), 32), [("recognize", 2)])

    def test_gap_near_expected_transition_keeps_projection(self):
        self.start()
        self.tracker.complete(1, 1, self.selection, recognition(), 2, 14, 15)
        self.observe(pcm(0, 3), 165)
        events = self.observe(pcm(500, 2), 167)
        self.assertFalse(any(event[0] == "recognize" for event in events))
        self.assertIsNotNone(self.tracker.projection)

    def test_sustained_gap_reconciles_to_next_track_before_unreliable_projection_end(self):
        self.start()
        self.tracker.complete(1, 1, self.selection, recognition(), 2, 14, 15)
        self.observe(pcm(0, 11), 153)
        events = self.observe(pcm(500, 2), 155)
        projected = [event for event in events if event[0] == "projected"]
        self.assertEqual(len(projected), 1)
        self.assertEqual(projected[0][1].title, "Chapel of Love")
        self.assertFalse(any(event[0] == "recognize" for event in events))

    def test_projection_does_not_advance_again_during_physical_gap(self):
        self.start()
        self.tracker.complete(1, 1, self.selection, recognition(), 2, 14, 15)

        events = self.observe(pcm(0, 6), 171)
        self.assertFalse(any(event[0] == "projected" for event in events))

        events = self.observe(pcm(500, 2), 173)
        projected = [event for event in events if event[0] == "projected"]
        self.assertEqual(len(projected), 1)
        self.assertEqual(projected[0][1].title, "Chapel of Love")

    def test_short_gap_does_not_reconcile_and_forgets_gap_after_resume(self):
        self.start()
        self.tracker.complete(1, 1, self.selection, recognition(), 2, 14, 15)
        self.observe(pcm(0, 4), 126)
        events = self.observe(pcm(500, 2), 128)
        self.assertFalse(any(event[0] == "projected" for event in events))
        self.assertTrue(any(event[0] == "recognize" for event in events))
        self.assertEqual(self.tracker.resume_gap_seconds, 0)

    def test_display_quiet_interval_reconciles_when_relative_quiet_is_shorter(self):
        self.start()
        self.tracker.complete(1, 1, self.selection, recognition(), 2, 14, 15)
        # The recognized fixture track is 176 seconds; this is 20 seconds before its
        # projected end, with the completed quiet interval retained.
        self.tracker.baseline = 10000
        self.observe(pcm(400, 6), 162)
        events = self.observe(pcm(5000, 2), 164)
        projected = [event for event in events if event[0] == "projected"]
        self.assertEqual(len(projected), 1)
        self.assertEqual(projected[0][1].title, "Chapel of Love")

    def test_display_quiet_holds_five_seconds_without_resetting_position(self):
        self.assertEqual(self.tracker.source_state, "listening")
        self.start()
        self.tracker.complete(1, 1, self.selection, recognition(), 2, 14, 15)
        self.assertEqual(self.tracker.source_state, "music")
        self.observe(pcm(0, 4), 19)
        self.assertEqual(self.tracker.source_state, "music")
        self.observe(pcm(0), 20)
        self.assertEqual(self.tracker.source_state, "quiet")
        self.assertIsNotNone(self.tracker.projection)
        self.observe(pcm(500), 21)
        self.assertEqual(self.tracker.source_state, "quiet")
        self.observe(pcm(0), 22)
        self.assertEqual(self.tracker.source_state, "quiet")
        self.observe(pcm(500, 2), 24)
        self.assertEqual(self.tracker.source_state, "music")
        self.tracker.reset()
        self.assertEqual(self.tracker.source_state, "listening")

    def test_display_quiet_also_uses_relative_music_level(self):
        self.start()
        self.observe(pcm(100, 5), 7)
        self.assertTrue(self.tracker.activity.active)
        self.assertEqual(self.tracker.source_state, "quiet")
        self.observe(pcm(500), 8)
        self.assertEqual(self.tracker.source_state, "quiet")
        self.observe(pcm(500), 9)
        self.assertEqual(self.tracker.source_state, "music")

    def test_extended_quiet_returns_to_listening_only_after_position_reset(self):
        self.start()
        self.tracker.complete(1, 1, self.selection, recognition(), 2, 14, 15)
        self.observe(pcm(0, 19), 34)
        self.assertEqual(self.tracker.source_state, "quiet")
        self.assertIsNotNone(self.tracker.projection)
        events = self.observe(pcm(0), 35)
        self.assertIn(("reset", "extended quiet; needle position is unknown"), events)
        self.assertEqual(self.tracker.source_state, "listening")
        self.assertIsNone(self.tracker.projection)

    def test_periodic_clicks_are_only_a_candidate_near_end(self):
        self.selection[1]["discs"][0]["sides"][0]["tracks"] = [
            {"track_id": "a1", "position": 1, "title": "Do You Want to Dance?",
             "artists": [], "catalog_duration_ms": 30000},
        ]
        self.start()
        result = {**recognition(), "shazam_offset_seconds": 20}
        accepted, reason = self.tracker.complete(1, 1, self.selection, result, 2, 3, 4)
        self.assertTrue(accepted)
        self.assertIsNone(reason)
        events = []
        for second in range(3, 17):
            samples = [1] * 1000
            for click in (3.3, 5.1, 6.9, 8.7, 10.5, 12.3, 14.1, 15.9):
                if second <= click < second + 1:
                    samples[round((click - second) * 1000)] = 5000
            events.extend(self.observe(struct.pack("<1000h", *samples), second))
        self.assertEqual(sum(event[0] == "runout_candidate" for event in events), 1)
        period = next(value for kind, value in events if kind == "runout_candidate")
        self.assertAlmostEqual(period, 1.8, delta=0.02)
        self.assertTrue(any(event[0] == "projection_stopped" for event in events))
        self.assertEqual(self.tracker.source_state, "runout")
        self.observe(pcm(0, 20), 37)
        self.assertEqual(self.tracker.source_state, "runout")
        self.observe(pcm(500, 2), 39)
        self.assertEqual(self.tracker.source_state, "music")
        self.assertFalse(self.tracker.reported_runout)

    def test_fallback_projection_cannot_claim_runout(self):
        self.start()
        self.tracker.projection = type(
            "UntrustedProjection",
            (),
            {
                "runout_timing_trusted": False,
                "near_side_end": lambda self, now: True,
                "has_next_track": lambda self: False,
                "advance": lambda self, *args, **kwargs: (None, None),
            },
        )()
        self.tracker.quiet_for = 0.0
        self.tracker.clicks.candidate = lambda: True
        self.tracker.clicks.period_seconds = 1.8

        events = self.observe(pcm(100), 20)

        self.assertNotIn("runout_candidate", [kind for kind, _ in events])
        self.assertNotEqual(self.tracker.source_state, "runout")

    def test_faint_periodic_clicks_can_confirm_runout_without_two_quiet_seconds(self):
        self.selection[1]["discs"][0]["sides"][0]["tracks"] = [
            {"track_id": "a1", "position": 1, "title": "Do You Want to Dance?",
             "artists": [], "catalog_duration_ms": 30000},
        ]
        self.start()
        self.tracker.complete(
            1,
            1,
            self.selection,
            {**recognition(), "shazam_offset_seconds": 20},
            2,
            3,
            4,
        )
        events = []
        for step in range(30, 170):
            now = step / 10
            samples = [100] * 100
            if any(
                now <= click < now + 0.1
                for click in (3.3, 5.1, 6.9, 8.7, 10.5, 12.3, 14.1, 15.9)
            ):
                samples[:60] = [5000] * 60
            events.extend(
                self.observe(struct.pack("<100h", *samples), now)
            )
        self.assertLess(max(0, self.tracker.quiet_for), 2)
        self.assertEqual(
            sum(event[0] == "runout_candidate" for event in events),
            1,
        )
        self.assertEqual(self.tracker.source_state, "runout")

    def test_periodic_clicks_are_a_candidate_without_ambiguous_projection(self):
        self.start()
        self.tracker.projection = None
        self.tracker.quiet_for = 2.0
        candidates = iter((True, True, True))
        self.tracker.clicks.candidate = lambda: next(candidates, False)
        self.tracker.clicks.period_seconds = 1.8
        events = []
        for second in range(17, 20):
            events.extend(self.observe(pcm(100), second))
        self.assertEqual(
            sum(event[0] == "runout_candidate" for event in events),
            1,
        )
        self.assertEqual(self.tracker.source_state, "runout")


if __name__ == "__main__":
    unittest.main()
