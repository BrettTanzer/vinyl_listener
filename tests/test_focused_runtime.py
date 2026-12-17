import asyncio
import importlib.util
import json
import struct
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vinyl_listener"))
from test_projected_playback import record, recognition


def load_runtime(options=None):
    paho = types.ModuleType("paho")
    mqtt_package = types.ModuleType("paho.mqtt")
    mqtt = types.ModuleType("paho.mqtt.client")
    paho.mqtt = mqtt_package
    mqtt_package.client = mqtt
    mqtt.Client = mock.Mock(return_value=mock.Mock())
    mqtt.CallbackAPIVersion = types.SimpleNamespace(VERSION2=2)
    mqtt.MQTT_ERR_SUCCESS = 0
    requests = types.ModuleType("requests")
    requests.RequestException = Exception
    requests.get = mock.Mock(return_value=mock.Mock(json=lambda: {"state": "on"}))
    shazamio = types.ModuleType("shazamio")
    shazamio.Shazam = mock.Mock()
    modules = {
        "paho": paho, "paho.mqtt": mqtt_package, "paho.mqtt.client": mqtt,
        "requests": requests, "shazamio": shazamio, "pylast": types.ModuleType("pylast"),
    }
    spec = importlib.util.spec_from_file_location("focused_runtime_test", ROOT / "vinyl_listener" / "run.py")
    module = importlib.util.module_from_spec(spec)
    runtime_options = {"mqtt_host": "example", "audio_source_mode": "local_audio"}
    runtime_options.update(options or {})
    options = json.dumps(runtime_options)
    with mock.patch.dict(sys.modules, modules), mock.patch("builtins.open", mock.mock_open(read_data=options)), \
            mock.patch("mqtt_lifecycle.start_mqtt"):
        spec.loader.exec_module(module)
    return module


class FocusedRuntimeTests(unittest.TestCase):
    def test_focused_sample_length_is_configurable(self):
        self.assertEqual(load_runtime().FOCUSED_SAMPLE_SECONDS, 12)
        self.assertEqual(
            load_runtime({"focused_sample_seconds": 8}).FOCUSED_SAMPLE_SECONDS,
            8,
        )

    def test_debug_switch_is_discovered_and_resubscribed_on_connect(self):
        run = load_runtime()
        run.client.subscribe.return_value = (0, 1)
        run.client.publish.return_value.rc = 0
        run.handle_mqtt_connected(run.client)
        run.client.subscribe.assert_any_call(run.DEBUG_COMMAND_TOPIC)
        discovery = next(
            call for call in run.client.publish.call_args_list
            if call.args[0] == "homeassistant/switch/vinyl_listener/debug/config"
        )
        payload = json.loads(discovery.args[1])
        self.assertEqual(payload["command_topic"], run.DEBUG_COMMAND_TOPIC)
        self.assertEqual(payload["state_topic"], run.DEBUG_STATE_TOPIC)
        self.assertEqual(payload["availability_topic"], run.DEBUG_AVAILABILITY_TOPIC)
        self.assertTrue(payload["retain"])
        run.client.publish.assert_any_call(run.DEBUG_AVAILABILITY_TOPIC, "online", retain=True)

    def test_debug_switch_updates_diagnostics_and_rejects_invalid_commands(self):
        run = load_runtime()
        client = mock.Mock()
        client.publish.return_value.rc = 0
        message = types.SimpleNamespace(topic=run.DEBUG_COMMAND_TOPIC, payload=b"ON")
        with mock.patch.object(run, "log") as log:
            run.on_message(client, None, message)
            self.assertTrue(run.DEBUG_MODE)
            self.assertTrue(run.GAP_SHADOW_ENABLED)
            client.publish.assert_called_with(run.DEBUG_STATE_TOPIC, "ON", retain=True)
            message.payload = b"invalid"
            run.on_message(client, None, message)
            self.assertTrue(run.DEBUG_MODE)
            self.assertIn("Invalid debug", log.call_args_list[-1].args[0])
            message.payload = b"OFF"
            run.on_message(client, None, message)
        self.assertFalse(run.DEBUG_MODE)
        self.assertFalse(run.GAP_SHADOW_ENABLED)
        client.publish.assert_called_with(run.DEBUG_STATE_TOPIC, "OFF", retain=True)

    def test_existing_gap_setting_does_not_enable_debug_capture(self):
        run = load_runtime()
        run.DEBUG_MODE = False
        run.GAP_SHADOW_ENABLED = True
        client = mock.Mock()
        client.publish.return_value.rc = 0
        run.publish_debug_state(client)
        client.publish.assert_called_once_with(run.DEBUG_STATE_TOPIC, "ON", retain=True)
        self.assertFalse(run.DEBUG_MODE)

    def test_switching_off_during_capture_cleans_up_debug_sample(self):
        run = load_runtime()
        run.DEBUG_MODE = True

        def capture(path, **kwargs):
            self.assertEqual(path, "/share/debug_sample.wav")
            self.assertEqual(kwargs["duration"], 12)
            run.DEBUG_MODE = False
            return True

        with mock.patch.object(run, "capture_audio_sample", side_effect=capture), \
                mock.patch.object(run, "has_sustained_music", return_value=False), \
                mock.patch.object(run, "cleanup_files") as cleanup:
            run.focused_recognition(1, 2, ("empty", None), 300, 0)
        cleanup.assert_called_once_with(["/share/debug_sample.wav", None])

    def test_normal_recognition_omits_raw_json_until_debug_is_enabled(self):
        run = load_runtime()
        raw = {
            "track": {"title": "Song", "subtitle": "Artist"},
            "matches": [{"offset": 2.5}],
            "provider_details": "verbose-payload",
        }
        provider = types.SimpleNamespace(recognize=mock.AsyncMock(return_value=raw))
        with mock.patch.object(run, "log") as log:
            result = asyncio.run(run.try_shazam("sample.wav", provider))
        self.assertEqual(result["title"], "Song")
        self.assertEqual(result["shazam_offset_seconds"], 2.5)
        self.assertIsNone(result["isrc"])
        log.assert_not_called()
        run.DEBUG_MODE = True
        with mock.patch.object(run, "log") as log:
            self.assertEqual(asyncio.run(run.try_shazam("sample.wav", provider)), result)
        self.assertTrue(any("verbose-payload" in str(call) for call in log.call_args_list))

        raw["track"]["isrc"] = "USAAA0000001"
        with mock.patch.object(run, "log"):
            with_isrc = asyncio.run(run.try_shazam("sample.wav", provider))
        self.assertEqual(with_isrc["isrc"], "USAAA0000001")

    def test_network_cursor_reports_frames_once_and_rejects_reconnects(self):
        run = load_runtime()
        source = run.NetworkAudioSource.__new__(run.NetworkAudioSource)
        source._condition = threading.Condition()
        source._available = True
        source._last_data_time = time.monotonic()
        source._generation = 1
        source._base_frame = 10
        source._next_frame = 12
        source._buffer = bytearray(b"abcdefgh")
        self.assertEqual(source.read_available(None), (b"", (1, 12)))
        self.assertEqual(source.read_available((1, 10)), (b"abcdefgh", (1, 12)))
        with self.assertRaises(run.AudioSourceUnavailable):
            source.read_available((2, 10))
        with self.assertRaises(run.AudioSourceUnavailable):
            source.read_available((1, 9))

    def test_recognition_job_rejects_transient_before_provider_call(self):
        run = load_runtime()
        with mock.patch.object(run, "capture_audio_sample", return_value=True), \
                mock.patch.object(run, "has_sustained_music", return_value=False), \
                mock.patch.object(run, "identify_hybrid") as identify, \
                mock.patch.object(run, "cleanup_files"):
            result = run.focused_recognition(1, 2, ("empty", None), 300, 0)
        self.assertIsNone(result[5])
        identify.assert_not_called()

    def test_cancelled_capture_does_not_call_recognition_provider(self):
        run = load_runtime()
        cancel = threading.Event()

        def capture(*args, **kwargs):
            cancel.set()
            return True

        with mock.patch.object(run, "capture_audio_sample", side_effect=capture), \
                mock.patch.object(run, "identify_hybrid") as identify, \
                mock.patch.object(run, "cleanup_files"):
            with self.assertRaises(run.RecognitionCancelled):
                run.focused_recognition(1, 2, ("empty", None), 300, 0, cancel)
        identify.assert_not_called()

    def test_loop_publishes_recognition_then_estimated_next_track(self):
        run = load_runtime()
        selected = record()
        selected["discs"][0]["sides"][0]["tracks"][1]["catalog_duration_ms"] = 5000
        selection = ("selected", selected)

        class Source:
            SAMPLE_RATE = 100
            CHANNELS = 1

            def read_available(self, cursor):
                position = 1 if cursor is None else cursor[1] + 1
                return struct.pack("<100h", *([500] * 100)), (1, position)

        class Worker:
            instance = None

            def __init__(self, _recognize):
                type(self).instance = self
                self.running = False
                self.result = None
                self.starts = 0

            def start(self, epoch, generation, snapshot, threshold, delay, cancel_event):
                self.starts += 1
                self.running = True
                start = time.monotonic() - 0.02
                matched = {**recognition(), "shazam_offset_seconds": 4.0}
                self.result = (
                    (epoch, generation, snapshot, start, start + 0.01, matched, "",
                     "2026-12-12T12:00:00+00:00"), None
                )

            def poll(self):
                if self.result is None:
                    return None
                result, self.result = self.result, None
                self.running = False
                return result

        run.network_audio_source = Source()
        run.catalog_monitor = mock.Mock(snapshot=lambda: selection)
        run.RecognitionWorker = Worker
        run.AUTO_CALIBRATE = False
        run.SAMPLE_DELAY = 0
        stop = threading.Event()
        published = []

        def publish(payload):
            published.append(payload)
            if payload.get("metadata_kind") == "projected":
                stop.set()

        with mock.patch.object(run, "publish_now_playing", side_effect=publish), \
                mock.patch.object(run, "scrobble_track"), \
                mock.patch.dict("os.environ", {"SUPERVISOR_TOKEN": "test-token"}):
            thread = threading.Thread(target=run.focused_main_loop, args=(stop,))
            thread.start()
            self.assertTrue(stop.wait(5), "projected track was not published")
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertTrue(any(item.get("metadata_kind") == "recognized" for item in published))
        recognized = next(item for item in published if item.get("metadata_kind") == "recognized")
        self.assertIn("track_duration_ms", recognized)
        self.assertIn("track_position_ms", recognized)
        self.assertEqual(recognized["timing_kind"], "provisional")
        self.assertEqual(recognized["timing_anchor_match"], "possible")
        projected = next(item for item in published if item.get("metadata_kind") == "projected")
        self.assertEqual(projected["title"], "Chapel of Love")
        self.assertIn("projected_at", projected)
        self.assertEqual(projected["source_state"], "music")
        self.assertIn("source_updated_at", projected)
        self.assertIn("track_duration_ms", projected)
        self.assertIn("track_position_ms", projected)
        self.assertEqual(projected["timing_kind"], "provisional")
        self.assertEqual(projected["timing_anchor_match"], "possible")
        self.assertGreaterEqual(Worker.instance.starts, 2)

    def test_runout_cancels_capture_and_music_rearms_recognition(self):
        run = load_runtime()
        stop = threading.Event()
        tracker = mock.Mock(source_state="music", epoch=1)
        tracker.activity.active = True
        observations = [0]

        def observe(*args):
            observations[0] += 1
            if observations[0] == 1:
                return [("recognize", 1)]
            if observations[0] == 2:
                tracker.source_state = "runout"
                return [("runout_candidate", 1.8)]
            if observations[0] == 3:
                return [("reset", "Catalog selection changed")]
            tracker.source_state = "music"
            tracker.epoch = 2
            return [("recognize", 2)]

        tracker.observe.side_effect = observe

        class Source:
            SAMPLE_RATE = 100
            CHANNELS = 1

            def read_available(self, cursor):
                return b"", (1, 1)

        class Worker:
            def __init__(self, _recognize):
                self.running = False
                self.starts = []

            def start(self, *args):
                self.running = True
                self.starts.append(args)
                if len(self.starts) == 2:
                    stop.set()

            def poll(self):
                if self.running and self.starts[-1][-1].is_set():
                    self.running = False
                    return None, run.RecognitionCancelled()
                return None

        run.network_audio_source = Source()
        run.catalog_monitor = mock.Mock(snapshot=lambda: ("selected", {}))
        worker = Worker(None)
        with mock.patch.object(run, "FocusedPlayback", return_value=tracker), \
                mock.patch.object(run, "RecognitionWorker", return_value=worker), \
                mock.patch.object(run, "publish_now_playing"), \
                mock.patch.dict("os.environ", {"SUPERVISOR_TOKEN": "test-token"}):
            thread = threading.Thread(target=run.focused_main_loop, args=(stop,))
            thread.start()
            try:
                self.assertTrue(stop.wait(5), "recognition did not rearm on music")
            finally:
                stop.set()
                thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(worker.starts), 2)
        self.assertTrue(worker.starts[0][-1].is_set())
        self.assertFalse(worker.starts[1][-1].is_set())
        self.assertGreaterEqual(observations[0], 4)

    def test_capture_wait_is_cancelled_without_writing_sample(self):
        run = load_runtime()
        source = run.NetworkAudioSource.__new__(run.NetworkAudioSource)
        source._condition = threading.Condition()
        source._next_frame = 0
        source._generation = 1
        source._base_frame = 0
        source._available = True
        source._generation_start_frame = 0
        cancel = threading.Event()
        errors = []

        def capture():
            try:
                source.write_sample("unused.wav", 12, cancel)
            except run.RecognitionCancelled as error:
                errors.append(error)

        with mock.patch.object(run.wave, "open") as open_sample:
            thread = threading.Thread(target=capture)
            thread.start()
            cancel.set()
            thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1)
        open_sample.assert_not_called()

    def test_loop_reports_quiet_resume_and_stream_loss(self):
        run = load_runtime()
        chunks = iter([(500, 2), (0, 4), (0, 1), (500, 1), (0, 1), (500, 2)])

        class Source:
            SAMPLE_RATE = 100
            CHANNELS = 1

            def read_available(self, cursor):
                chunk = next(chunks, None)
                if chunk is None:
                    raise run.AudioSourceUnavailable("disconnected")
                level, seconds = chunk
                count = seconds * self.SAMPLE_RATE
                return struct.pack(f"<{count}h", *([level] * count)), (1, 1)

        run.network_audio_source = Source()
        run.client.publish.return_value.rc = run.mqtt.MQTT_ERR_SUCCESS
        run.catalog_monitor = mock.Mock(snapshot=lambda: ("disabled", None))
        stop = threading.Event()
        published = []
        original_publish = run.publish_now_playing

        def publish(payload):
            published.append(payload)
            original_publish(payload)
            if payload["source_state"] == "unavailable":
                stop.set()

        worker = mock.Mock(running=True)
        worker.poll.return_value = None
        with mock.patch.object(run, "RecognitionWorker", return_value=worker), \
                mock.patch.object(run, "publish_now_playing", side_effect=publish), \
                mock.patch.dict("os.environ", {"SUPERVISOR_TOKEN": "test-token"}):
            thread = threading.Thread(target=run.focused_main_loop, args=(stop,))
            thread.start()
            try:
                self.assertTrue(stop.wait(5), "stream loss was not published")
            finally:
                stop.set()
                thread.join(2)
        self.assertFalse(thread.is_alive())
        states = [item["source_state"] for item in published]
        self.assertIn("quiet", states)
        self.assertEqual(states[-1], "unavailable")
        self.assertEqual(states[states.index("quiet") + 1], "music")
        self.assertTrue(all("source_updated_at" in item for item in published))

    def test_source_heartbeats_preserve_runout_announcement_attribute(self):
        for period, hint in ((1.8, "33_1_3_rpm"), (4 / 3, "45_rpm")):
            with self.subTest(period=period):
                self.assert_runout_publications(period, hint)

    def test_source_resume_clears_runout_speed_advisory(self):
        self.assert_runout_publications(4 / 3, "45_rpm", resume=True)

    def assert_runout_publications(self, period, hint, resume=False):
        run = load_runtime()
        clock = [100.0]
        tracker = mock.Mock(source_state="runout")
        observations = [0]

        def observe(*args):
            observations[0] += 1
            if observations[0] == 1:
                return [("runout_candidate", period)]
            if resume:
                tracker.source_state = "music"
            return []

        tracker.observe.side_effect = observe

        class Source:
            SAMPLE_RATE = 100
            CHANNELS = 1

            def read_available(self, cursor):
                clock[0] += 11
                return b"", (1, 1)

        run.network_audio_source = Source()
        run.client.publish.return_value.rc = run.mqtt.MQTT_ERR_SUCCESS
        stop = threading.Event()
        published = []
        original_publish = run.publish_now_playing

        def publish(payload):
            published.append(payload)
            original_publish(payload)
            if len(published) == 3:
                stop.set()

        worker = mock.Mock(running=True)
        worker.poll.return_value = None
        with mock.patch.object(run, "FocusedPlayback", return_value=tracker), \
                mock.patch.object(run, "RecognitionWorker", return_value=worker), \
                mock.patch.object(run, "time", types.SimpleNamespace(monotonic=lambda: clock[0])), \
                mock.patch.object(run, "publish_now_playing", side_effect=publish), \
                mock.patch.dict("os.environ", {"SUPERVISOR_TOKEN": "test-token"}):
            thread = threading.Thread(target=run.focused_main_loop, args=(stop,))
            thread.start()
            try:
                self.assertTrue(stop.wait(5), "runout heartbeats were not published")
            finally:
                stop.set()
                thread.join(2)
        self.assertFalse(thread.is_alive())
        candidates = published[:1] if resume else published
        self.assertTrue(all(item["runout_status"] == "candidate" for item in candidates))
        self.assertTrue(all(item["source_state"] == "runout" for item in candidates))
        self.assertTrue(all(item["runout_period_seconds"] == period for item in candidates))
        self.assertTrue(all(item["runout_speed_hint"] == hint for item in candidates))
        if resume:
            for item in published[1:]:
                self.assertEqual(item["source_state"], "music")
                self.assertNotIn("runout_status", item)
                self.assertNotIn("runout_period_seconds", item)
                self.assertNotIn("runout_speed_hint", item)


if __name__ == "__main__":
    unittest.main()
