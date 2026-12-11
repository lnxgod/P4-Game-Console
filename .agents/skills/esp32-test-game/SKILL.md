---
name: esp32-test-game
description: Play, smoke-test, diagnose, and tune native P4 Console OS Game API games on the development Mac with the repository SDL3 host runner. Use when Codex needs to preview a game before a firmware build or flash, iterate on movement, difficulty, controls, touch regions, drawing, lifecycle, or tone audio, run sanitizer-backed local checks, or explain which results still require the ESP32-P4 tablet. Do not use this runner for legacy Doom or as a substitute for guarded on-device acceptance.
---

# ESP32 - Test Game

Use the repository host runner to shorten the edit-play-tweak loop while
linking the selected game's real C sources against the shared Game API.

## Load the local contract

Read `AGENTS.md`, `docs/GAME_SDK.md`, the target `games/<slug>/game.json`, and
the target source before testing. Also use `$esp32-make-game` when
changing game code or its manifest.

Require a `p4-native-elf-v1` manifest with API version 1, a valid entry symbol
and C sources under `games/<slug>/src/`. New generator drafts use
`enabled: false`; pass `-DP4_ALLOW_DRAFT_GAME=ON` to the local runner to preview
one without publishing it in the catalog. `make play-game` already selects
that draft option. Never bypass unknown-format, invalid-symbol or missing-source
checks; enable a finished game only when ready for validated packaging.

## Run the fast loop

From the repository root, configure and run the sanitizer-backed headless
smoke test first:

```sh
cmake -S tools/p4-game-host -B build-host/play-space_invaders -G Ninja \
  -DP4_GAME=space_invaders -DP4_ALLOW_DRAFT_GAME=ON
cmake --build build-host/play-space_invaders
ctest --test-dir build-host/play-space_invaders --output-on-failure
```

Replace `space_invaders` with the manifest directory slug. Do not add a
per-game runner or copy game sources into `tools/`; the generic target must
compile the real sources in place.

Start interactive play only when a visible desktop session is available:

```sh
make play-game GAME=space_invaders
```

Use arrows or WASD for movement, Space or Z for A, X or Shift for B, Enter or
P for Start, and Escape, Backspace, or Q for Back. Use mouse clicks to exercise
the standard tablet touch regions. Quit the window before rebuilding, then
repeat after each meaningful gameplay change.

## Compare a revision

Replay a case that distinguishes the requested change from the parent, plus a case that should stay the same. Inspect real frames before, during and after the changed action. Include a held control, a miss, pause, retry and reentry when applicable. Listen through the music loop with competing effects and check the muted version for the same essential cues. Record the version, inputs, expected and observed results and any missing device or audio evidence. For a [Weekend remix](../weekend-workshop/SKILL.md), verify the parent is still playable and unchanged.

## Tune from observed behavior

Ask what feels wrong only after the user has a playable build. Translate the
feedback into a narrow source change, such as movement speed, fire cadence,
enemy timing, collision bounds, score pacing, colors, touch behavior, or tone
duration. Preserve bounded state and Game API ownership rules.

After each change:

1. Rebuild and run the headless CTest smoke.
2. Reopen the interactive runner and exercise the changed behavior.
3. Check Start and Back, edge movement, rapid button presses, mouse/touch
   regions, restart behavior, and audio when relevant.
4. Run the target's focused host tests when present, then run
   the wider `make game-sdk-host` only when a shared API/package change warrants
   it; use the selected board's normal build dependencies for firmware.

Treat a sanitizer error, nonzero exit, invalid manifest, frozen game loop, or
failure to return on Back as a local test failure. Fix it before an ESP-IDF
build unless the user explicitly asks only for diagnosis.

## Inspect high-resolution presentation

Follow `docs/GAME_ART.md`. Every maintained Tab5 game must render directly at
768x480 RGB565. Verify required `video-highres` in the manifest and required
`P4_GAME_CAP_VIDEO_HIGH_RES` in the compiled C descriptor, then inspect the
actual selected framebuffer dimensions. A
320x200 render, per-title OS downgrade or enlarged completed low-resolution
frame fails native presentation acceptance. Route a mode mismatch through
**Fix Console** before adapting textures to the wrong resolution.

Inspect native-size opening, active play, pause and results. Check paths,
actor/obstacle/pickup/hazard silhouettes, quiet background textures, overlapping
effects, text bounds, selected states and sprites at screen edges. The SDL
runner selects its surface from the compiled descriptor; a large window alone
does not prove native detail. Test canonical 320x200 touch hit regions against
the visible controls. Record asset bytes and cartridge size. Preserve bounded
legacy fallback/stride tests as compatibility evidence only.

For a device claim, require `CARTRIDGE_START ... surface=768x480`, exact package,
OS and unit bindings, and an active-play capture/readability review on that
unit. For multiplayer, verify both host and guest surfaces. An install receipt,
optional capability or scaled screenshot cannot close that gate. Keep device
readability and cadence pending when only host evidence is available.

Follow the canonical [ESP32-P4 performance contract](../../../docs/GAME_PERFORMANCE.md)
for native-resolution CPU benchmarks, deliberately active movement/drag traces,
changed-frame checks and exact artifact bindings. Review real motion, timers
and audio in the SDL runner; its FPS title and Mac CPU results cannot establish
the actual-device 30 FPS release floor. Report limited or idle trace coverage.

## Always check smooth scrolling and resource use

Apply the shared [smooth scrolling and P4 resource contract](../../../docs/GAME_PERFORMANCE.md)
to every scrollable menu/playfield. Exercise first contact, fast/slow drag,
release/glide, reversal, endpoints and touch-to-stop while preserving tap/actions
and layout. Use deterministic cadence and pixel/guard tests for the changed
boundary, plus interactive motion review. A static surface needs no added scroll.

Check the implementation's plan for relevant resources and useful work on both
P4 application cores through joined OS services. For device qualification,
record actual core/accelerator use and separate input, render, submission/pacing,
glide and cold-cache metrics as defined in that contract. Near-60 panel-rate
scrolling is required independently of the game's 30 FPS floor. Host threads,
SDL FPS and an upload cannot prove it; leave unmeasured device checks pending.

## Hand off the local result

Before handing a changed game to the firmware workflow, report:

- the exact game slug and source revision or content hash tested;
- the headless CTest command and result;
- who performed the interactive play and which controls, touch regions,
  lifecycle paths, and audio behavior they actually exercised; and
- every behavior still pending on the physical tablet.

Use `local-play-tested` only after interactive play is explicitly confirmed.
Use `host-tested` for automated sanitizer/unit success without implying that a
person played the game. Require confirmed interactive play before a routine
gameplay installation. An explicitly requested diagnostic device installation
may follow `$esp32-add-game` after applicable host checks; record missing play,
keep scaffolds disabled, and label the unplayed result as a candidate. Never
bypass sanitizer, invalid manifest/ELF/package or lifecycle failures, or treat that
installation as release qualification.

## Keep acceptance claims honest

For a multicore service change, follow `docs/GAME_PERFORMANCE.md`. The maintained
Tab5 candidate keeps game/update/render on core 0, PPA presentation on core 1 at
priority 2, and native audio output on core 1 at priority 4. Console OS owns
exactly two native PSRAM framebuffer leases. Read the supplied pixel pointer
and stride each frame; they may change on every frame. Render the complete
current frame, never cache the pixel pointer across callbacks, and leave a
committed source immutable until backend consumption. Preserve bounded
admission, backpressure, reuse fences and drained/joined teardown before freeing
OS-owned buffers/context or returning display ownership to the launcher.
The native backend retains only OS-owned callbacks and pixel buffers, so
cartridge unload does not invalidate an in-flight frame. A failed join
retains the worker and its resources until safe shutdown. Synchronous
recovery preserves
direct 768x480; never add a low-resolution fallback.

Test rotating leases, source lifetime, concurrent producer/consumer work,
backpressure, stop/restart and failure paths with race detection where available.
On the exact OS/package/unit, record actual core IDs/priorities, completed-backend
frame intervals and concurrent stage timing showing game/update/render work
overlapping presentation. Keep accepted submissions, backend completions and
physical scanout evidence distinct. Include queue/backend timeouts, hard errors,
audio queue rejections, underruns, clipping, write failures and stack reserve.
Exercise busy play, title/ready, pause and results, plus synchronous native
recovery. Worker creation and host tests leave achieved device 30 FPS and
readability pending; this implementation remains a candidate until measured.

Local play can validate game rules, RGB565 drawing through the shared API,
normalized keyboard and mouse input, lifecycle behavior, tone-mixer requests,
and common memory or undefined-behavior failures.

Local play cannot validate ESP32-P4 performance or memory pressure, MIPI-DSI
panel output, physical GT911 touch, factory-speaker acoustics, USB host input,
power behavior, flash safety, or launcher integration on the tablet. Never
convert local success into hardware acceptance or permission to flash. Use the matching board's guarded install/acceptance route:
`$esp32-elecrow-test` for its exact Elecrow target, the Waveshare platform
skill for Waveshare, and `$esp32-fix-console` with
`docs/boards/M5STACK_TAB5.md` for Tab5.

For multiplayer changes, also use `$esp32-multiplayer` and the
selected game's two-instance session harness. This single-game SDL runner does
not provide a real Host/Join link or prove two-console synchronization.

Legacy Doom does not implement the reentrant Game API and is outside this SDL3
runner. Use its pinned `make doom-smoke WAD=/absolute/path/to/freedoom1.wad`
host proof where applicable, then follow the separate guarded tablet route.

## Retest the delivered source closure

After isolation, cherry-picking or preparing a push, rebuild and benchmark in
the checkout that produces the cartridge. Matching game source files is not
enough: fingerprint the linked shared drawing/presentation code, headers,
cartridge runtime, assets and compiler flags as well. Do not carry a fast Mac
result from another checkout onto a package containing older raster helpers.
The exact final source closure must pass the SDL and focused checks again.

For fixed-step action, test frames shorter than one physics tick, reversals,
pause, respawn and early network snapshots; a retained Q8 position alone does
not prove continuous presentation. Perspective games also need projection /
touch-inverse coverage at the edges and both render sizes. Capture demanding
active water/effect states, not only the neutral starting board.

## Game Changers AI OS release quality

For game-related work, apply [the launch and remix gates](../../../docs/LAUNCH_QUALITY.md).
Preserve gameplay and saves, keep incomplete titles out of default bundles,
and distinguish native-size art, operator feedback and measured P4 cadence.
