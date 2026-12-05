import sys
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vinyl_listener"))
from mqtt_lifecycle import start_mqtt


class FakeMqttClient:
    def __init__(self):
        self.calls = []
        self.on_connect = None
        self.on_disconnect = None
        self.on_connect_fail = None

    def reconnect_delay_set(self, min_delay, max_delay):
        self.calls.append(("reconnect_delay_set", min_delay, max_delay))

    def connect_async(self, host, port, keepalive):
        self.calls.append(("connect_async", host, port, keepalive))

    def loop_start(self):
        self.calls.append(("loop_start",))


class FakeReasonCode:
    def __init__(self, value):
        self.value = value

    def __str__(self):
        return str(self.value)


class MqttLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeMqttClient()
        self.logs = []
        self.connections = []
        start_mqtt(
            self.client, "broker", 1883, self.logs.append, self.connections.append
        )

    def test_start_is_nonblocking_and_configures_bounded_reconnect(self):
        self.assertEqual(
            self.client.calls,
            [
                ("reconnect_delay_set", 1, 30),
                ("connect_async", "broker", 1883, 60),
                ("loop_start",),
            ],
        )

    def test_successful_reconnect_runs_connected_setup_each_time(self):
        self.client.on_connect(self.client, None, {}, FakeReasonCode(0), None)
        self.client.on_connect(self.client, None, {}, 0, None)

        self.assertEqual(self.connections, [self.client, self.client])
        self.assertEqual(self.logs.count("✅ Connected to MQTT broker."), 2)

    def test_failed_connections_and_disconnects_are_reported(self):
        self.client.on_connect_fail(self.client, None)
        self.client.on_connect(self.client, None, {}, FakeReasonCode(5), None)
        self.client.on_disconnect(self.client, None, None, FakeReasonCode(7), None)
        self.client.on_disconnect(self.client, None, None, 0, None)

        self.assertEqual(
            self.logs,
            [
                "⚠️ MQTT broker connection failed; retrying automatically.",
                "⚠️ MQTT connection rejected: 5",
                "⚠️ MQTT disconnected (7); reconnecting automatically.",
            ],
        )
        self.assertEqual(self.connections, [])


if __name__ == "__main__":
    unittest.main()
