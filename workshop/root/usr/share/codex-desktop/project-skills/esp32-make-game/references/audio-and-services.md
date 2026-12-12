# Audio and optional services

Read this when the game needs PCM music, producer timing, saves, achievements,
resource sidecars or dice accessories. Keep hardware ownership and game callback
lifecycle with Console OS.

## Parallel sound/music deliverable

For a workshop build, read [the shared workflow](../../tutorial-studio/references/workflow.md). The coordinator supplies the confirmed intent, event/state names, audio module/asset paths, native format/budget and acceptance checks before dispatch. Implement sound/music while the graphics/animation lane works; each lane owns separate files, and shared manifests/headers have one integration owner. Use tones or bounded native PCM for the agreed effects/music; no cloud music generator or runtime codec is implied. Preserve licensed/original source/provenance for samples.

Test cues/music without a per-frame restart, bounded overlap/backpressure, pause/resume, retry, win/loss when present, and stop/exit cleanup. Clear scheduling and call the supported stop API so no stale cue survives re-entry. Record actual interactive host listening separately from scheduling/unit tests; the workshop headless capture helper has no audio service. Missing listening leaves audible quality pending, and host success never proves Tab5 speakers. The coordinator integrates and runs serialized mission checks/previews after all source writers finish.

## Compose music, not a repeating placeholder

When the game calls for music, the sound lane composes an original piece that
fits the saved theme and pace. Reuse the child’s preferences; do not start another
interview about music theory. A two-to-four-note ostinato with the same rhythm
forever is not a finished soundtrack. Do not randomly pick notes or borrow a
recognizable commercial game melody.

Start with a key, tempo and groove. Make a singable four-to-eight-bar motif with
rests and a response phrase, then a contrasting B section and a satisfying return.
For continuous play, aim for at least 16–32 bars (roughly 30–60 seconds depending
on tempo) before the whole arrangement repeats. Vary the second pass with a fill,
a different ending, a quieter section or a layer change. Duration alone is not
quality: each phrase needs shape and breathing room. A brief title, victory or
failure jingle can be shorter and should resolve instead of looping.

Use a few intentional timbres: a soft lead, bass and restrained rhythm where the
actual API and CPU/memory budget support them. Give synthesized notes short
attack/release envelopes so they do not click. Avoid an unbroken shrill square
wave, constantly busy arpeggios or random drums. Keep music below important game
cues and leave headroom for simultaneous effects; laptop volume may be 110%.
Use a musical cadence or a tested seamless loop boundary, not an abrupt cut.
Pause on pause, stop on exit, and give win/loss their own transition. Do not
restart the whole track on every game event.

Read the real header before choosing polyphonic PCM or sample playback.
`p4_game_play_tone()` may be appropriate for short effects; do not assume it can
layer a complete arrangement. If supported streaming cannot be integrated
reliably within the version’s budget, compose a quieter, varied single-voice
melody with rests and state-aware sections rather than adding a constant drone.
Implement only the agreed useful sound scope; preserve mute/quiet preferences.

Review the actual rendered audio through at least a complete A/B/return and the
loop seam, with representative gameplay cues. Listen for repetition, harshness,
clipping, clicks, muddy overlap and distracting volume. Ask the independent
verification lane to critique the arrangement, not merely confirm that samples
exist. If playback is unavailable, record that limitation and keep listening
pending; a waveform, source inspection or passing scheduling test cannot prove
that music sounds good. Never call it “SNES quality” based on synthesis alone.

## Test the sound against the action

Choose one event unique to the game and share its name and timing with the animation lane. Trigger a cue on the change of state, align the attack with contact and make the result readable muted. Give feedback priority over the backing phrase. Leave room in the mix with short envelopes and reduced music level during an important cue. Keep the music clock running through that gap. For PCM, index the phrase by sample position so a slow frame cannot change the pitch or tempo.

Trace several seconds across a phrase boundary. Hold an input, repeat the action, miss, win and retry. Check onset count, bounded queueing, cleanup and the seam. Listen for clicks, masking and fatigue when playback is available. On a remix compare the same inputs with the checked parent and preserve its sonic identity unless a change was requested.

## OS-owned audio scheduling

Use both P4 cores through OS-owned services, as described in
`docs/GAME_PERFORMANCE.md`. Games submit bounded PCM/tone commands; the Tab5
shared core-1 audio worker handles mixing/output while the foreground core runs
the game. Never create private tasks or move cartridge callbacks to another
core. Measure producer jitter and backpressure; a successful synth test alone
does not prove continuous device audio.

## Optional service contracts

Use the public APIs for optional saves, achievements, resource sidecars and
dice accessories when the design needs them. See `docs/GAME_STARTERS.md` and
the corresponding Game SDK section before adding a service. Neither `storage`
nor `save` gives a game a filesystem path; missing optional capabilities need
an honest fallback.

For simple sound, request `audio-tone` and call `p4_game_play_tone()`. For a
software mixer, request `audio-stream`, declare
`P4_GAME_CAP_AUDIO_STREAM`, and submit 1–256 frames of signed 16 kHz PCM16
stereo with `p4_game_submit_pcm16_stereo()`. The host copies accepted blocks
into bounded OS-owned buffering. Read
`P4_GAME_AUDIO_STREAM_BUFFER_FRAMES` in
`components/p4_game_api/include/p4/audio.h` and
[the current audio scheduling contract](../../../../docs/GAME_PERFORMANCE.md)
for capacity and producer timing. Drop/degrade a rejected block and never
busy-wait in a callback.
