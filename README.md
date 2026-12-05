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

MQTT connects asynchronously and retries if the broker is unavailable at
startup or disconnects. On reconnection, the Listener re-sends discovery
configuration and its latest retained Now Playing state.

With debug mode enabled, successful Shazam results log the first match's raw
offset when available. It is not yet used to estimate playback position or
control track detection.

## Optional Vinyl Catalog connection

The debug build can monitor the playback copy selected in the local Home
Assistant Vinyl Catalog app (`local_vinyl_catalog`). Enable `catalog_enabled`
and set `catalog_api_key` to the same secret as Catalog's `listener_api_key`.
Generate a unique secret from at least 32 cryptographically random bytes,
encoded as URL-safe base64 without padding (letters, digits, `_` and `-`).
Keep it private and configure it through the two apps' password fields.

This connection uses HTTP on Home Assistant's internal app network: the secret
limits access to the selection endpoint, but traffic is not encrypted against
an observer on that network. Do not expose the Catalog port to the LAN. The
returned record includes copy details as well as track and timing data.

The Listener checks the selection in the background every 15 seconds and logs
connection, selection, and error state changes. A failure clears the cached
selection and does not interrupt normal audio recognition. With debug mode on,
recognized title and artist metadata are compared with the current selected
tracklist. A single text match is only a possible match, not proof; duplicate,
missing, or conflicting evidence stays unresolved. Track credits marked
`primary` override the album's primary artist; songwriter and other credits
are not treated as performers. The comparison does not influence
identification, track transitions, pressing refinement, or audio playback.
For a unique possible match, debug logs also show the available verified,
catalog, or printed duration (in that order). This reference is not an
estimate of current position or end time, and is not reported for ambiguous
matches. Recognition offsets are not used.

## Experimental gap shadow diagnostics

Set `gap_shadow_enabled` to enable diagnostic logs; it defaults off and does
not require `debug_mode`. After a successful recognition, the shadow monitor
uses the median of ten approximately one-second RMS observations as a
provisional music baseline. It looks for a drop below 30% that stays below 45%
for two seconds, then a rise to 45% held for one second. Peak clicks alone do
not reset it; missing observations interrupt its holds. Recognition capture
and other blocking work can cause gaps in observations.
For local audio, the existing capture path reports a recording failure as zero
levels, so the shadow monitor cannot distinguish that failure from silence.

The monitor logs only possible quiet and boundary candidates. It does not
control the existing detector, identification, MQTT, or playback, and does not
detect runout or publish audio-present state. The baseline, thresholds, and
holds are experimental: a quiet passage or runout may resemble a gap, and the
collected sparse observations cannot establish accuracy or false-positive
rates.
