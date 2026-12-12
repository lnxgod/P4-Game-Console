# Core2 Workshop SDK

Follow the [Core2 with FACES skill](../../../../workshop/root/usr/share/codex-desktop/project-skills/core2-faces-game/SKILL.md) for the original ESP32 M5Stack Core2. This target uses the Workshop C++17 SDK and a prepared Games menu. On a provisioned station read `.agents/skills/core2-faces-game/SKILL.md` in the Workshop project. For missing or older guidance use the installed skill and tools in `/usr/share/codex-desktop/project-skills/core2-faces-game/`. Preserve local edits.

## Start from the selected game

After confirming the saved project, chat, target, owner and intent, run `workshop-mission begin-build` once or resume that build. Scaffold only a missing new creation. Keep Workshop's `game.json`, ID and credit. Match `game_title()` to the approved label.

- **New side-scrolling platformer.** After scaffold, run the SDK skill's `tools/new_scroller.py` command in a fresh scratch folder outside the game. Bring the generated headers into the owned `core2/main`. Reuse Froze's movement, jump buffer, ledge grace, camera, clipping and FACES adapter. Adapt the callbacks. Replace the exercise's hero, course, rules, art, cues, ending and tests with the child's idea. Leave the scratch manifest behind. Never ship Sky Courier or enable `FROZE_NATIVE`.
- **Other new games.** Build the requested rules directly in the owned creation.
- **Add Features, Remix and repairs.** Edit the selected source in place. For Remix use only Workshop's independent copy, preserving the parent. Keep existing work and test both the changed event and a familiar action. Never regenerate an existing game.

## Keep gameplay responsive

Only `core2/main/game.cpp` compiles as game code. Put shared data in adjacent headers. Keep the five SDK callbacks together. The SDK owns both cores, polling, timing, display transfers and audio. Its target is about 33 ms per frame. Actual intervals vary.

- Advance gameplay, animation, camera and cues in `game_update` using `Input.dt_ms` (1–100 ms). Retain fractional position. For action games, use bounded steps such as 8 ms, carry the remainder, check collisions each step and round only when projecting actors and scenery through the same camera.
- Use `pressed` for edges. A launch button can arrive held without a press, and a tap can arrive after release. Latch presses until one tick consumes them. Use `held` for continuous movement. Test the D-pad with each action. Start pauses and resumes. Freeze gameplay while paused and clear stale inputs and cues on transitions. Held Select returns to Games.
- Paint every pixel of the 320×240 RGB565 canvas on every `game_draw`, including pause. The SDK can alternate two buffers. Never rely on old pixels, retain the pointer, change state while drawing or upscale a smaller frame. Paint one opaque background, clip sprite runs, cull hidden objects and bound effects. Avoid frame-loop allocation, blocking and full-screen pixel math. Reduce optional layers first.
- Use text scale 2 or larger. Return a single tone on onset and zero between notes. Each tone lasts about 65 ms. Give actions priority over music, skip missed beats and honor quiet play.

## Review the integrated game

In `game_check`, compare equal-time movement, collisions and rewards under steady and uneven updates. Include a 100 ms stall, a tap shorter than a tick, pause, a miss, recovery, the goal and retry with a direction held. Use a [bounded FACES replay](../../../../workshop/root/usr/share/codex-desktop/project-skills/core2-faces-game/SKILL.md#faces-replay-format) outside the game. Extend it through the busiest scene, finish and retry.

For every Core2 build on the station, set `GAME` to the owned folder containing `core2/main/game.cpp` and save the replay as `.gamechangers/review.json`. Run the following from the Workshop project root, stopping to fix failures before continuing.

```sh
python3 .agents/skills/core2-faces-game/tools/review_motion.py "$GAME" .gamechangers/review.json
workshop-mission check
workshop-mission capture --replay .gamechangers/review.json
workshop-mission preview
```

Fix guard violations, incomplete redraws and results that depend on draw frequency. Investigate `differentFrames`, unexpected still intervals, costly frames and repeated cues. Inspect the player at input, contact and recovery in the native captures. A moving background can hide a frozen player. Match the motion review and checked `sourceHash` in `design-plan.md`. Repeat after changes.

Weekend preview is headless. Let Workshop verify automatic delivery. On the physical unit, press A to launch, test the busiest sequence, listen for stuck cues and hold Select to return. For on-device results, record the exact build, unit, scene, input sequence and serial evidence.

## Offline checks

From the repository root with Python 3.10+ and a C++17 compiler, set `GAME` and `REPLAY` to a public practice game directory and its FACES replay. Run the same host review without a station or device.

```sh
tools=workshop/root/usr/share/codex-desktop/project-skills/core2-faces-game/tools
python3 "$tools/review_motion.py" "$GAME" "$REPLAY"
```

This measures host update and drawing work. Firmware checks, Workshop receipts, physical frame pacing, gamepad feel and audible quality require separate evidence.
