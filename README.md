# Vinyl Listener
Vinyl Listener for Home Assistant A high-precision vinyl identification app.

The consolidated `main` source is 1.7.11. Experimental branch tips are
preserved under `archive/2026-12-12/` tags; `main` is the development and
deployment source.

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

`debug_mode` defaults to `false` in both add-on options and runtime loading.
Normal operation does not dump provider JSON responses. Gap-shadow
diagnostics, legacy timing assist, and focused playback are separate opt-ins,
also off by default. The MQTT-discovered **Debug Diagnostics** switch controls
verbose debug and gap-shadow diagnostics together without a restart; the last
switch command is retained by the MQTT broker across Listener restarts. Broker
restart persistence depends on its configuration. With no retained command,
the existing saved options remain independent and the switch reports on if
either is enabled; toggling it then changes both together.
Updating an existing HA app preserves its saved options. Basic lifecycle,
state-change and error logs remain available when the switch is off.

Debug mode also retains recognition samples in `/share/debug_sample.wav` and,
when speed correction is used, `/share/debug_sample_corrected.wav`. Turning
debug off does not delete samples already retained; a capture in progress
when debug is turned off is cleaned up when it finishes.

Recognized MQTT messages also include `recognized_at` (UTC), the Catalog
connection status, the comparison outcome, and the selected copy ID at
recognition time. These fields are exposed as attributes on the title sensor.
The timestamp and comparison are snapshots, not proof that the track is still
playing or that the same copy is still selected; reconnection does not refresh
the recognition time. Idle and unknown-track messages do not claim a match.
The Catalog repository's metadata proxy can consume the timestamped title
snapshot; that optional bridge does not turn recognition into verified
speaker playback position.

With debug mode enabled, successful Shazam results log the first match's raw
offset when available. The optional timing assist below uses it only as a
provisional recognition hint, not as a verified playback position.

## Optional Vinyl Catalog connection

The Listener can monitor the playback copy selected in the local Home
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
connection, selection, and error state changes. After recognition it asks
Catalog to resolve the artist and title to one owned Copy; this recognized Copy
becomes authoritative without requiring a manual selection. A failure or
unresolved match keeps the recognized title and artwork but disables Copy-based
projection. With debug mode on, recognized title and artist metadata are
compared with the resolved tracklist. A single text match is only a possible
match, not proof; duplicate,
missing, or conflicting evidence stays unresolved. Track credits marked
`primary` override the album's primary artist; songwriter and other credits
are not treated as performers. The comparison by itself does not influence
identification, track transitions, pressing refinement, or audio playback.
When Shazam supplies an ISRC stored on a Catalog track, that recording
identifier takes precedence over display-title differences. Otherwise an
explicit provider title suffix such as `(Session 1)` identifies the
corresponding duplicate occurrence as Probable. That narrow form may anchor
provisional same-side timing, with `timing_anchor_match: probable` preserving
the uncertainty. Unqualified duplicates remain ambiguous and cannot project;
all projection still requires a match and duration. If the provider omits an
offset, projection begins at the sample start and records
`timing_offset_assumed: true`; a later confirmation can replace that anchor.
For a possible or probable match, debug logs also show the available verified,
catalog, or printed duration (in that order). This reference is not an
estimate of current position or end time, and is not reported for ambiguous
matches.

## Focused playback (limited live validation)

`focused_playback_enabled` defaults off, preserving the existing Listener.
When enabled, it requires `network_stream`; Catalog must also be enabled and
a copy selected for track projections. The selected copy must have a unique
possible or provider-qualified probable match and usable durations. Missing
or ambiguous data leaves the identified title without inventing a position.

The network stream is monitored while recognition runs in a separate worker.
Two seconds of sustained audio start recognition; a mostly quiet sample is
rejected before it reaches a provider. The existing capture length, initial
delay, provider settings, and retry limit still apply. The mode uses the
configured manual threshold even when `auto_calibrate` is set: automatic
calibration after a needle drop can sample music. The manual calibration
button remains available, but its result is not automatically verified.

A Shazam offset provisionally anchored at the start of the sample and Catalog
durations schedule estimated same-side titles. For each recognized track,
Listener schedules one delayed confirmation sample 5 seconds later to replace
the provisional position with fresher evidence. A projected transition also
gets one confirmation attempt. The metadata proxy displays
recognized and projected titles without certainty labels; provenance remains
available internally. A negative Shazam offset no larger in magnitude than
the sample duration is treated as zero for projection. A missing offset also
uses zero optimistically and is marked as assumed; offsets more negative than
the sample duration still do not establish a position.
The code invalidates projections when the selection or audio stream changes,
and does not move to the next side. An audio resumption after a quiet gap
away from the expected transition requests a fresh identification. A gap
near that transition is treated as part of normal playback; a needle drop
there can therefore be missed. Twenty seconds of quiet clears the projected
position; quiet music can also cause that reset.

Focused mode also publishes `source_state` and `source_updated_at` on the
existing retained Now Playing topic, with a discovered Vinyl Source State
sensor. States are `listening`, `music`, `quiet`, `runout`, `off`, and
`unavailable`; they describe source activity, not the MA player transport or
the physical needle position. Five seconds below the absolute activity gate
or 30% of the music baseline changes the display state to `quiet`. Two
seconds of returning activity restore `music`. This display hold does not
shorten the existing 20-second position reset or stop playback.

Ordinary `quiet` gaps retain the track/album display in the metadata proxy.
After the existing 20-second quiet reset loses needle position, the source
returns to `listening` unless it is already in `runout`. This is the approved
conservative needle-lift proxy, not a physical lift sensor: a sufficiently
long silent passage can still reset position.

Source state is refreshed every 10 seconds, without changing recognition
or projection timestamps. The source sensor expires after 30 seconds without
a message. The metadata proxy can reject a source snapshot older than 30
seconds, including a stale retained payload republished after reconnect.
Manual pause remains a separate HA switch; source activity never clears it.
These source-display changes were deployed on 2026-12-12. HA reports
`listening` with fresh heartbeats while Brett reports no music; needle,
quiet/resumption and receiver artwork transitions still need live testing.

Near the estimated end of the last track, repeated approximately 1.8-second
clicks during quiet audio can publish a `runout_status` of `candidate` on the
title sensor. This is not confirmed runout, and it does not stop or change
playback. Local 1.7.2 also supports the approximately 1.33-second period at
45 RPM and merges crossings within a 100 ms ringing burst into one impulse.
It retains the ten-second window, side-end/relative-level gates, consecutive
checks and faster-pattern rejection. Other speeds, click-free runout, quiet
music, and the sample-start offset have not been validated on this setup.
No fixed HomeView delay is
applied. Enable the mode only as part of an approved deployment and prepared
end-to-end test.

The existing HA runout announcement uses the transition to
`runout_status: candidate`. Source heartbeats retain that attribute while
runout persists, so they do not create a fresh announcement edge. Returning
music clears it. The automation remains guarded by turntable-on, manual
pause off, and the HomeView player playing; no second announcement mechanism
is added to the Listener.

The runout recognition change cancels an active network sample capture
and blocks new recognition while the source reports `runout`, without stopping
source monitoring. Returning music can request recognition again. A provider
request already in progress cannot necessarily be interrupted; its result is
discarded and it can delay the next recognition. The change was deployed and
live-tested on 2026-12-13: no new recognition was observed in the checked
runout logs, and recognition resumed after the next side began. Cancellation
of an already-running capture was covered by automated tests, not that live test.

Local 1.7.2 adds `runout_period_seconds` (average spacing in the qualifying
chain) and an advisory `runout_speed_hint` (`33_1_3_rpm` or `45_rpm`) to gated
candidates. A possible 45-RPM pattern logs a reminder to check record speed.
Neither field proves platter speed or says that a valid 45-RPM record is
being played incorrectly. They persist through candidate heartbeats and clear
on music/off/unavailable source states. This is metadata/logging, not a new
spoken speed alert; expected physical-record speed and UI wiring are not
implemented.

On 2026-12-12, the deployed Listener reported one runout candidate during
the Bette Midler retest. Offline replay at 44.1 kHz stereo reproduced the
event about 15 seconds after low-level repeating groove noise settled,
with no runout event during that recording's music. The raw click detector
also matched two isolated seconds of music in a different recording:
its output alone is not permission to stop playback. The existing
side-end and relative-level gates remain necessary.

The 2026-12-12 end-to-end test confirmed recognition, the projected Friends
title, and manual pause/artwork/resume, but the source-side announcement and
Listening cover arrived before the speaker finished the song. Buffered output
alignment remains unresolved. Five seconds of delivered speaker runout before
automatic pause, followed by automatic next-side resume, is requested but not
implemented. Manual pause must remain authoritative. Do not enable a
source-event timer as a substitute for that missing output alignment.

On 2026-12-13, separately approved 60-second source captures confirmed that
the old qualifier rejected a 45-RPM runout pattern and intermittently rejected
33-RPM runout because ringing was counted as extra impulses. Local 1.7.2
qualifies both recordings on every check after its unchanged ten-second
warm-up. Full saved Listener replay preserves the original single runout
event, and 84 Listener tests pass. These are offline source validations;
the correction is not yet deployed and speaker timing remains unverified.

## Legacy experimental timing-assisted recognition

Automatic calibration samples audio after a detected needle drop; if music is
already playing, its threshold may be too high. Calibration rejects a threshold
at or above the 16-bit full-scale peak and logs that it kept the previous
threshold (the configured manual threshold after startup). This safeguard does
not validate lower thresholds. Manual calibration with the needle lifted can
restore a usable threshold, but its suitability for groove noise is unverified.

`timing_assist_enabled` applies only to the legacy mode and defaults off. With Catalog connected, network audio,
speed correction set to 1.0, and speed search disabled, a successful Shazam
identification may arm a provisional track-end window. It needs a unique
possible match against the selected copy and a usable track duration and
offset. The window allows for the offset referring to any point in the captured
sample, plus five seconds on either side; the offset's actual semantics have
not yet been verified.

Only an RMS-based quiet-and-resume boundary inside that window requests another
recognition. Timing alone never changes a track title; the existing Shazam
result remains the last identified track until a new recognition succeeds.
Changed or unavailable Catalog data, audio-stream reconnection, invalid timing,
or a late response prevents use of the hint. The normal detector remains
available. This experiment may miss gapless transitions or produce extra
recognition requests for quiet passages; it does not change the audio path or
compensate for HomeView buffering.
This does not replace the existing needle-drop detector or publish a playback
position; reliable detection of every needle drop remains unverified.

## Experimental gap shadow diagnostics

Use the Debug Diagnostics switch to enable diagnostic logs; the saved
`gap_shadow_enabled` option also enables it at startup when no retained
switch command exists. After a successful recognition, the shadow monitor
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
