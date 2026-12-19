import copy
import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from catalog_match import log_catalog_match, match_catalog_track, recognition_payload


def credit(name, role="primary", credited_name=None):
    return {"role": role, "credited_name": credited_name, "artist": {"canonical_name": name}}


def track(track_id, title, position, artists=None):
    return {"track_id": track_id, "title": title, "position": position, "artists": artists or []}


def record():
    return {
        "album": {"artists": [credit("Nirvana")]},
        "discs": [
            {"disc_number": 1, "sides": [
                {"side_label": "A", "tracks": [
                    track("a1", "Blew", 1, [credit("Kurt Cobain", "Written-By")]),
                    track("a2", "Floyd The Barber", 2),
                ]},
            ]},
        ],
    }


class Monitor:
    def __init__(self, status, selected):
        self.status = status
        self.selected = selected

    def snapshot(self):
        return self.status, self.selected


class CatalogMatchTests(unittest.TestCase):
    def test_article_and_mix_qualifier_resolve_album_but_keep_tracks_ambiguous(self):
        selected = record()
        selected["album"]["artists"][0]["credited_name"] = "Sugarhill Gang"
        selected["album"]["artists"][0]["artist"]["canonical_name"] = "Sugarhill Gang"
        selected["discs"][0]["sides"][0]["tracks"] = [
            track("long", "Rapper's Delight (Long Version)", 1),
            track("short", "Rapper's Delight (Short Version)", 2),
        ]

        self.assertEqual(
            match_catalog_track(
                selected,
                "Rapper's Delight (4SM Mix)",
                "The Sugarhill Gang",
            ),
            ("ambiguous", None),
        )
        payload = recognition_payload(
            {
                "title": "Rapper's Delight (4SM Mix)",
                "artist": "The Sugarhill Gang",
            },
            "provider-cover",
            "time",
            Monitor("selected", selected),
        )
        self.assertEqual(payload["title"], "Rapper's Delight")
        self.assertEqual(payload["artist"], "Sugarhill Gang")
        self.assertEqual(payload["catalog_match"], "ambiguous")

    def test_recognition_snapshot_records_time_and_possible_catalog_match(self):
        selected = record()
        selected["copy"] = {"vinyl_id": "VINYL-0001"}
        payload = recognition_payload(
            {"title": "Blew", "artist": "Nirvana"},
            "cover", "2026-12-12T02:00:00+00:00", Monitor("selected", selected),
        )
        self.assertEqual(payload["recognized_at"], "2026-12-12T02:00:00+00:00")
        self.assertEqual(payload["catalog_status"], "selected")
        self.assertEqual(payload["catalog_match"], "possible")
        self.assertEqual(payload["catalog_copy_id"], "VINYL-0001")
        self.assertEqual(payload["album_art"], "cover")

    def test_recognition_snapshot_prefers_catalog_album_and_primary_artwork(self):
        selected = record()
        selected["copy"] = {"vinyl_id": "VINYL-0001"}
        selected["album"]["title"] = "Nevermind"
        selected["album"]["images"] = [
            {"is_primary": True, "external_url": "https://example.test/cover.jpg"}
        ]
        payload = recognition_payload(
            {"title": "Blew", "artist": "Nirvana"},
            "https://example.test/recognition.jpg",
            "2026-12-12T02:00:00+00:00",
            Monitor("selected", selected),
        )
        self.assertEqual(payload["album"], "Nevermind")
        self.assertEqual(payload["album_art"], "https://example.test/cover.jpg")
        self.assertEqual(payload["catalog_copy_id"], "VINYL-0001")

    def test_recognition_snapshot_does_not_claim_unavailable_or_conflicting_match(self):
        result = {"title": "Other", "artist": "Nirvana"}
        selected = record()
        selected["copy"] = {"vinyl_id": "VINYL-0001"}
        conflicting = recognition_payload(result, "", "time", Monitor("selected", selected))
        self.assertEqual(conflicting["catalog_match"], "unresolved")
        for monitor, status in [(None, "disabled"), (Monitor("unavailable", None), "unavailable"),
                                (Monitor("empty", None), "empty")]:
            with self.subTest(status=status):
                payload = recognition_payload(result, "", "time", monitor)
                self.assertEqual(payload["catalog_status"], status)
                self.assertEqual(payload["catalog_match"], "unavailable")
                self.assertIsNone(payload["catalog_copy_id"])

    def test_unique_match_uses_primary_artist_not_songwriter(self):
        selected = record()
        outcome, match = match_catalog_track(selected, "  BLEW ", "nirvana")
        self.assertEqual(outcome, "possible")
        self.assertEqual(match[:4], ("a1", 1, "A", 1))
        self.assertEqual(
            match_catalog_track(selected, "Blew", "Kurt Cobain")[0],
            "possible",
        )
        self.assertEqual(
            match_catalog_track(selected, "Blew", "Another Artist")[0],
            "possible",
        )

    def test_album_artist_discogs_disambiguator_matches_provider_name(self):
        selected = record()
        selected["album"]["artists"][0]["credited_name"] = "James Taylor (2)"
        selected["album"]["artists"][0]["artist"]["canonical_name"] = "James Taylor (2)"
        selected["discs"][0]["sides"][0]["tracks"] = [
            track("jt", "Looking For Love On Broadway", 3)
        ]

        outcome, match = match_catalog_track(
            selected,
            "Looking for Love On Broadway",
            "James Taylor",
        )

        self.assertEqual(outcome, "possible")
        self.assertEqual(match[0], "jt")

    def test_unique_track_title_projects_without_artist_match(self):
        selected = record()
        selected["album"]["artists"][0]["credited_name"] = "James Taylor (2)"
        selected["album"]["artists"][0]["artist"]["canonical_name"] = "James Taylor (2)"
        selected["discs"][0]["sides"][0]["tracks"] = [
            track("jt", "Looking For Love On Broadway", 3)
        ]

        outcome, match = match_catalog_track(
            selected,
            "Looking for Love On Broadway",
            "Unresolved Provider Artist",
        )

        self.assertEqual(outcome, "possible")
        self.assertEqual(match[0], "jt")

    def test_duplicate_track_titles_are_ambiguous_across_discs(self):
        selected = record()
        selected["discs"].append({
            "disc_number": 2,
            "sides": [{"side_label": "D", "tracks": [track("d5", "Blew", 5)]}],
        })
        self.assertEqual(match_catalog_track(selected, "Blew", "Nirvana"), ("ambiguous", None))

    def test_provider_session_ordinal_selects_only_the_nth_duplicate(self):
        selected = record()
        selected["discs"][0]["sides"].append({
            "side_label": "B",
            "tracks": [track("b6", "Friends", 6), track("b7", "Friends", 7)],
        })

        self.assertEqual(
            match_catalog_track(selected, "Friends", "Nirvana"),
            ("ambiguous", None),
        )
        self.assertEqual(
            match_catalog_track(selected, "Friends (Session 1)", "Nirvana")[:2],
            ("probable", ("b6", 1, "B", 6, selected["discs"][0]["sides"][1]["tracks"][0])),
        )
        self.assertEqual(
            match_catalog_track(selected, "Friends (Session 2)", "Nirvana")[:2],
            ("probable", ("b7", 1, "B", 7, selected["discs"][0]["sides"][1]["tracks"][1])),
        )
        self.assertEqual(
            match_catalog_track(selected, "Friends (Session 3)", "Nirvana"),
            ("unresolved", None),
        )

    def test_isrc_resolves_duplicate_titles_without_provider_text(self):
        selected = record()
        selected["discs"][0]["sides"].append({
            "side_label": "B",
            "tracks": [
                {
                    **track("b6", "Friends", 6),
                    "identifiers": [
                        {"identifier_type": "isrc", "value": "USAAA0000001"}
                    ],
                },
                track("b7", "Friends", 7),
            ],
        })

        outcome, match = match_catalog_track(
            selected,
            "Different Provider Title",
            "Different Provider Artist",
            "US-AAA-00-00001",
        )

        self.assertEqual(outcome, "possible")
        self.assertEqual(match[0], "b6")

    def test_track_primary_artist_overrides_album_credit(self):
        selected = record()
        selected["discs"][0]["sides"][0]["tracks"][0]["artists"].append(
            credit("Guest Performer", credited_name="Guest")
        )
        self.assertEqual(match_catalog_track(selected, "Blew", "Guest")[0], "possible")
        self.assertEqual(
            match_catalog_track(selected, "Blew", "Nirvana")[0],
            "possible",
        )

    def test_missing_or_conflicting_artist_evidence_cannot_resolve_a_duplicate(self):
        selected = record()
        selected["discs"].append({
            "disc_number": 2,
            "sides": [{"side_label": "D", "tracks": [
                track("d5", "Blew", 5, [credit("A"), credit("B")])
            ]}],
        })
        self.assertEqual(
            match_catalog_track(selected, "Blew", "Nirvana")[0],
            "possible",
        )
        selected["album"]["artists"] = []
        self.assertEqual(
            match_catalog_track(selected, "Floyd The Barber", "Nirvana")[0],
            "possible",
        )

    def test_missing_metadata_and_invalid_tracklist_are_not_matches(self):
        selected = record()
        for title, artist in [("", "Nirvana"), ("Blew", None), ("Unknown Track", "Nirvana")]:
            with self.subTest(title=title, artist=artist):
                self.assertEqual(match_catalog_track(selected, title, artist), ("unresolved", None))
        malformed = copy.deepcopy(selected)
        malformed["discs"][0]["sides"][0]["tracks"].append({"title": "other"})
        self.assertEqual(match_catalog_track(malformed, "Blew", "Nirvana"), ("invalid", None))

    def test_selected_record_logging_is_diagnostic_and_explicit(self):
        messages = []
        result = {"title": "Blew", "artist": "Nirvana"}
        log_catalog_match(Monitor("selected", record()), result, messages.append)
        self.assertIn("disc 1, side A, position 1", messages[0])
        self.assertIn("not proof", messages[0])
        self.assertIn("no duration is stored", messages[1])
        log_catalog_match(Monitor("selected", {}), result, messages.append)
        self.assertIn("invalid selected-record", messages[-1])
        log_catalog_match(Monitor("unavailable", None), result, messages.append)
        self.assertEqual(len(messages), 3)

    def test_timing_hints_preserve_source_and_do_not_estimate_position(self):
        selected = record()
        item = selected["discs"][0]["sides"][0]["tracks"][0]
        item.update({"printed_duration_ms": 180000, "catalog_duration_ms": 174500})
        messages = []
        log_catalog_match(Monitor("selected", selected), {"title": "Blew", "artist": "Nirvana"}, messages.append)
        self.assertIn("catalog duration 2:54.500", messages[-1])
        self.assertIn("position and end time are unknown", messages[-1])
        item["verified_duration_ms"] = 173000
        log_catalog_match(Monitor("selected", selected), {"title": "Blew", "artist": "Nirvana"}, messages.append)
        self.assertIn("verified duration 2:53.000", messages[-1])
        item["verified_duration_ms"] = -1
        log_catalog_match(Monitor("selected", selected), {"title": "Blew", "artist": "Nirvana"}, messages.append)
        self.assertIn("invalid duration data", messages[-1])

    def test_ambiguous_match_never_attributes_a_duration(self):
        selected = record()
        selected["discs"][0]["sides"][0]["tracks"][0]["catalog_duration_ms"] = 174000
        selected["discs"].append({
            "disc_number": 2,
            "sides": [{"side_label": "D", "tracks": [track("d5", "Blew", 5)]}],
        })
        messages = []
        log_catalog_match(Monitor("selected", selected), {"title": "Blew", "artist": "Nirvana"}, messages.append)
        self.assertEqual(len(messages), 1)
        self.assertIn("multiple tracks", messages[0])

    def test_replays_bleach_recognitions_with_the_selected_pressing(self):
        selected = {
            "album": {"artists": [credit("Nirvana")]},
            "discs": [
                {"disc_number": 1, "sides": [
                    {"side_label": "A", "tracks": [
                        track("a1", "Blew", 1),
                        track("a2", "Floyd The Barber", 2),
                        track("a3", "About A Girl", 3),
                        track("a4", "School", 4),
                        track("a5", "Love Buzz", 5),
                        track("a6", "Paper Cuts", 6),
                        {**track("a7", "Negative Creep", 7), "catalog_duration_ms": 175000},
                    ]},
                    {"side_label": "B", "tracks": [
                        track("b1", "Scoff", 1),
                        track("b2", "Swap Meet", 2),
                        track("b3", "Mr. Moustache", 3),
                        track("b4", "Sifting", 4),
                        track("b5", "Big Cheese", 5),
                        track("b6", "Downer", 6),
                    ]},
                ]},
                {"disc_number": 2, "sides": [
                    {"side_label": "C", "tracks": [
                        track("c1", "Intro", 1),
                        track("c2", "School", 2),
                        track("c3", "Floyd The Barber", 3),
                        track("c4", "Dive", 4),
                        track("c5", "Love Buzz", 5),
                        track("c6", "Spank Thru", 6),
                        track("c7", "Molly's Lips", 7),
                    ]},
                    {"side_label": "D", "tracks": [
                        track("d1", "Sappy", 1),
                        track("d2", "Scoff", 2),
                        track("d3", "About A Girl", 3),
                        track("d4", "Been A Son", 4),
                        track("d5", "Blew", 5),
                    ]},
                ]},
            ],
        }
        for title in ("Blew", "Floyd the Barber", "About a Girl", "School"):
            with self.subTest(title=title):
                messages = []
                log_catalog_match(Monitor("selected", selected), {"title": title, "artist": "Nirvana"}, messages.append)
                self.assertEqual(len(messages), 1)
                self.assertIn("multiple tracks", messages[0])
        messages = []
        log_catalog_match(
            Monitor("selected", selected),
            {"title": "Negative Creep", "artist": "Nirvana"},
            messages.append,
        )
        self.assertIn("disc 1, side A, position 7", messages[0])
        self.assertIn("catalog duration 2:55.000", messages[1])
        self.assertIn("end time are unknown", messages[1])


if __name__ == "__main__":
    unittest.main()
