---
name: core2-faces-game
description: Build and play-test a learner's small-handheld game on the M5Stack Core2 with the physical FACES GamePad using the Workshop original-ESP32 target.
---

# Core2 with FACES GamePad

Build for the original M5Stack Core2, 320 × 240 landscape, and physical FACES GamePad. Keep the child's distinctive rule, character and goal visible in play. Show what the first button does immediately. Separate hero, target and hazard by silhouette and brightness. Give an action a readable pose, contact and recovery, with feet or wheels anchored to the surface. In a puzzle, show a legal destination, the move settling and the match it caused. Make success and a near miss clear with sound muted.

For Weekend use the saved interview and codingSettings. Follow the [Weekend progression guidance](../tutorial-studio/references/workflow.md#weekend-progression). Aim for three distinct sections and roughly 60–90 seconds of active arcade play when appropriate. Teach safely, change a decision, then reward mastery. Respect shorter, quiet, single-board and open-ended ideas. Add Features updates the selected game. Remix edits only the independent copy prepared by Workshop. Keep its ID and preserve the parent. Never scaffold over a game.

## Start with the right source

After `workshop-mission begin-build`, scaffold only a missing creation. Use the returned game directory. If project guidance is older or a tool is missing, read the installed skill and tools at `/usr/share/codex-desktop/project-skills/core2-faces-game/`. Preserve local edits. The coordinator owns `core2/main/game.cpp`, input, shared interfaces and final checks. Give separate adjacent headers to workers for layout, art, cue and result data. Only game.cpp compiles as game code. Keep the five callbacks from `/usr/share/codex-desktop/core2-faces/support/core2_game.hpp` in this C++17 translation unit. The laptop and firmware run the same game.

**New side-scrolling platformers only.** After the normal scaffold, generate the Froze engine exercise in a fresh scratch folder outside the game. Run from the project root.

```sh
scratch=$(mktemp -d .gamechangers/froze.XXXXXXXX) &&
python3 .agents/skills/core2-faces-game/tools/new_scroller.py "$scratch/start" --id practice-run --title "Practice Run"
```

Reuse the headers in the printed file's directory inside the owned `core2/main`. Keep `scroller.h` movement, jump buffer, ledge grace and camera dead zone, `graphics.h` clipping and `workshop.h` controls. Adapt the callbacks in the owned game. Replace the exercise's course, hero, rule, art, sounds, payoff and test route with the child's game. Match `game_title()` to the agreed launcher label. Leave the scratch manifest behind. Keep Workshop's `game.json`, ownership, ID, credit and any work already done. Never submit a renamed Sky Courier. Use the stock five-callback SDK. The separate `FROZE_NATIVE` firmware, DMA strips, panorama cache and PCM mixer are outside this build.

For other genres implement the confirmed rules directly. For an edit or repair work in place and test both the change and a familiar action.

## Preserve native motion

The SDK targets about 33 ms per displayed frame and clamps `Input.dt_ms` to 1–100 ms. Actual intervals vary. Both CPU cores, polling, pacing, display transfers and audio I/O belong to the SDK. Never sleep, spin, start tasks, log, load files or allocate in the frame loop.

- Advance simulation, camera, animation and cue clocks in `game_update`. Retain fractional position. For action games use fixed steps such as 8 ms with a carried remainder. Check collisions each step and sweep fast objects across thin obstacles. Keep motion in world coordinates. Round once when projecting to the screen. Use the same camera offset for terrain and actors.
- Use named masks. Map direction to the D-pad, A and B to the agreed actions and Start to pause/resume. The Games menu owns held Select. Keep laptop key labels off the device. A launcher button may arrive held without a new press. A quick tap can arrive pressed after release. Use the SDK's `pressed` bits. Latch them across updates with no tick, consume once on the first tick and use `held` for continuous movement. Clear stale actions and timers on transitions. Freeze play while paused.
- Paint **every pixel** in `game_draw` from current state. The SDK can alternate two full 320×240 RGB565 buffers or fall back to one. Never rely on old pixels, retain `Canvas.pixels`, mutate gameplay, advance randomness or skip a draw. Use one opaque background pass. Avoid clearing underneath a full replacement. Clip rectangles or row spans, cull offscreen tiles and actors, and cap simultaneous particles and effects. Precompute sprite runs and expensive transforms outside play. Avoid full-screen blending, per-pixel trig and runtime rescaling. Drop optional layers first. Never enlarge a smaller playfield to fill the screen.
- Use the supplied canvas. One frame is 153,600 bytes. Avoid extra full-size buffers and large locals on the 8 KiB task stack. Keep compact immutable art in constant tables. The stock text font supports letters and digits, with a 4 × scale advance and 5 × scale height. Use scale 2 or larger and fit the longest score and title. For Weekend check that the **merged** `core2-firmware.bin` fits 1,114,112 bytes including its 65,536-byte prefix. Reduce embedded assets first.
- Return one frequency in hertz on a cue onset and zero between notes. A board tone lasts about 65 ms. Prioritize action, progress and failure over music. Vary an original phrase and resolve at the goal. Use elapsed time with rests, skip missed beats and resume on the next beat. Honor quiet play. Check held input, pause, retry and exit for stale or repeated notes.

## Prove the route with normal controls

1. In `game_check`, drive real inputs through the signature rule, a miss, recovery, the busiest section, the goal boundary and retry. Compare position, collisions and rewards at the same elapsed time under steady and uneven updates. Include a 100 ms stall, a tap shorter than one tick, direction plus action, pause/resume and retry with a direction held. Preserve the intended response and award each event once. Keep tests bounded. Worker 4 reviews the integrated replay independently. The lead checks the endgame and retry.
2. Write one route outside the game, such as `.gamechangers/review.json`. Use the capture format below. Adapt inputs and extend through the busiest scene, finish and retry. Measure active play separately from pauses and menus.
3. After integration, run the motion review **before** the mission check. Replace `GAME` with the quoted owned game directory. Use the same replay for both commands that read it.

```sh
python3 .agents/skills/core2-faces-game/tools/review_motion.py GAME .gamechangers/review.json
workshop-mission check
workshop-mission capture --replay .gamechangers/review.json
workshop-mission preview
```

The motion review builds a temporary host test. It draws each state twice over different starting pixels, checks that skipping draws between snapshots leaves the same images, then repeats the route at uneven intervals with input times preserved. Fix guard errors, stale pixels and draw-dependent changes. Investigate `differentFrames`, unexpected still intervals during movement, cue counts and costly frames. A static pause is expected. A changing backdrop can hide a frozen player. Compare the player's actual progress in the rules test and inspect the native PNGs around input, contact and recovery. Snapshot capture draws only selected frames. Host work times exclude LCD and gamepad hardware. Never infer device FPS or audible quality from them.

Recheck after fixes. Record the matching motion review and checked `sourceHash`, evidence paths, results and pending device checks in `design-plan.md`. Weekend preview runs headlessly. Leave human play credit pending and let Workshop handle automatic verified delivery to the prepared Games menu. Keep the child's page open. Never flash or launch another installer.

### FACES replay format

```json
{"schema":1,"steps":[
  {"frames":0,"capture":"opening"},
  {"frames":1,"dtMs":33,"buttons":["A"]},
  {"frames":20,"dtMs":33,"buttons":["RIGHT","B"],"capture":"approach"},
  {"frames":5,"dtMs":33,"buttons":["RIGHT","B","A"],"capture":"jump"},
  {"frames":15,"dtMs":33,"buttons":["RIGHT","B"],"capture":"recovery"}
]}
```

Each step holds its entire button set. Omit buttons for release. Use UP, DOWN, LEFT, RIGHT, A, B, START or SELECT. Use 1–100 ms per frame (default 16), up to 1,800 frames per step, 256 steps, 6,000 frames total and 1–16 unique capture names. Zero frames captures the current image with no timing or input fields. Use no touch coordinates.

## Regular course play and install

In the laptop preview the arrow keys move, Space or Z presses A, X presses B, Enter presses Start, Tab presses Select and Escape closes the window.

When a learner asks for a level of a particular length, time a complete run using normal controller input from the starting point to the goal. Exercise the power-ups on that route. Try a missed jump as well and check that the player can recover. For sprite animation and sound cues, watch the captured run at handheld size and listen for a different response to each main action.

When the child wants to test the game, use the Workshop’s game preview. When they ask to put it on their little device, connect the Core2 with a USB data cable and use **Install game on Core2** for the current checked version. If there are several connections, have them pick theirs. On a Core2 with the Games menu, Workshop adds or updates their title and checks its saved checksum. Pick the title and press A. Hold Select to return. If Workshop asks for a fresh check on an older game, run `workshop-mission check` and choose **Install game on Core2** again. On a standalone Core2, Workshop writes and reads back the checked firmware, then restarts into the game. Have the child play with the real gamepad and tell you what they want to change.

The build contains `core2-firmware.bin` and `core2-flash-layout.json`. A laptop playtest checks the logic, art and controls in the preview. Only a physical Core2 with a FACES GamePad verifies the real buttons, display and sound.

The driver reads the A004 gamepad at 7-bit I²C address 0x08. The adapter converts its active-low button byte to `Up`, `Down`, `Left`, `Right`, `A`, `B`, `Start` and `Select`. In the simulator and the device code, use these named masks instead of raw I²C bits. [FACES GamePad](https://docs.m5stack.com/en/faces/Faces_Gamepad) · [Core2](https://docs.m5stack.com/en/core/core2)
