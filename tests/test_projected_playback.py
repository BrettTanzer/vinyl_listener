import copy
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from projected_playback import create_projection


def credit(name):
    return {"role": "primary", "credited_name": None, "artist": {"canonical_name": name}}


def record():
    def track(track_id, title, position, duration):
        return {
            "track_id": track_id, "title": title, "position": position,
            "artists": [], "catalog_duration_ms": duration,
        }

    return {
        "copy": {"vinyl_id": "VINYL-0002"},
        "album": {"artists": [credit("Bette Midler")]},
        "discs": [{"disc_number": 1, "sides": [
            {"side_label": "A", "tracks": [
                track("a2", "Chapel of Love", 2, 30000),
                track("a1", "Do You Want to Dance?", 1, 176000),
                track("a3", "Next Song", 3, 40000),
            ]},
            {"side_label": "B", "tracks": [track("b1", "Other Side", 1, 60000)]},
        ]}],
    }


def recognition():
    return {
        "source": "Shazam", "title": "Do You Want to Dance?",
        "artist": "Bette Midler", "shazam_offset_seconds": 7.97,
    }


def projection(selected=None, result=None, now=1013):
    selected = record() if selected is None else selected
    result = recognition() if result is None else result
    return create_projection("selected", selected, result, 1000, 1012, now, 4)


class ProjectedPlaybackTests(unittest.TestCase):
    def test_sample_start_anchor_projects_without_audio_boundary(self):
        selected = record()
        state, reason = projection(selected)
        self.assertIsNone(reason)
        self.assertEqual(state.advance("selected", selected, 4, 1168.02), (None, None))
        event, reason = state.advance("selected", selected, 4, 1168.04)
        self.assertIsNone(reason)
        self.assertEqual((event.track_id, event.title, event.artist), ("a2", "Chapel of Love", "Bette Midler"))
        self.assertAlmostEqual(event.starts_at, 1168.03)
        self.assertEqual(event.duration_ms, 30000)
        self.assertEqual(
            state.timing_at(1168.04),
            {
                "track_duration_ms": 30000,
                "track_position_ms": 10,
                "track_duration_source": "catalog",
            },
        )
        self.assertEqual(state.advance("selected", selected, 4, 1175), (None, None))
        event, _ = state.advance("selected", selected, 4, 1198.04)
        self.assertEqual(event.title, "Next Song")

    def test_never_moves_to_next_side_or_claims_runout(self):
        selected = record()
        state, _ = projection(selected)
        event, reason = state.advance("selected", selected, 4, 1244.04)
        self.assertIsNone(event)
        self.assertIn("runout is not confirmed", reason)
        self.assertEqual(state.advance("selected", selected, 4, 1300), (None, None))

    def test_sample_start_with_recorded_offset_and_duration(self):
        selected = record()
        selected["discs"][0]["sides"][0]["tracks"][1]["catalog_duration_ms"] = 221000
        result = {**recognition(), "shazam_offset_seconds": 113.587}
        state, reason = create_projection("selected", selected, result, 0, 12, 15, 4)
        self.assertIsNone(reason)
        self.assertEqual(state.advance("selected", selected, 4, 107.412), (None, None))
        event, reason = state.advance("selected", selected, 4, 107.414)
        self.assertIsNone(reason)
        self.assertAlmostEqual(event.starts_at, 107.413)

    def test_missing_offset_optimistically_anchors_at_sample_start(self):
        selected = record()
        result = recognition()
        result.pop("shazam_offset_seconds")

        state, reason = projection(selected, result)

        self.assertIsNone(reason)
        self.assertEqual(state.advance("selected", selected, 4, 1175.99), (None, None))
        event, reason = state.advance("selected", selected, 4, 1176.02)
        self.assertIsNone(reason)
        self.assertEqual(event.title, "Chapel of Love")

    def test_unusable_provider_offset_falls_back_to_catalog_duration(self):
        selected = record()
        result = {
            **recognition(),
            "shazam_offset_seconds": 10**20,
        }

        state, reason = create_projection(
            "selected", selected, result, 1000, 1012, 1030, 4
        )

        self.assertIsNone(reason)
        self.assertIsNotNone(state)
        self.assertEqual(state.timing_at(1030)["track_duration_ms"], 176000)
        self.assertFalse(state.runout_timing_trusted)

    def test_completed_physical_boundary_advances_without_timing_gate(self):
        selected = record()
        state, reason = projection(selected)
        self.assertIsNone(reason)

        event, reason = state.advance(
            "selected", selected, 4, 1060, force_boundary=True
        )

        self.assertIsNone(reason)
        self.assertEqual(event.title, "Chapel of Love")
        self.assertEqual(event.starts_at, 1060)

    def test_provider_session_ordinal_anchors_a_probable_duplicate(self):
        selected = record()
        selected["discs"][0]["sides"][0]["tracks"].append({
            "track_id": "a4",
            "title": "Friends",
            "position": 4,
            "artists": [],
            "catalog_duration_ms": 200000,
        })
        selected["discs"][0]["sides"][0]["tracks"].append({
            "track_id": "a6",
            "title": "Friends",
            "position": 6,
            "artists": [],
            "catalog_duration_ms": 180000,
        })
        result = {
            "source": "Shazam",
            "title": "Friends (Session 1)",
            "artist": "Bette Midler",
            "shazam_offset_seconds": 30,
        }

        state, reason = create_projection(
            "selected", selected, result, 1000, 1012, 1030, 4
        )

        self.assertIsNone(reason)
        event, reason = state.advance("selected", selected, 4, 1170.01)
        self.assertIsNone(reason)
        self.assertEqual(event.track_id, "a6")

    def test_unqualified_duplicate_does_not_anchor_physical_timing(self):
        selected = record()
        selected["discs"][0]["sides"][0]["tracks"].append({
            "track_id": "a4",
            "title": "Friends",
            "position": 4,
            "artists": [],
            "catalog_duration_ms": 200000,
        })
        selected["discs"][0]["sides"][0]["tracks"].append({
            "track_id": "a6",
            "title": "Friends",
            "position": 6,
            "artists": [],
            "catalog_duration_ms": 180000,
        })
        result = {
            "source": "Shazam",
            "title": "Friends",
            "artist": "Bette Midler",
            "shazam_offset_seconds": 30,
        }

        state, reason = create_projection(
            "selected", selected, result, 1000, 1012, 1030, 4
        )

        self.assertIsNone(state)
        self.assertIn("ambiguous", reason)

    def test_small_negative_offset_assumes_start_of_sample(self):
        selected = record()
        result = {**recognition(), "shazam_offset_seconds": -4.27}
        state, reason = projection(selected, result)
        self.assertIsNone(reason)
        self.assertEqual(result["shazam_offset_seconds"], -4.27)
        self.assertEqual(state.advance("selected", selected, 4, 1175.99), (None, None))
        event, reason = state.advance("selected", selected, 4, 1176)
        self.assertIsNone(reason)
        self.assertEqual(event.title, "Chapel of Love")

    def test_recognition_after_projected_track_end_is_not_used(self):
        state, reason = projection(now=1168.04)
        self.assertIsNone(state)
        self.assertIn("after the projected track end", reason)

    def test_missing_later_duration_stops_after_projecting_known_track(self):
        selected = record()
        selected["discs"][0]["sides"][0]["tracks"][0]["catalog_duration_ms"] = None
        state, _ = projection(selected)
        event, reason = state.advance("selected", selected, 4, 1174.04)
        self.assertEqual(event.title, "Chapel of Love")
        self.assertIn("duration is missing", reason)
        self.assertEqual(state.advance("selected", selected, 4, 2000), (None, None))

    def test_selection_or_source_change_stops_projection(self):
        selected = record()
        changed = copy.deepcopy(selected)
        changed["copy"]["vinyl_id"] = "VINYL-0003"
        for status, value, generation in (
            ("selected", changed, 4), ("unavailable", None, 4), ("selected", selected, 5)
        ):
            with self.subTest(status=status, generation=generation):
                state, _ = projection(selected)
                event, reason = state.advance(status, value, generation, 1175)
                self.assertIsNone(event)
                self.assertTrue(reason)

    def test_invalid_or_unusable_anchor_and_ambiguous_order_are_rejected(self):
        selected = record()
        for result, now in (
            ({**recognition(), "shazam_offset_seconds": -12.01}, 1013),
            ({**recognition(), "shazam_offset_seconds": "unknown"}, 1013),
            (recognition(), 1200),
        ):
            with self.subTest(result=result, now=now):
                state, reason = projection(selected, result, now)
                self.assertIsNone(state)
                self.assertTrue(reason)
        state, reason = create_projection(
            "selected", selected, {**recognition(), "shazam_offset_seconds": -1},
            1000, 999, 1013, 4,
        )
        self.assertIsNone(state)
        self.assertTrue(reason)
        selected["discs"][0]["sides"][0]["tracks"][0]["position"] = 1
        state, reason = projection(selected)
        self.assertIsNone(state)
        self.assertIn("ambiguous", reason)

    def test_projected_track_uses_its_own_primary_artist(self):
        selected = record()
        selected["discs"][0]["sides"][0]["tracks"][0]["artists"] = [credit("Guest")]
        state, _ = projection(selected)
        event, _ = state.advance("selected", selected, 4, 1174.04)
        self.assertEqual(event.artist, "Guest")

    def test_unresolved_projected_artist_does_not_invent_metadata(self):
        selected = record()
        selected["discs"][0]["sides"][0]["tracks"][0]["artists"] = [credit("A"), credit("B")]
        state, _ = projection(selected)
        event, reason = state.advance("selected", selected, 4, 1174.04)
        self.assertIsNone(event)
        self.assertIn("artist is unresolved", reason)


if __name__ == "__main__":
    unittest.main()
