# Copilot instructions: Vinyl Listener (HomeView Turntable project)

This is Brett's fork (BrettTanzer/vinyl_listener, upstream Thrasher2020/vinyl_listener), a Home Assistant add-on that listens to the turntable's A2D2 network stream, detects audio, identifies tracks and publishes Now Playing over MQTT.

## Start of every session
1. The project roadmap lives in the Catalog repo: `../vinyl_catalog/docs/PLAN.md` (open both folders in one VS Code workspace). Read it and work on the first unchecked Listener step unless Brett says otherwise.
2. Inspect this repo first: `git status`, `git branch --show-current`, `git log -5 --oneline`. Never discard uncommitted work without asking.

## End of every session
- Run the full test suite and update the Catalog PLAN.md checkboxes and Session log. Commit and push only with Brett's approval.

## Key facts
- main is the consolidated deployment source; read the version from vinyl_listener/config.yaml. Debug, gap-shadow, legacy timing assist and focused playback default off.
- Older branch tips are preserved in archive/2026-12-12 tags. Inspect actual Git state before changing it; do not assume an archived branch is active.
- A2D2 stream: http://192.168.4.33:8001/listen
- Identification: turntable on, detect audio/gaps, wait ~5 s, capture ~12 s, Shazam (optional AudD/ACRCloud fallback), publish via MQTT.
- The add-on runs on the HA Green. Do not deploy, restart services, or change playback or volume without Brett's approval.

## Rules
- Keep Listener and the working Music Assistant audio path. Detect needle down, wait for sustained music before recognizing, and keep monitoring while recognition runs.
- Anchor Shazam's offset provisionally at sample start, then project same-side track changes using the selected Catalog copy's durations. Preserve provenance internally but display track titles without certainty labels; invalidate stale or ambiguous projections. Offset semantics on this system and speaker delay remain unverified; do not hard-code the observed delay.
- Runout is audio-led. A conservative once-per-revolution click signal near the expected side end is worth incorporating, but silence or a projected end alone is not proof. Leave runout unknown when evidence is insufficient; do not automatically stop playback on an unverified signal.
- Source-time events are not speaker playback time. Buffered runout announcement/artwork timing failed a live test. Automatic pause after five speaker-output runout seconds and next-side auto-resume remain unimplemented; deliberate manual pause must win.
- Avoid additional providers, timing-learning schemes, competing detectors, and exploratory projects. Validate the focused path with automated tests and one prepared end-to-end test: confirm capture and audio before asking for needle drop.
- Peak-only gap detection is unreliable (chatter, clicks, quiet passages, live/gapless records, runout noise).
- Listener owns temporary captures (capturing, ready, identifying, then discarded/promoted/held/expired/failed). Permanent audio references belong to the Catalog; promotion is explicit.
- Never manufacture identification certainty.
- Never print, log, or commit credentials.
