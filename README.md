# Vinyl Listener
Vinyl Listener for Home Assistant A high-precision vinyl identification app.

Features
Hybrid Identification: Attempts free local identification using Shazam first. Only falls back to ACRCloud if the track is not found, saving you API calls. You get 100 calls a day for the free level of ACRCloud.

Silence Detection: Automatically arms itself after the gap between tracks, preventing unnecessary API spam.

Automatic Album Art: Fetches high-res metadata and artwork via the iTunes API.

Installation
Add this repository to the Repositories in Apps.

Install the app.

# Configuration: 

Enter your MQTT details.

Audio Source Mode defaults to `network_stream`, using `http://192.168.4.33:8001/listen`. Make sure the Vinyl Listener add-on can reach the stream URL. Set `audio_source_mode` to `local_audio` to use the original `arecord` capture mode instead.

Optional - Enter your ACRCloud API keys in the add-on configuration tab. (Identification works for free without them using Shazam).

Upon launch the add-on will create three sensors : 

sensor.vinyl_listener_vinyl_album_art

sensor.vinyl_listener_vinyl_artist

sensor.vinyl_listener_vinyl_title


For `local_audio` mode, a Behringer UCA222 USB Audio Interface is recommended.

Link : https://www.amazon.co.uk/dp/B0023BYDHK?ref=ppx_yo2ov_dt_b_fed_asin_title&th=1

App will react to a switch - in my instance it's the turntable power. This prevents it from running all the time for no reason.

You can set the silence gap also (default 2s)

Listener messages and Python logging warnings include an ISO 8601 timestamp
with the container's local time zone offset. Multiline log entries have a
timestamp on each line. Output written directly to stderr (such as an
uncaught Python traceback) is not formatted by the Listener logger.

With debug mode enabled, successful Shazam results log the first match's raw
offset when available. It is not yet used to estimate playback position or
control track detection.
