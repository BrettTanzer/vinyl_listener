# Changelog

## [1.7.24] - 2026-12-16
### Fixed
- Suspend Catalog timing advancement during a quiet gap so the physical-boundary resume advances exactly one track instead of advancing once by estimated timing and again on gap completion.

## [1.7.23] - 2026-12-16
### Changed
- Advance an active Catalog projection after any completed five-second source/display gap, without requiring an unreliable provider offset to satisfy an 80% or expected-end window; Shazam recognition continues to confirm or correct the result.

## [1.7.22] - 2026-12-16
### Changed
- Treat a sustained source/display gap as a provisional track boundary when a Catalog projection is at least 80% elapsed and within 45 seconds of its expected end; Shazam confirms or corrects afterward.

## [1.7.21] - 2026-12-16
### Fixed
- Preserve the completed quiet-gap duration through the two-second music resume hold so sustained gaps can actually reconcile projection.
- Tighten sustained-gap reconciliation to at least 80% elapsed and within 45 seconds of the expected Catalog track end.

## [1.7.20] - 2026-12-16
### Fixed
- Reconcile an active projection at a sustained 10+ second source gap after at least 65% of the current track, avoiding long waits from unreliable provider offsets.

## [1.7.19] - 2026-12-16
### Added
- Allow a conservative periodic-click runout candidate after an ambiguous or unavailable track projection, requiring three consecutive candidate checks instead of two.

## [1.7.18] - 2026-12-16
### Fixed
- After a Catalog Copy match, display Catalog artist/title identity instead of provider-specific suffixes while preserving internal recognition ambiguity.

## [1.7.17] - 2026-12-16
### Changed
- Expand recognition normalization with Unicode/apostrophe, article, ampersand, punctuation, Catalog alias, and trailing-parenthetical variants; score the strongest Copy while preserving equal-result ambiguity.

## [1.7.16] - 2026-12-16
### Fixed
- Resolve common provider artist articles and trailing parenthetical mix/version qualifiers while retaining ambiguity between distinct catalog track versions.

## [1.7.15] - 2026-12-16
### Fixed
- Retain the last known Catalog selection while temporary selection or recognition-resolution requests time out.
- Label the configurable focused recognition sample length in Home Assistant.

## [1.7.14] - 2026-12-16
### Fixed
- Restore 12-second focused recognition samples after an 8-second Side B sample failed to match a previously recognized track.
- Add a Focused Sample Length option so 8- and 12-second captures can be compared without rebuilding the app.

## [1.7.13] - 2026-12-14
### Changed
- Start provisional projection immediately from the first recognized Catalog track even when Shazam omits an offset, using sample start as the clearly marked fallback.
- Re-anchor or replace that projection after the single 5-second confirmation if newer recognition disagrees.

## [1.7.12] - 2026-12-14
### Changed
- Shorten focused recognition samples from 12 seconds to 8 seconds so projected transitions are confirmed sooner.

## [1.7.11] - 2026-12-14
### Changed
- Shorten the single per-track timing confirmation delay from 30 seconds to 5 seconds after active music.

## [1.7.10] - 2026-12-14
### Changed
- Run one delayed Shazam confirmation per recognized track to correct the provisional position without continuous polling.
- Avoid duplicate scrobbles when a timing confirmation recognizes the same track again.

## [1.7.9] - 2026-12-14
### Fixed
- Request one fresh Shazam recognition after each projected transition so continuous audio is confirmed again.

## [1.7.8] - 2026-12-14
### Changed
- Allow an explicit provider `(Session N)` qualifier to anchor provisional same-side projection to the Nth duplicate occurrence.
- Preserve `timing_anchor_match: probable` so the timing remains visibly distinguished from exact/ISRC evidence.
- Continue blocking unqualified duplicate titles and ambiguous matches from projection.

## [1.7.7] - 2026-12-14
### Fixed
- Keep provider `(Session N)` duplicate matches as Probable and publish their uncertainty explicitly.
- Publish provisional track duration, position, source, and Shazam offset for exact timing diagnostics.

## [1.7.6] - 2026-12-14
### Added
- Use Shazam ISRC metadata as the strongest Catalog track match when available.
- Use explicit `(Session N)` qualifiers to select the Nth duplicate title provisionally; ordinary duplicate titles remain ambiguous.

## [1.7.5] - 2026-12-14
### Fixed
- Resolve and adopt the recognition-owned Catalog Copy before arming projection.
- Preserve recognized title and artwork when a new album resolution changes Catalog state.

## [1.7.2] - 2026-12-13
### Fixed
- Qualify periodic runout clicks at both 33 1/3 and 45 RPM instead of assuming 33 1/3 RPM.
- Merge threshold crossings within one 100 ms ringing burst before counting impulses; retain the ten-second window, periodic-chain and faster-pattern rejection gates.

### Added
- Gated candidates carry `runout_period_seconds` and an advisory `runout_speed_hint`. A possible 45-RPM pattern logs a reminder to check record speed, not a claim that the setting is wrong.
- These fields clear when source runout ends. This is source metadata/logging, not a spoken speed alert or verified platter-speed measurement.

### Deployment notes
- Local source only until separately approved deployment. Speaker-output alignment and automatic pause/resume remain gated; the working audio path is unchanged.

## [1.7.1] - 2026-12-12
### Fixed
- Return to Listening only after the existing conservative 20-second position reset, not ordinary quiet gaps; retain a source Runout candidate across extended quiet.
- The matching metadata proxy 1.3.3 retains track/album metadata through quiet gaps and source runout, rather than displaying Listening before speaker-output timing is known.

## [1.7.0] - 2026-12-12
### Added
- Opt-in focused network-audio monitoring during recognition, Catalog-timed track projection, and independent source activity.
- Conservative source-side runout candidates and timestamped source heartbeats; neither is a speaker playback clock.
- Calibration safeguards and regression tests for recognition, projection, source state, and MQTT continuity.

### Deployment notes
- Debug logging, gap shadow diagnostics, legacy timing assist, and focused playback remain off by default.
- Existing HA options survive updates. Set `debug_mode: false` explicitly when updating an installation that enabled verbose diagnostics.
- Buffered speaker alignment and automatic runout pause/resume are not implemented. Do not schedule speaker actions directly from source-side runout events.

## [1.6.7] - 2026-12-05
### Fixed
- Handle Paho MQTT reason codes without crashing the connection callbacks.

## [1.6.6] - 2026-12-05
### Fixed
- Close each Shazam client after recognition to avoid leaking aiohttp sessions across event loops.
- Retry MQTT connections asynchronously after startup and republish discovery and the latest retained state after reconnecting.

## [1.5.1] - 2026-09-22
### Fixed
- Auto-calibrate now fires on needle drop (not turntable power-on); added `needle_drop_floor` option.

## [1.5.0] - 2026-09-21
### Added
- Turntable speed correction (resample) to fix pitch-shifted vinyl recognition.
- Optional speed search that brute-forces pitch variants via Shazam (free).
- AudD as an additional recognition backend (free tier) before ACRCloud.

## [1.4.4] - 2026-08-20
### Removed
- AcoustID removed.

## [1.4.3] - 2026-08-20
### Added
- API debug enabled with debug toggle.

## [1.4.2] - 2026-08-19
### Changed
- Code cleanup.

## [1.4.1] - 2026-08-19
### Added
- AcoustID free music match search added.

## [1.3.3] - 2026-08-19
### Changed
- Code cleanup

## [1.3.3] - 2026-08-19
### Added
- Debug option so you can listen the the samples to ensure they are clean/undistorted

## [1.3.2] - 2026-08-18
### Added
- Manual manual volume threshold
- Ability to trigger auto-caibration

## [1.3.1] - 2026-07-30
### Changed
- Silence seconds now more granular (0.1s) 

## [1.3.0] - 2026-07-28
### Removed
- Removed extended ACRCloud logging.

## [1.2.9] - 2026-07-28
### Added
- Sample delay added.

## [1.2.8] - 2026-07-28
### Fixed
- Max Retries error
  
## [1.2.7] - 2026-07-27
### Added
- Configuration cleanup.

## [1.2.6] - 2026-07-27
### Added
- Added max retries for ACRCloud API for single track.

## [1.2.5] - 2026-07-27
### Added
- Fix ACRCloud API drain if song not recognised.

## [1.2.4] - 2026-07-27
### Added
- Logging added.

## [1.2.3] - 2026-07-27
### Added
- Logging added.

## [1.2.2] - 2026-06-11
### Added
- Last.FM fallback if album art not found on iTunes and API key for Last.FM exists.

## [1.2.1] - 2026-06-10
### Added
- English translations

## [1.2.0] - 2026-06-10
### Added
- Last.fm integration for automatic track scrobbling.
- Dynamic auto-calibration feature to sample ambient noise and set the volume threshold automatically when the turntable is turned on.
### Changed
- Replaced the hardcoded volume threshold with a dynamic variable managed by the auto-calibration system.

## [1.1.3] - 2026-06-10
### Added
- Custom idle image for Now Playing.

## [1.1.2] - 2026-06-10
### Fixed
- Resolved an issue where MQTT retained the last track data indefinitely; sensors now wipe to "Idle" when the turntable turns off.

## [1.1.1] - 2026-06-10
### Added
- Custom icon and banner logo for the Home Assistant UI.

## [1.0.9] - 2026-06-10
### Added
- User-configurable silence gap parameter for track detection.
### Changed
- Implemented regex validation for the `turntable_entity` configuration to ensure valid switch domains are used.

## [1.0.6] - 2026-06-10
### Fixed
- Added `libasound2-plugins` and forced ALSA to route through the Home Assistant PulseAudio socket, resolving "No such device" microphone hardware errors.

## [1.0.0] - 2026-06-10
### Added
- Initial release.
- Hybrid local Shazam and ACRCloud audio fingerprinting.
- Auto-discovery payload for automatic MQTT sensor creation in Home Assistant.
