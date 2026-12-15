import copy
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from timing_assist import boundary_matches, create_window
from gap_detector import ShadowGapMonitor


def selected_record():
    return {
        "copy": {"vinyl_id": "VINYL-0002"},
        "album": {"artists": [
            {"role": "primary", "artist": {"canonical_name": "Bette Midler"}},
        ]},
        "discs": [{"disc_number": 1, "sides": [{"side_label": "A", "tracks": [
            {"track_id": "a1", "position": 1, "title": "Do You Want To Dance?",
             "artists": [], "catalog_duration_ms": 176000},
            {"track_id": "a2", "position": 2, "title": "Chapel Of Love", "artists": []},
        ]}]}],
    }


def recognition():
    return {"source": "Shazam", "title": "Do You Want to Dance?",
            "artist": "Bette Midler", "shazam_offset_seconds": 7.97}


class TimingAssistTests(unittest.TestCase):
    def test_recorded_transition_requires_audio_and_falls_in_uncertain_sample_window(self):
        record = selected_record()
        window, error = create_window("selected", record, recognition(), 1000, 1012, 1013, 4)
        self.assertIsNone(error)
        self.assertTrue(boundary_matches(window, "selected", record, 4, 1182, True))
        self.assertFalse(boundary_matches(window, "selected", record, 4, 1182, False))
        self.assertFalse(boundary_matches(window, "selected", record, 4, 1150, True))
        self.assertFalse(boundary_matches(window, "selected", record, 4, 1190, True))

    def test_selection_and_source_changes_invalidate_candidate(self):
        record = selected_record()
        window, _ = create_window("selected", record, recognition(), 1000, 1012, 1013, 4)
        changed = copy.deepcopy(record)
        changed["discs"][0]["sides"][0]["tracks"][0]["catalog_duration_ms"] = 170000
        self.assertFalse(boundary_matches(window, "selected", changed, 4, 1182, True))
        self.assertFalse(boundary_matches(window, "empty", None, 4, 1182, True))
        self.assertFalse(boundary_matches(window, "selected", record, 5, 1182, True))

    def test_audio_boundary_and_timing_together_allow_recognition(self):
        record = selected_record()
        window, _ = create_window("selected", record, recognition(), 1000, 1012, 1013, 4)
        monitor = ShadowGapMonitor(lambda message: None)
        monitor.start()
        for timestamp in range(1170, 1180):
            monitor.observe(timestamp, 10000, 6000)
        for timestamp, peak, rms in [
            (1180, 3000, 1000), (1181, 3000, 1000), (1182, 3000, 1000),
            (1183, 10000, 4000), (1184, 10000, 4000),
        ]:
            monitor.observe(timestamp, peak, rms)
            matches = boundary_matches(
                window, "selected", record, 4, timestamp, monitor.boundary_at == timestamp
            )
            self.assertEqual(matches, timestamp == 1184)

    def test_missing_ambiguous_stale_or_invalid_data_cannot_arm(self):
        record = selected_record()
        result = recognition()
        cases = [
            ("empty", None, result, 1013),
            ("selected", record, {**result, "shazam_offset_seconds": None}, 1013),
            ("selected", record, {**result, "shazam_offset_seconds": -1}, 1013),
            ("selected", record, {**result, "shazam_offset_seconds": 10**400}, 1013),
            ("selected", record, {**result, "shazam_offset_seconds": 200}, 1013),
            ("selected", record, {**result, "source": "AudD"}, 1013),
            ("selected", record, result, 1200),
        ]
        missing = copy.deepcopy(record)
        missing["discs"][0]["sides"][0]["tracks"][0]["catalog_duration_ms"] = None
        cases.append(("selected", missing, result, 1013))
        duplicate = copy.deepcopy(record)
        duplicate["discs"][0]["sides"][0]["tracks"].append({
            "track_id": "a3", "position": 3, "title": "Do You Want To Dance?",
            "artists": [], "catalog_duration_ms": 176000,
        })
        cases.append(("selected", duplicate, result, 1013))
        for status, item, response, now in cases:
            with self.subTest(status=status, now=now, response=response):
                window, reason = create_window(status, item, response, 1000, 1012, now, 4)
                self.assertIsNone(window)
                self.assertTrue(reason)

    def test_provider_ordinal_can_arm_probable_duplicate_timing(self):
        record = selected_record()
        record["discs"][0]["sides"][0]["tracks"].append({
            "track_id": "a3",
            "position": 3,
            "title": "Do You Want To Dance?",
            "artists": [],
            "catalog_duration_ms": 176000,
        })
        result = {
            **recognition(),
            "title": "Do You Want To Dance? (Session 1)",
        }

        window, reason = create_window("selected", record, result, 1000, 1012, 1013, 4)

        self.assertIsNone(reason)
        self.assertIsNotNone(window)


if __name__ == "__main__":
    unittest.main()
