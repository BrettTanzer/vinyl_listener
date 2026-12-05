def start_mqtt(client, host, port, log, on_connected):
    def handle_connect(client, userdata, flags, reason_code, properties):
        if getattr(reason_code, "value", reason_code) != 0:
            log(f"⚠️ MQTT connection rejected: {reason_code}")
            return
        log("✅ Connected to MQTT broker.")
        on_connected(client)

    def handle_disconnect(client, userdata, disconnect_flags, reason_code, properties):
        if getattr(reason_code, "value", reason_code) != 0:
            log(f"⚠️ MQTT disconnected ({reason_code}); reconnecting automatically.")

    def handle_connect_fail(client, userdata):
        log("⚠️ MQTT broker connection failed; retrying automatically.")

    client.on_connect = handle_connect
    client.on_disconnect = handle_disconnect
    client.on_connect_fail = handle_connect_fail
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.connect_async(host, port, 60)
    client.loop_start()
