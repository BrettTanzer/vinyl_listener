import os
import sys
import time
import json
import struct
import subprocess
import hmac
import hashlib
import base64
import requests
import signal
import threading
import wave
import math
from datetime import datetime, timezone
from timestamp_logging import configure_logging
from shazam_offset import first_match_offset
from catalog_selection import CatalogSelectionMonitor
from catalog_match import log_catalog_match, recognition_payload
from gap_detector import ShadowGapMonitor, run_shadow_diagnostic
from timing_assist import boundary_matches, create_window
from calibration import calibrated_threshold
from mqtt_lifecycle import start_mqtt
from shazam_lifecycle import use_shazam_client
from audio_activity import has_sustained_music
from focused_playback import FocusedPlayback
from recognition_worker import RecognitionWorker

log = configure_logging()

import paho.mqtt.client as mqtt
import asyncio
from shazamio import Shazam
import pylast

# Load config from Home Assistant options
with open('/data/options.json') as f:
    config = json.load(f)

# --- CONFIGURATION ---
MQTT_HOST = (config.get('mqtt_host') or '').strip()
MQTT_PORT = 1883
MQTT_USER = config.get('mqtt_user')
MQTT_PASSWORD = config.get('mqtt_password')
AUDIO_SOURCE_MODE = config.get('audio_source_mode', 'network_stream')
STREAM_URL = config.get('stream_url', 'http://192.168.4.33:8001/listen')

ACR_KEY = config.get('acr_access_key')
ACR_SECRET = config.get('acr_access_secret')
ACR_HOST = "identify-eu-west-1.acrcloud.com"

TURNTABLE_ENTITY = config.get('turntable_entity', 'switch.turntable')
REQUIRED_SILENCE_SEC = config.get('silence_gap_seconds', 2)
IDLE_IMAGE = config.get('idle_image_url', '')

# New Features Configuration
AUTO_CALIBRATE = config.get('auto_calibrate', True)
MANUAL_THRESHOLD = config.get('manual_threshold', 500)
NEEDLE_DROP_FLOOR = config.get('needle_drop_floor', 300)
LASTFM_ENABLED = config.get('lastfm_enabled', False)
LASTFM_KEY = config.get('lastfm_api_key')
MAX_RETRIES = config.get('max_retries', 3)
SAMPLE_DELAY = config.get('sample_delay_seconds', 5)
DEBUG_MODE = config.get('debug_mode', False)
GAP_SHADOW_ENABLED = config.get('gap_shadow_enabled', False)
TIMING_ASSIST_ENABLED = config.get('timing_assist_enabled', False)
FOCUSED_PLAYBACK_ENABLED = config.get('focused_playback_enabled', False)
POSITION_CONFIRMATION_DELAY_SECONDS = 5
FOCUSED_SAMPLE_SECONDS = config.get("focused_sample_seconds", 12)

SPEED_CORRECTION = config.get('speed_correction', 1.0)
SPEED_SEARCH = config.get('speed_search', False)
AUDD_TOKEN = config.get('audd_api_token', '')
CATALOG_ENABLED = config.get('catalog_enabled', False)
CATALOG_API_KEY = config.get('catalog_api_key', '')
catalog_monitor = None

# Initialize global threshold
global_volume_threshold = MANUAL_THRESHOLD
manual_calibration_requested = threading.Event()
DEBUG_COMMAND_TOPIC = "home/vinyl/command/debug"
DEBUG_STATE_TOPIC = "home/vinyl/debug/state"
DEBUG_AVAILABILITY_TOPIC = "home/vinyl/debug/availability"

class AudioSourceUnavailable(Exception):
    pass


class RecognitionCancelled(Exception):
    pass


class NetworkAudioSource:
    SAMPLE_RATE = 44100
    CHANNELS = 2
    SAMPLE_WIDTH = 2
    FRAME_WIDTH = CHANNELS * SAMPLE_WIDTH
    BUFFER_SECONDS = 60
    READ_TIMEOUT = 5

    def __init__(self, url):
        if not url:
            raise ValueError("stream_url must not be empty in network_stream mode")

        self.url = url
        self._buffer = bytearray()
        self._base_frame = 0
        self._next_frame = 0
        self._generation = 0
        self._generation_start_frame = 0
        self._last_data_time = None
        self._available = False
        self._availability_known = False
        self._condition = threading.Condition()
        self._stop_event = threading.Event()
        self._process = None
        self._reader = threading.Thread(target=self._read_stream, daemon=True)
        self._reader.start()

    def _set_unavailable(self, reason):
        with self._condition:
            if not self._availability_known or self._available:
                log(f"⚠️ Audio source unavailable: {reason}")
            self._available = False
            self._availability_known = True
            self._condition.notify_all()

    def _read_stream(self):
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
            "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_at_eof", "1",
            "-reconnect_delay_max", "5", "-rw_timeout", "5000000",
            "-i", self.url, "-f", "s16le", "-acodec", "pcm_s16le",
            "-ar", str(self.SAMPLE_RATE), "-ac", str(self.CHANNELS), "pipe:1"
        ]

        while not self._stop_event.is_set():
            process = None
            try:
                process = subprocess.Popen(
                    command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0
                )
                self._process = process
                if self._stop_event.is_set():
                    process.terminate()
                with self._condition:
                    self._generation += 1
                    self._generation_start_frame = self._next_frame

                pending = b""
                while not self._stop_event.is_set():
                    chunk = process.stdout.read(16384)
                    if not chunk:
                        break

                    chunk = pending + chunk
                    usable_length = len(chunk) - (len(chunk) % self.FRAME_WIDTH)
                    pending = chunk[usable_length:]
                    if not usable_length:
                        continue

                    now = time.monotonic()
                    with self._condition:
                        if self._last_data_time is not None and now - self._last_data_time > 3:
                            self._generation += 1
                            self._generation_start_frame = self._next_frame
                            self._set_unavailable("stream stopped delivering audio")
                        was_available = self._available
                        self._buffer.extend(chunk[:usable_length])
                        self._next_frame += usable_length // self.FRAME_WIDTH

                        max_bytes = self.BUFFER_SECONDS * self.SAMPLE_RATE * self.FRAME_WIDTH
                        excess = len(self._buffer) - max_bytes
                        if excess > 0:
                            excess -= excess % self.FRAME_WIDTH
                            del self._buffer[:excess]
                            self._base_frame += excess // self.FRAME_WIDTH

                        self._last_data_time = now
                        self._available = True
                        self._availability_known = True
                        self._condition.notify_all()
                    if not was_available:
                        log(f"✅ Audio source available: {self.url}")

                if not self._stop_event.is_set():
                    self._set_unavailable("FFmpeg stream ended; reconnecting")
            except OSError as error:
                if not self._stop_event.is_set():
                    self._set_unavailable(f"unable to start FFmpeg: {error}")
            finally:
                self._process = None
                if process is not None:
                    if process.stdout:
                        process.stdout.close()
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()

            if not self._stop_event.is_set():
                self._stop_event.wait(2)

    def _wait_for_frames(self, start_frame, frame_count, generation, timeout, cancel_event=None):
        end_frame = start_frame + frame_count
        deadline = time.monotonic() + timeout

        with self._condition:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise RecognitionCancelled()
                if generation != self._generation:
                    raise AudioSourceUnavailable("stream reconnected during audio read")
                if start_frame < self._base_frame:
                    raise AudioSourceUnavailable("audio buffer overrun")
                if (self._available and self._next_frame >= end_frame
                        and start_frame >= self._generation_start_frame):
                    start_byte = (start_frame - self._base_frame) * self.FRAME_WIDTH
                    end_byte = start_byte + frame_count * self.FRAME_WIDTH
                    return bytes(self._buffer[start_byte:end_byte])

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._set_unavailable("timed out waiting for live audio")
                    raise AudioSourceUnavailable("timed out waiting for live audio")
                self._condition.wait(min(remaining, 0.1) if cancel_event is not None else remaining)

    def read_latest(self, duration):
        frame_count = int(self.SAMPLE_RATE * duration)
        deadline = time.monotonic() + self.READ_TIMEOUT

        with self._condition:
            while True:
                if self._available and self._last_data_time is not None:
                    if time.monotonic() - self._last_data_time <= 3:
                        generation = self._generation
                        generation_start = self._generation_start_frame
                        available_frames = self._next_frame - max(
                            self._base_frame, generation_start
                        )
                        if available_frames >= frame_count:
                            start_frame = self._next_frame - frame_count
                            break

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._set_unavailable("timed out waiting for live audio")
                    raise AudioSourceUnavailable("timed out waiting for live audio")
                self._condition.wait(remaining)

        return self._wait_for_frames(
            start_frame, frame_count, generation, max(0, deadline - time.monotonic())
        )

    def read_next(self, duration, cancel_event=None):
        frame_count = int(self.SAMPLE_RATE * duration)
        with self._condition:
            start_frame = self._next_frame
            generation = self._generation
        return self._wait_for_frames(
            start_frame, frame_count, generation, duration + self.READ_TIMEOUT, cancel_event
        )

    def write_sample(self, file_path, duration, cancel_event=None):
        pcm = self.read_next(duration, cancel_event)
        if cancel_event is not None and cancel_event.is_set():
            raise RecognitionCancelled()
        with wave.open(file_path, "wb") as sample:
            sample.setnchannels(self.CHANNELS)
            sample.setsampwidth(self.SAMPLE_WIDTH)
            sample.setframerate(self.SAMPLE_RATE)
            sample.writeframes(pcm)

    def generation(self):
        with self._condition:
            return self._generation

    def read_available(self, cursor):
        """Read each buffered frame once, reporting reconnects and overruns."""
        with self._condition:
            if not self._available or self._last_data_time is None or time.monotonic() - self._last_data_time > 3:
                raise AudioSourceUnavailable("stream is not delivering audio")
            generation = self._generation
            start = self._next_frame if cursor is None else cursor[1]
            if cursor is not None and cursor[0] != generation:
                raise AudioSourceUnavailable("stream reconnected")
            if start < self._base_frame:
                raise AudioSourceUnavailable("audio buffer overrun")
            begin = (start - self._base_frame) * self.FRAME_WIDTH
            end = (self._next_frame - self._base_frame) * self.FRAME_WIDTH
            return bytes(self._buffer[begin:end]), (generation, self._next_frame)

    def stop(self):
        self._stop_event.set()
        process = self._process
        if process is not None and process.poll() is None:
            process.terminate()
        self._reader.join(timeout=2)


if AUDIO_SOURCE_MODE not in ("local_audio", "network_stream"):
    raise ValueError("audio_source_mode must be local_audio or network_stream")

network_audio_source = (
    NetworkAudioSource(STREAM_URL) if AUDIO_SOURCE_MODE == "network_stream" else None
)


def _peak_volume(data):
    count = len(data) // 2
    shorts = struct.unpack(f"{count}h", data[:count * 2])
    return max(abs(value) for value in shorts) if shorts else 0


def _pcm_level(data):
    count = len(data) // 2
    shorts = struct.unpack(f"{count}h", data[:count * 2])
    if not shorts:
        return 0, 0.0

    peak = max(abs(value) for value in shorts)
    rms = math.sqrt(sum(value * value for value in shorts) / count)
    return peak, rms


def get_local_level():
    if network_audio_source:
        try:
            data = network_audio_source.read_latest(1)
            return _pcm_level(data)
        except AudioSourceUnavailable:
            return None, None

    process = subprocess.run([
        "arecord", "-D", "pulse", "-d", "1", "-f", "S16_LE", "-r", "16000", "-t", "raw"
    ], stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    if process.returncode != 0:
        return 0, 0.0

    return _pcm_level(process.stdout)


def get_local_volume():
    peak, _ = get_local_level()
    return peak

def calibrate_noise_floor():
    """Samples the lead-in groove right after the needle drops to set the threshold."""
    log("🎧 Needle drop detected. Calibrating noise floor...")
    if network_audio_source:
        data = network_audio_source.read_next(1.5)
    else:
        process = subprocess.run(
            ["arecord", "-D", "pulse", "-d", "1.5", "-f", "S16_LE", "-r", "16000", "-t", "raw"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if process.returncode != 0 or len(process.stdout) < 2:
            log(f"⚠️ Calibration recording failed or was empty; keeping threshold {global_volume_threshold}.")
            return global_volume_threshold
        data = process.stdout
    if len(data) < 2:
        raise AudioSourceUnavailable("calibration sample has no PCM frames")
    return calibrated_threshold(data, global_volume_threshold, log)


def capture_audio_sample(file_path, duration=12, cancel_event=None):
    if network_audio_source:
        network_audio_source.write_sample(file_path, duration, cancel_event)
        return True

    if cancel_event is not None:
        raise ValueError("cancellable capture requires network audio")
    process = subprocess.run(
        ["arecord", "-D", "pulse", "-d", str(duration), "-f", "cd", file_path],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True
    )
    return process.returncode == 0

# 1. DEFINE MQTT MESSAGE CALLBACK FIRST
def on_message(client, userdata, msg):
    global DEBUG_MODE, GAP_SHADOW_ENABLED
    
    if msg.topic == "home/vinyl/command/calibrate":
        log("👆 Manual calibration triggered via Home Assistant!")
        manual_calibration_requested.set()
    elif msg.topic == DEBUG_COMMAND_TOPIC:
        if msg.payload not in (b"ON", b"OFF"):
            log("Invalid debug switch command; expected ON or OFF.")
            return
        enabled = msg.payload == b"ON"
        DEBUG_MODE = GAP_SHADOW_ENABLED = enabled
        log(f"Debug diagnostics {'enabled' if enabled else 'disabled'}.")
        publish_debug_state(client)


def publish_debug_state(mqtt_client):
    state = "ON" if DEBUG_MODE or GAP_SHADOW_ENABLED else "OFF"
    result = mqtt_client.publish(DEBUG_STATE_TOPIC, state, retain=True)
    if result.rc != mqtt.MQTT_ERR_SUCCESS:
        log(f"Debug switch state publish failed (result {result.rc}); retrying on reconnect.")

# 2. INITIALIZE CLIENTS
client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
client.will_set(DEBUG_AVAILABILITY_TOPIC, "offline", retain=True)
client.on_message = on_message

def setup_mqtt_discovery():
    """Publishes device and sensor configurations to Home Assistant via MQTT Auto-Discovery."""
    log("Publishing MQTT Auto-Discovery configuration...")
    device_info = {
        "identifiers": ["vinyl_listener_addon"],
        "name": "Vinyl Listener",
        "manufacturer": "Thrasher2020",
        "model": "Hybrid Audio Scrobbler"
    }

    sensors = {
        "artist": {"name": "Vinyl Artist", "icon": "mdi:account-music", "template": "{{ value_json.artist }}"},
        "title": {"name": "Vinyl Title", "icon": "mdi:music-circle", "template": "{{ value_json.title }}"},
        "album_art": {"name": "Vinyl Album Art", "icon": "mdi:image-album", "template": "{{ value_json.album_art }}"}
    }
    if FOCUSED_PLAYBACK_ENABLED:
        sensors["source_state"] = {
            "name": "Vinyl Source State", "icon": "mdi:waveform",
            "template": "{{ value_json.source_state | default('unavailable') }}",
        }

    for sensor, details in sensors.items():
        payload = {
            "name": details["name"],
            "unique_id": f"vinyl_listener_{sensor}",
            "state_topic": "home/vinyl/now_playing",
            "value_template": details["template"],
            "icon": details["icon"],
            "device": device_info
        }
        if sensor == "title":
            payload["json_attributes_topic"] = "home/vinyl/now_playing"
        if sensor == "source_state":
            payload["expire_after"] = 30
        client.publish(f"homeassistant/sensor/vinyl_listener/{sensor}/config", json.dumps(payload), retain=True)
     
    button_payload = {
        "name": "Calibrate Noise Floor",
        "unique_id": "vinyl_listener_calibrate_btn",
        "command_topic": "home/vinyl/command/calibrate",
        "icon": "mdi:tune",
        "device": device_info
    }
    client.publish("homeassistant/button/vinyl_listener/calibrate/config", json.dumps(button_payload), retain=True)
    switch_payload = {
        "name": "Debug Diagnostics",
        "unique_id": "vinyl_listener_debug_diagnostics",
        "command_topic": DEBUG_COMMAND_TOPIC,
        "state_topic": DEBUG_STATE_TOPIC,
        "availability_topic": DEBUG_AVAILABILITY_TOPIC,
        "retain": True,
        "icon": "mdi:bug",
        "device": device_info,
    }
    client.publish("homeassistant/switch/vinyl_listener/debug/config", json.dumps(switch_payload), retain=True)

now_playing_payload = {"title": "Idle", "artist": "Turntable", "album_art": IDLE_IMAGE}


def publish_now_playing(payload):
    global now_playing_payload
    now_playing_payload = payload
    result = client.publish(
        "home/vinyl/now_playing", json.dumps(payload), retain=True
    )
    if result.rc != mqtt.MQTT_ERR_SUCCESS:
        log(
            f"⚠️ MQTT publish was not queued (result {result.rc}); "
            "the latest state will be sent after reconnection."
        )


def handle_mqtt_connected(connected_client):
    result, _ = connected_client.subscribe("home/vinyl/command/calibrate")
    if result != mqtt.MQTT_ERR_SUCCESS:
        log(f"⚠️ MQTT calibration subscription failed (result {result}).")
    result, _ = connected_client.subscribe(DEBUG_COMMAND_TOPIC)
    if result != mqtt.MQTT_ERR_SUCCESS:
        log(f"Debug switch subscription failed (result {result}).")
    setup_mqtt_discovery()
    publish_now_playing(now_playing_payload)
    publish_debug_state(connected_client)
    result = connected_client.publish(DEBUG_AVAILABILITY_TOPIC, "online", retain=True)
    if result.rc != mqtt.MQTT_ERR_SUCCESS:
        log(f"Debug switch availability publish failed (result {result.rc}).")


if not MQTT_HOST:
    raise ValueError("mqtt_host must be configured")

start_mqtt(client, MQTT_HOST, MQTT_PORT, log, handle_mqtt_connected)

def is_turntable_on():
    token = os.environ.get("SUPERVISOR_TOKEN", "").strip()
    if not token:
        return False
        
    url = f"http://supervisor/core/api/states/{TURNTABLE_ENTITY}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Host": "supervisor"}
    
    try:
        response = requests.get(url, headers=headers, timeout=5)
        if response.status_code == 200:
            return response.json().get("state") == "on"
    except Exception:
        pass
    return False

def scrobble_track(artist, title):
    """Sends track data to Last.fm."""
    if not LASTFM_ENABLED:
        return
        
    api_secret = config.get('lastfm_api_secret')
    username = config.get('lastfm_username')
    password = config.get('lastfm_password')
    
    if not all([LASTFM_KEY, api_secret, username, password]):
        log("⚠️ Last.fm is enabled, but credentials are missing in the configuration.")
        return

    try:
        network = pylast.LastFMNetwork(
            api_key=LASTFM_KEY,
            api_secret=api_secret,
            username=username,
            password_hash=pylast.md5(password)
        )
        network.scrobble(artist=artist, title=title, timestamp=int(time.time()))
        log("🎶 Successfully scrobbled to Last.fm!")
    except Exception as e:
        log(f"⚠️ Failed to scrobble to Last.fm: {e}")

SPEED_SEARCH_RATIOS = [0.985, 0.99, 0.995, 1.005, 1.01, 1.015]

def resample_wav(src, dst, factor):
    rate = int(round(44100 * factor))
    process = subprocess.run(
        ["ffmpeg", "-y", "-i", src, "-af", f"asetrate={rate},aresample=44100", dst],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return process.returncode == 0 and os.path.exists(dst)

def make_speed_variants(src):
    variants = []
    for r in SPEED_SEARCH_RATIOS:
        dst = f"/tmp/speed_{r:.4f}_{os.path.basename(src)}"
        if resample_wav(src, dst, r):
            variants.append(dst)
    return variants

def cleanup_files(paths):
    for p in paths:
        try:
            if p and os.path.exists(p):
                os.remove(p)
        except OSError:
            pass

def identify_acrcloud(file_path):
    http_method = "POST"
    http_uri = "/v1/identify"
    data_type = "audio"
    signature_version = "1"
    timestamp = str(int(time.time()))

    string_to_sign = '\n'.join([http_method, http_uri, ACR_KEY, data_type, signature_version, timestamp])
    sign = base64.b64encode(hmac.new(ACR_SECRET.encode('ascii'), string_to_sign.encode('ascii'), digestmod=hashlib.sha1).digest()).decode('ascii')

    files = {'sample': open(file_path, 'rb')}
    data = {
        'access_key': ACR_KEY, 'sample_bytes': os.path.getsize(file_path),
        'timestamp': timestamp, 'signature': sign, 'data_type': data_type, "signature_version": signature_version
    }
    
    try:
        if DEBUG_MODE:
            log("🐛 [DEBUG] Querying ACRCloud API...")
            
        r = requests.post(f"https://{ACR_HOST}{http_uri}", files=files, data=data, timeout=10)
        response_json = r.json()
        
        if DEBUG_MODE:
            log(f"🐛 [DEBUG] ACRCloud Raw Response: {json.dumps(response_json, indent=2)}")
            
        return response_json
    except Exception as e:
        if DEBUG_MODE:
            log(f"🐛 [DEBUG] ACRCloud Request Failed: {e}")
        return None

async def try_shazam(file_path, shazam_client):
    try:
        if DEBUG_MODE:
            log("🐛 [DEBUG] Querying Shazam API...")

        out = await shazam_client.recognize(file_path)

        if DEBUG_MODE:
            log(f"🐛 [DEBUG] Shazam Raw Response: {json.dumps(out, indent=2) if out else 'None'}")

        if out and 'track' in out:
            offset = first_match_offset(out)
            if DEBUG_MODE:
                if offset is None:
                    log("🐛 [DEBUG] Shazam first-match offset unavailable.")
                else:
                    log(f"🐛 [DEBUG] Shazam first-match raw offset: {offset:.3f}s")
            return {
                'title': out['track']['title'],
                'artist': out['track']['subtitle'],
                'source': 'Shazam',
                'isrc': out['track'].get('isrc'),
                'shazam_offset_seconds': offset,
            }
    except Exception as e:
        if DEBUG_MODE:
            log(f"🐛 [DEBUG] Shazam Request Failed: {e}")
    return None

def identify_audd(file_path):
    if not AUDD_TOKEN:
        return None

    try:
        if DEBUG_MODE:
            log("🐛 [DEBUG] Querying AudD API...")
        else:
            log("Shazam failed, falling back to AudD...")

        with open(file_path, 'rb') as f:
            r = requests.post(
                "https://api.audd.io/",
                data={"api_token": AUDD_TOKEN},
                files={"file": f},
                timeout=15,
            )
        data = r.json()

        if DEBUG_MODE:
            log(f"🐛 [DEBUG] AudD Raw Response: {json.dumps(data, indent=2)}")

        if data.get("status") == "success" and data.get("result"):
            res = data["result"]
            return {'title': res.get('title', 'Unknown'), 'artist': res.get('artist', 'Unknown'), 'source': 'AudD'}
    except Exception as e:
        if DEBUG_MODE:
            log(f"🐛 [DEBUG] AudD Request Failed: {e}")
    return None

async def identify_hybrid(file_path):
    async def identify_with_client(shazam_client):
        result = await try_shazam(file_path, shazam_client)
        if result:
            return result

        if SPEED_SEARCH:
            log("🔍 Speed search: trying pitch-shifted variants via Shazam...")
            variants = make_speed_variants(file_path)
            for variant in variants:
                result = await try_shazam(variant, shazam_client)
                if result:
                    log(f"🎯 Speed search matched at {os.path.basename(variant)}")
                    cleanup_files(variants)
                    return result
            cleanup_files(variants)

        result = identify_audd(file_path)
        if result:
            return result

        if ACR_KEY and ACR_SECRET:
            if DEBUG_MODE:
                log("🐛 [DEBUG] AudD did not match. Falling back to ACRCloud...")
            else:
                log("AudD failed, falling back to ACRCloud...")

            out = identify_acrcloud(file_path)
            if out and out.get('status', {}).get('msg') == 'Success':
                metadata = out['metadata']['music'][0]
                title = metadata.get('title', 'Unknown')
                artists = metadata.get('artists')
                artist = artists[0].get('name', 'Unknown') if artists else 'Unknown'
                return {'title': title, 'artist': artist, 'source': 'ACRCloud'}

        return None

    return await use_shazam_client(Shazam, identify_with_client)

def get_album_art(artist, title):
    """Fetches album art from iTunes, with a fallback to Last.fm for underground metadata."""
    try:
        url = "https://itunes.apple.com/search"
        params = {"term": f"{artist} {title} Metal", "media": "music", "limit": 5}
        r = requests.get(url, params=params, timeout=5)
        data = r.json()
        if data.get('resultCount', 0) > 0:
            for result in data['results']:
                if artist.lower() in result.get('artistName', '').lower():
                    return result.get('artworkUrl100', '').replace('100x100bb', '600x600bb')
    except Exception:
        pass

    if LASTFM_KEY:
        try:
            if DEBUG_MODE:
                log("🐛 [DEBUG] iTunes matched nothing. Searching Last.fm API for artwork...")
            else:
                log("🔍 iTunes matched nothing. Searching Last.fm API for artwork...")
                
            url = "http://ws.audioscrobbler.com/2.0/"
            params = {
                "method": "track.getInfo",
                "api_key": LASTFM_KEY,
                "artist": artist,
                "track": title,
                "format": "json"
            }
            r = requests.get(url, params=params, timeout=5)
            data = r.json()
            
            track_data = data.get('track', {})
            if track_data and 'album' in track_data and track_data['album']:
                images = track_data['album'].get('image', [])
                if images:
                    for img in reversed(images):
                        if img.get('#text'):
                            log("🎨 Successfully retrieved artwork via Last.fm API.")
                            return img.get('#text')
        except Exception as e:
            if DEBUG_MODE:
                log(f"🐛 [DEBUG] Last.fm artwork fallback failed: {e}")
            else:
                log(f"⚠️ Last.fm artwork fallback failed: {e}")
            
    return ""

# --- GRACEFUL SHUTDOWN HANDLER ---
def handle_shutdown(signum, frame):
    """Traps SIGTERM/SIGINT signals from the Supervisor for a clean exit."""
    log("🛑 SIGTERM received. Shutting down Vinyl Listener gracefully...")
    try:
        if catalog_monitor:
            catalog_monitor.stop()
        if network_audio_source:
            network_audio_source.stop()
        offline = client.publish(DEBUG_AVAILABILITY_TOPIC, "offline", retain=True)
        if offline.rc == mqtt.MQTT_ERR_SUCCESS:
            offline.wait_for_publish(timeout=2)
        if offline.rc != mqtt.MQTT_ERR_SUCCESS or not offline.is_published():
            log("Debug switch offline status could not be published.")
        client.loop_stop()
        client.disconnect()
    except Exception:
        pass
    sys.exit(0)


def focused_recognition(epoch, generation, selection, threshold, delay, cancel_event=None):
    if cancel_event is None:
        cancel_event = threading.Event()
    if cancel_event.wait(delay):
        raise RecognitionCancelled()
    debug_capture = DEBUG_MODE
    sample_file = "/share/debug_sample.wav" if debug_capture else "/tmp/sample.wav"
    corrected_file = None
    try:
        sample_start = time.monotonic()
        if not capture_audio_sample(
            sample_file, duration=FOCUSED_SAMPLE_SECONDS, cancel_event=cancel_event
        ):
            raise RuntimeError("recognition sample capture failed")
        sample_end = time.monotonic()
        if cancel_event.is_set():
            raise RecognitionCancelled()
        if not has_sustained_music(sample_file, threshold):
            log("Recognition deferred: sample did not contain enough sustained music.")
            return epoch, generation, selection, sample_start, sample_end, None, None, None
        recognition_file = sample_file
        if SPEED_CORRECTION != 1.0:
            corrected_file = "/share/debug_sample_corrected.wav" if debug_capture else "/tmp/sample_corrected.wav"
            if not resample_wav(sample_file, corrected_file, SPEED_CORRECTION):
                raise RuntimeError("speed correction failed")
            recognition_file = corrected_file

        async def identify_with_timeout():
            return await asyncio.wait_for(identify_hybrid(recognition_file), timeout=60)

        if cancel_event.is_set():
            raise RecognitionCancelled()
        result = asyncio.run(identify_with_timeout())
        if cancel_event.is_set():
            raise RecognitionCancelled()
        recognized_at = datetime.now(timezone.utc).isoformat() if result else None
        art = get_album_art(result["artist"], result["title"]) if result else None
        return epoch, generation, selection, sample_start, sample_end, result, art, recognized_at
    finally:
        if not debug_capture or not DEBUG_MODE:
            cleanup_files([sample_file, corrected_file])


def focused_main_loop(stop_event=None):
    """Keep reading the network stream while recognition runs in a worker."""
    global global_volume_threshold
    if network_audio_source is None:
        raise ValueError("focused playback requires network_stream audio")

    stop = stop_event or threading.Event()
    log("Focused Listener started; audio monitoring continues during recognition.")
    if AUTO_CALIBRATE:
        log("Focused Listener uses the configured threshold; automatic post-drop calibration is disabled.")

    tracker = FocusedPlayback(network_audio_source.SAMPLE_RATE, network_audio_source.CHANNELS)
    worker = RecognitionWorker(focused_recognition)
    switch_state = [None]

    def monitor_switch():
        last_error = None
        while not stop.is_set():
            token = os.environ.get("SUPERVISOR_TOKEN", "").strip()
            try:
                if not token:
                    raise ValueError("Home Assistant supervisor token is missing")
                response = requests.get(
                    f"http://supervisor/core/api/states/{TURNTABLE_ENTITY}",
                    headers={"Authorization": f"Bearer {token}", "Host": "supervisor"},
                    timeout=5,
                )
                response.raise_for_status()
                body = response.json()
                if not isinstance(body, dict):
                    raise ValueError("turntable switch response is invalid")
                state = body.get("state")
                if state not in ("on", "off"):
                    raise ValueError("turntable switch state is unavailable")
                switch_state[0] = state == "on"
                if last_error is not None:
                    log("Focused Listener: turntable switch connection recovered.")
                last_error = None
            except (requests.RequestException, ValueError, TypeError) as error:
                if last_error != str(error):
                    log(f"Focused Listener: turntable switch unavailable: {error}")
                last_error = str(error)
                switch_state[0] = None
            stop.wait(2)

    threading.Thread(target=monitor_switch, daemon=True).start()
    cursor = None
    previous_switch = None
    pending_epoch = None
    worker_epoch = None
    recognition_cancel = None
    failures = 0
    next_retry = 0.0
    source_error = None
    payload = None
    source_state = "unavailable"
    last_source_state = None
    last_source_publish = 0.0
    last_scrobble_key = None
    last_position_confirmation_key = None

    def publish(payload=None):
        nonlocal last_source_state, last_source_publish
        message = dict(now_playing_payload if payload is None else payload)
        message["source_state"] = source_state
        message["source_updated_at"] = datetime.now(timezone.utc).isoformat()
        if source_state != "runout":
            message.pop("runout_status", None)
            message.pop("runout_period_seconds", None)
            message.pop("runout_speed_hint", None)
        if source_state != last_source_state:
            log(f"Focused Listener: source state {source_state}.")
        publish_now_playing(message)
        last_source_state = source_state
        last_source_publish = time.monotonic()

    def refresh_source():
        if source_state != last_source_state or time.monotonic() - last_source_publish >= 10:
            publish()

    def clear_title():
        publish({"title": "Unknown Track", "artist": "Unknown Artist", "album_art": IDLE_IMAGE})

    while not stop.is_set():
        on = switch_state[0]
        source_state = tracker.source_state if on else ("off" if on is False else "unavailable")
        if on is not previous_switch:
            if on is False:
                tracker.reset()
                cursor, pending_epoch, payload = None, None, None
                failures = 0
                publish({"title": "Idle", "artist": "Turntable", "album_art": IDLE_IMAGE})
            elif on is None and previous_switch is True:
                tracker.reset()
                cursor, pending_epoch, payload = None, None, None
                clear_title()
            previous_switch = on
        if not on:
            refresh_source()
            stop.wait(0.1)
            continue

        if manual_calibration_requested.is_set():
            try:
                global_volume_threshold = calibrate_noise_floor()
            except AudioSourceUnavailable as error:
                log(f"Manual calibration deferred: {error}")
            else:
                manual_calibration_requested.clear()

        try:
            audio, cursor = network_audio_source.read_available(cursor)
        except AudioSourceUnavailable as error:
            source_state = "unavailable"
            if source_error is None:
                log(f"Focused Listener: audio unavailable: {error}")
                tracker.reset()
                pending_epoch, payload = None, None
                clear_title()
            source_error = str(error)
            cursor = None
            refresh_source()
            stop.wait(0.1)
            continue
        if source_error is not None:
            log("Focused Listener: audio source recovered.")
            source_error = None
        selection = catalog_monitor.snapshot() if catalog_monitor else ("disabled", None)
        now = time.monotonic()
        events = tracker.observe(audio, now, cursor[0], selection, global_volume_threshold)
        source_state = tracker.source_state
        for kind, value in events:
            if kind == "recognize":
                pending_epoch = value
                failures = 0
                next_retry = 0.0
                payload = None
                clear_title()
                log("Sustained audio detected; preparing recognition.")
            elif kind == "reset":
                log(f"Focused Listener: {value}.")
                pending_epoch = (
                    tracker.epoch if tracker.activity.active and selection[0] == "selected" else None
                )
                if not (value.startswith("extended quiet") and payload
                        and payload.get("runout_status") == "candidate"):
                    payload = None
                    clear_title()
            elif kind == "projected" and payload is not None:
                payload = dict(payload)
                timing = {
                    "track_duration_ms": value.duration_ms,
                    "track_position_ms": max(0, round((now - value.starts_at) * 1000)),
                    "track_duration_source": (
                        tracker.projection.timing_at(now) or {}
                    ).get("track_duration_source"),
                }
                if value.duration_ms is None:
                    timing.pop("track_duration_ms")
                payload.update({
                    "title": value.title,
                    "artist": value.artist,
                    "metadata_kind": "projected",
                    "projected_at": datetime.now(timezone.utc).isoformat(),
                    "catalog_match": "projected",
                    "timing_updated_at": datetime.now(timezone.utc).isoformat(),
                    "timing_kind": "provisional",
                })
                payload.update(timing)
                log(f"Projected track (unconfirmed): {value.artist} - {value.title}")
                publish(payload)
                pending_epoch = tracker.epoch
                failures = 0
                next_retry = 0.0
                log("Projected transition detected; preparing a confirming recognition.")
            elif kind == "projection_stopped":
                log(f"Projection stopped: {value}.")
                if payload is not None and payload.get("metadata_kind") == "projected":
                    payload = None
                    clear_title()
            elif kind == "runout_candidate":
                log("Possible runout: repeating source clicks matched the conservative pattern; not confirmed.")
                payload = dict(payload) if payload is not None else {
                    "title": "Unknown Track", "artist": "Unknown Artist", "album_art": IDLE_IMAGE,
                }
                payload["runout_status"] = "candidate"
                payload["runout_period_seconds"] = value
                payload["runout_speed_hint"] = "45_rpm" if value < 1.5 else "33_1_3_rpm"
                if payload["runout_speed_hint"] == "45_rpm":
                    log("Possible 45 RPM runout pattern; check the record speed. "
                        "This is not a verified speed mismatch.")
                publish(payload)

        if source_state == "runout":
            pending_epoch = None
            if recognition_cancel is not None and not recognition_cancel.is_set():
                recognition_cancel.set()
                worker_epoch = None
                log("Recognition cancelled: source is in runout.")

        completed = worker.poll()
        if completed is not None:
            result, error = completed
            finished_epoch = worker_epoch
            worker_epoch = None
            recognition_cancel = None
            if finished_epoch != tracker.epoch:
                log("Recognition discarded: audio or Catalog selection changed.")
            elif error is not None:
                log(f"Recognition failed: {error}")
                failures += 1
                next_retry = now + 15
            else:
                epoch, generation, captured_selection, start, end, match, art, recognized_at = result
                if match is None:
                    failures += 1
                    next_retry = now + 15
                else:
                    resolved_selection = selection
                    if catalog_monitor and hasattr(catalog_monitor, "resolve"):
                        catalog_monitor.resolve(
                            match["artist"], match["title"], match.get("isrc")
                        )
                        resolved_selection = catalog_monitor.snapshot()
                    accepted, reason = tracker.complete(
                        epoch,
                        generation,
                        captured_selection,
                        match,
                        start,
                        end,
                        time.monotonic(),
                        resolved_selection,
                    )
                    if accepted:
                        if SPEED_CORRECTION != 1.0 or SPEED_SEARCH:
                            tracker.projection = None
                            reason = "speed-adjusted recognition cannot anchor a projection"
                        if reason:
                            log(f"Projection unavailable: {reason}.")
                        payload = recognition_payload(match, art, recognized_at, catalog_monitor)
                        payload["metadata_kind"] = "recognized"
                        if payload.get("catalog_match") in ("possible", "probable"):
                            payload["timing_anchor_match"] = payload["catalog_match"]
                        if isinstance(match.get("shazam_offset_seconds"), (int, float)):
                            payload["shazam_offset_seconds"] = match["shazam_offset_seconds"]
                        if tracker.projection is not None:
                            if match.get("shazam_offset_seconds") is None:
                                payload["timing_offset_assumed"] = True
                            completed_at = time.monotonic()
                            timing = tracker.projection.timing_at(completed_at)
                            if timing is not None:
                                payload.update(timing)
                                payload["timing_updated_at"] = datetime.now(
                                    timezone.utc
                                ).isoformat()
                                payload["timing_kind"] = "provisional"
                        publish(payload)
                        log(f"Recognized (unconfirmed): {match['artist']} - {match['title']}")
                        failures = 0
                        scrobble_key = (match["artist"], match["title"])
                        if scrobble_key != last_scrobble_key:
                            last_scrobble_key = scrobble_key
                            threading.Thread(
                                target=scrobble_track,
                                args=(match["artist"], match["title"]),
                                daemon=True,
                            ).start()
                        if (
                            tracker.projection is not None
                            and scrobble_key != last_position_confirmation_key
                        ):
                            last_position_confirmation_key = scrobble_key
                            pending_epoch = tracker.epoch
                            next_retry = now + POSITION_CONFIRMATION_DELAY_SECONDS
                            log(
                                "One timing confirmation scheduled after "
                                f"{POSITION_CONFIRMATION_DELAY_SECONDS} seconds."
                            )
                        else:
                            pending_epoch = None
                    else:
                        log(f"Recognition discarded: {reason}.")
                        pending_epoch = None
            if failures >= MAX_RETRIES:
                log("Recognition retry limit reached; waiting for a new audio event.")
                pending_epoch = None

        if (source_state != "runout" and pending_epoch is not None
                and not worker.running and now >= next_retry):
            worker_epoch = pending_epoch
            recognition_cancel = threading.Event()
            worker.start(
                worker_epoch, cursor[0], selection, global_volume_threshold,
                SAMPLE_DELAY if failures == 0 else 0, recognition_cancel,
            )
        refresh_source()
        stop.wait(0.1)


def main_loop():
    global global_volume_threshold
    log("Vinyl Listener hybrid service started. Listening for turntable...")
    
    in_track_lock = False
    silence_seconds = 0
    next_retry_time = 0
    last_turntable_state = None
    failed_attempts = 0
    calibration_pending = False
    diagnostic_quiet_active = False
    last_track_diagnostic_time = 0.0
    last_click_diagnostic_time = 0.0
    timing_enabled = (
        TIMING_ASSIST_ENABLED and catalog_monitor is not None
        and network_audio_source is not None
        and SPEED_CORRECTION == 1.0 and not SPEED_SEARCH
    )
    if TIMING_ASSIST_ENABLED and not timing_enabled:
        log("Timing assist unavailable: requires Catalog, network audio, and unmodified Shazam samples.")
    timing_window = None
    def shadow_log(message):
        if GAP_SHADOW_ENABLED:
            log(message)

    gap_shadow = ShadowGapMonitor(shadow_log) if GAP_SHADOW_ENABLED or timing_enabled else None
    
    while True:
        if gap_shadow is None and (GAP_SHADOW_ENABLED or timing_enabled):
            gap_shadow = ShadowGapMonitor(shadow_log)
            if in_track_lock:
                gap_shadow = run_shadow_diagnostic(gap_shadow, "start", log)
        elif gap_shadow is not None and not GAP_SHADOW_ENABLED and not timing_enabled:
            gap_shadow = None
        turntable_on = is_turntable_on()
        
        if turntable_on != last_turntable_state:
            log(f"🎛️ Turntable switch ({TURNTABLE_ENTITY}) monitored state changed to: {'ON' if turntable_on else 'OFF'}")
            
            if turntable_on:
                calibration_pending = AUTO_CALIBRATE
                
            if not turntable_on and last_turntable_state is True:
                log("🛑 Turntable is OFF. Clearing MQTT track data.")
                clear_payload = {"title": "Idle", "artist": "Turntable", "album_art": IDLE_IMAGE}
                publish_now_playing(clear_payload)
                failed_attempts = 0

            last_turntable_state = turntable_on

        if manual_calibration_requested.is_set():
            try:
                global_volume_threshold = calibrate_noise_floor()
            except AudioSourceUnavailable as error:
                log(f"⚠️ Manual calibration deferred: audio source unavailable ({error})")
            else:
                manual_calibration_requested.clear()

        if not turntable_on:
            timing_window = None
            gap_shadow = run_shadow_diagnostic(gap_shadow, "reset", log)
            in_track_lock = False
            silence_seconds = 0
            diagnostic_quiet_active = False
            time.sleep(5)
            continue
            
        volume, rms = get_local_level()
        if volume is None:
            timing_window = None
            gap_shadow = run_shadow_diagnostic(gap_shadow, "source_unavailable", log)
            diagnostic_quiet_active = False
            time.sleep(0.1)
            continue

        if calibration_pending:
            if volume >= NEEDLE_DROP_FLOOR:
                try:
                    global_volume_threshold = calibrate_noise_floor()
                    calibration_pending = False
                except AudioSourceUnavailable as error:
                    log(f"⚠️ Automatic calibration deferred: audio source unavailable ({error})")
            time.sleep(0.1)
            continue

        observation_time = time.monotonic()
        if gap_shadow:
            gap_shadow = run_shadow_diagnostic(gap_shadow, "observe", log, observation_time, volume, rms)
        if timing_window is not None:
            if network_audio_source.generation() != timing_window.generation:
                log("Timing assist: audio stream changed; timing window cleared.")
                timing_window = None
            elif observation_time > timing_window.latest:
                log("Timing assist: timing window expired without a matching audio boundary.")
                timing_window = None
            elif in_track_lock and gap_shadow and gap_shadow.boundary_at == observation_time:
                status, record = catalog_monitor.snapshot()
                if boundary_matches(timing_window, status, record, network_audio_source.generation(), observation_time, True):
                    log("Timing assist: possible audio boundary near expected track end; requesting recognition.")
                    in_track_lock = False
                    silence_seconds = 0
                    diagnostic_quiet_active = False
                    timing_window = None
                elif status != "selected" or record != timing_window.record:
                    log("Timing assist: Catalog selection changed; timing window cleared.")
                    timing_window = None
        
        if in_track_lock:
            now = time.monotonic()
            peak_quiet = volume < global_volume_threshold

            if DEBUG_MODE and now - last_track_diagnostic_time >= 1.0:
                log(
                    f"📊 [AUDIO-LEVEL] peak={volume} rms={rms:.2f} "
                    f"threshold={global_volume_threshold} peak_quiet={peak_quiet} "
                    f"quiet_candidate_seconds={silence_seconds:.1f}"
                )
                last_track_diagnostic_time = now

            if volume < global_volume_threshold:
                silence_seconds += 0.1
                if not diagnostic_quiet_active:
                    diagnostic_quiet_active = True
                    if DEBUG_MODE:
                        log(
                            f"📉 [QUIET-GAP] beginning peak={volume} rms={rms:.2f} "
                            f"threshold={global_volume_threshold} "
                            f"quiet_candidate_seconds={silence_seconds:.1f}"
                        )
                if silence_seconds >= REQUIRED_SILENCE_SEC:
                    timing_window = None
                    log(f"🎵 Track gap detected ({REQUIRED_SILENCE_SEC}s of silence). Arming for next song.")
                    if DEBUG_MODE:
                        log(
                            f"🔓 [QUIET-GAP] re-armed peak={volume} rms={rms:.2f} "
                            f"threshold={global_volume_threshold} "
                            f"quiet_candidate_seconds={silence_seconds:.1f}"
                        )
                    in_track_lock = False
                    silence_seconds = 0
                    diagnostic_quiet_active = False
            else:
                if diagnostic_quiet_active and DEBUG_MODE:
                    now = time.monotonic()
                    if now - last_click_diagnostic_time >= 1.0:
                        log(
                            f"📈 [QUIET-GAP] peak/click interrupted timer "
                            f"peak={volume} rms={rms:.2f} "
                            f"threshold={global_volume_threshold} "
                            f"quiet_candidate_seconds={silence_seconds:.1f}"
                        )
                        last_click_diagnostic_time = now
                diagnostic_quiet_active = False
                silence_seconds = 0
        else:
            if volume >= global_volume_threshold:
                if time.time() < next_retry_time:
                    time.sleep(0.1)
                    continue

                gap_shadow = run_shadow_diagnostic(gap_shadow, "interrupt", log)
                if failed_attempts == 0 and SAMPLE_DELAY > 0:
                    log(f"⏳ Track start detected. Letting the intro play for {SAMPLE_DELAY}s before sampling...")
                    time.sleep(SAMPLE_DELAY)
                    
                debug_capture = DEBUG_MODE
                sample_file = "/share/debug_sample.wav" if debug_capture else "/tmp/sample.wav"
                
                log(f"🔊 Capturing fingerprint sample to {sample_file}...")
                timing_window = None
                selection_at_capture = catalog_monitor.snapshot() if timing_enabled else None
                generation_at_capture = network_audio_source.generation() if timing_enabled else None
                sample_start = time.monotonic()
                try:
                    captured = capture_audio_sample(sample_file)
                except AudioSourceUnavailable as error:
                    log(f"⚠️ Audio source unavailable; sample capture deferred: {error}")
                    if not debug_capture or not DEBUG_MODE:
                        cleanup_files([sample_file])
                    time.sleep(0.1)
                    continue

                if not captured:
                    if not debug_capture or not DEBUG_MODE:
                        cleanup_files([sample_file])
                    continue
                sample_end = time.monotonic()
                    
                recognition_file = sample_file
                corrected_file = None
                if SPEED_CORRECTION != 1.0:
                    corrected_file = "/share/debug_sample_corrected.wav" if debug_capture else "/tmp/sample_corrected.wav"
                    if resample_wav(sample_file, corrected_file, SPEED_CORRECTION):
                        recognition_file = corrected_file
                    else:
                        corrected_file = None
                        if DEBUG_MODE:
                            log("🐛 [DEBUG] Speed correction resample failed; using original capture.")

                result = asyncio.run(identify_hybrid(recognition_file))
                
                if result:
                    if catalog_monitor and hasattr(catalog_monitor, "resolve"):
                        catalog_monitor.resolve(
                            result["artist"], result["title"], result.get("isrc")
                        )
                    if timing_enabled:
                        selection_now = catalog_monitor.snapshot()
                        if network_audio_source.generation() != generation_at_capture:
                            log("Timing assist unavailable: audio stream changed during recognition.")
                        else:
                            timing_window, reason = create_window(
                                selection_now[0], selection_now[1], result,
                                sample_start, sample_end, time.monotonic(), generation_at_capture,
                            )
                            if reason:
                                log(f"Timing assist unavailable: {reason}.")
                            else:
                                log("Timing assist: provisional timing window armed; audio boundary required.")
                    recognized_at = datetime.now(timezone.utc).isoformat()
                    if DEBUG_MODE and catalog_monitor:
                        log_catalog_match(catalog_monitor, result, log)
                    art = get_album_art(result['artist'], result['title'])
                    payload = recognition_payload(result, art, recognized_at, catalog_monitor)
                    
                    log(f"🔥 NEW TRACK DETECTED via {result['source']}: {result['artist']} - {result['title']}")
                    publish_now_playing(payload)
                    
                    scrobble_track(result['artist'], result['title'])
                    
                    in_track_lock = True
                    gap_shadow = run_shadow_diagnostic(gap_shadow, "start", log)
                    silence_seconds = 0
                    diagnostic_quiet_active = False
                    last_track_diagnostic_time = time.monotonic()
                    failed_attempts = 0
                else:
                    failed_attempts += 1
                    if failed_attempts >= MAX_RETRIES:
                        log(f"❌ Failed to identify audio {MAX_RETRIES} times. Locking out until next track to save API credits.")
                        payload = {"title": "Unknown Track", "artist": "Unknown Artist", "album_art": IDLE_IMAGE}
                        publish_now_playing(payload)
                        
                        in_track_lock = True
                        silence_seconds = 0
                        diagnostic_quiet_active = False
                        last_track_diagnostic_time = time.monotonic()
                        failed_attempts = 0
                    else:
                        log(f"Audio detected but no metadata match found (Attempt {failed_attempts}/{MAX_RETRIES}). Cooling down 15s...")
                        next_retry_time = time.time() + 15
                    
                if not debug_capture or not DEBUG_MODE:
                    cleanup_files([sample_file, corrected_file])
                    
        time.sleep(0.1)

if __name__ == "__main__":
    signal.signal(signal.SIGTERM, handle_shutdown)
    signal.signal(signal.SIGINT, handle_shutdown)
    if CATALOG_ENABLED:
        try:
            catalog_monitor = CatalogSelectionMonitor(CATALOG_API_KEY, log)
        except ValueError as error:
            log(f"⚠️ Catalog connection disabled: {error}.")
        else:
            catalog_monitor.start()
    if FOCUSED_PLAYBACK_ENABLED:
        focused_main_loop()
    else:
        main_loop()
