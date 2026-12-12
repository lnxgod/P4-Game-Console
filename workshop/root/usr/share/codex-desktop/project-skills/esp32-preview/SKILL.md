---
name: esp32-preview
description: "Build, launch and playtest P4 games in this Docker workshop's native SDL preview before flashing a Tab5. Use for emulator, simulator, preview, trying a child's game, or the build/play/improve loop."
---

# Play before flashing

This image includes Clang, SDL3 and the repository's `tools/p4-game-host` runner. It executes the real native C game on the streamed desktop. It is a game preview, not an emulator of the entire ESP32-P4 chip, OS, SD card or board hardware. No USB mapping, connected Tab5 or flash is needed for this loop.

Keep the child's project and chat. Read `AGENTS.md` and `esp32-test-game` for the game's actual requirements. Run relevant automated checks, launch a playable window, invite the child to try it, then make one agreed improvement and repeat. Compilation alone does not prove the window opened or the child played. Don't reinstall dependencies or rediscover toolchains already recorded by the built-in setup.

For workshop models, coordinated workers, sound and guided entry/exit, apply [the shared workflow](../tutorial-studio/references/workflow.md). Build, remix, and repair games with gpt-6.2-sol at xhigh reasoning. Give each game-building worker the same model and effort. If Sol is unavailable, keep the project and tell the instructor. The coordinator integrates workers' separate paths and serializes `check`, capture and preview after source writers finish. Do not launch parallel mission commands or duplicate previews. Full creative builds overlap graphics AND sound; a preview-only task does not require workers.

## Games owned by the workshop

Use `workshop-mission status` once to find the recorded game and current checks. This route covers all three guided chapters, Creator Studio and saved adventures; it is not limited to the first starter. Keep the recorded folder/chat. After confirmation, `workshop-mission build` is for an explicitly matching first starter; for a custom idea scaffold only a missing owned game, implement it, then run `workshop-mission check`. Later chapters and remixes always edit the existing game and use `check`, without regeneration. Once checks are current, run:

```sh
workshop-mission preview
```

The helper sends a bounded checked-file request to the existing desktop service, which opens only the recorded game's verified native executable. It works from the workspace sandbox without network or display-socket access; keep sandbox permissions intact. An `opened: true` result verifies the owned process and exact checked source, not visual quality or human play. If the response times out, do not retry blindly: check the visible window or use **My mission → Play my game**. Read `.gamechangers/mission-preview.log` when needed. Do not edit the private request/receipt files or launch an untracked duplicate. Verify the game is actually visible with available inspection tools; if visual inspection is unavailable, say so rather than claiming it happened.

The child-facing workshop reveals a newly opened owned preview while leaving the streamed Codex iframe and voice session mounted. **Try my game** also uses the authenticated desktop launcher. **Close game & return**, the large native **CLOSE** button, and the game's Home/Back action return to the workshop when no native chat attention is pending; approvals and errors stay visible. **BIG/SMALL** changes the preview window size. The lab enables aspect-preserving fit with `P4_PREVIEW_FIT_TO_WINDOW=1`; the game still renders at native 768×480 and keeps the same touch-input mapping. The default host presentation outside this opt-in remains integer scaling.

For the first Treasure Catch game: click inside the game, use Space to start/retry, drag the catcher or use Left/Right, and Enter or P to pause/resume. Give only the controls needed now. The runner maps keyboard keys to game buttons; other games can assign different actions. Close its window or switch back to Codex with the taskbar/Alt+Tab. Preserve the Codex window and voice session.

A `deferred: true` result with the checked `sourceHash` means the desktop queued the preview until the movement break ends. Do not bypass the queue or restart its timer. After the game opens, let the child actually play; the desktop's observed source-bound interaction after close advances guided progress without claiming the child approved it. Never record human play, request an obsolete checkbox or advance chapters on their behalf. Ask one concrete observation, such as whether catching felt too tricky, then offer improving this game or the next available chapter. Re-enter the same chat/game after close or an interrupted session.

## Visual acceptance

For a graphics change, discovered layout defect, or a drawing/painting app, use [references/visual-review.md](references/visual-review.md). Drawing apps also need its stroke, edge and sustained-use checks. The image already includes `workshop-mission capture` for a checked opening frame and `workshop-mission capture --replay .gamechangers/review.json` for bounded deterministic input; no new screenshot fixture, SDL connection or dependency install is needed. Capture returns PNG paths and source-bound evidence without recording human play. Older checked games may need one `workshop-mission check` to record compiled-input fingerprints. Check the real native render, not only generated source art. Memory guards do not detect cut-off instructions or overlapping HUD icons. Fix visible defects and rerun the affected checks before calling that version visually ready. Keep visual evidence in the owned game's `design-plan.md`; do not turn this into another interview.

## Sound acceptance

For a sound/music change, review the integrated checked game in the interactive native runner. Verify actual event cues/music, intelligible volume, bounded overlap, pause/resume, retry and stop/exit cleanup against the installed sound API. Record what was heard/tested in `design-plan.md`. The headless capture helper has no audio service, so its passing frames do not verify sound; if listening is unavailable, leave audible acceptance pending. Host audio does not prove physical Tab5 speaker operation. Keep sound and graphics review tied to the same current checked version.

## Other P4 games outside workshop ownership

For an existing repository game outside the active workshop's owned folder, use its folder ID from `games/`, not its display title. This standalone runner is not managed by the workshop's Close/Return or source-bound preview records. Do not use it as an alternative for a tracked guided/Creator game. The installed Linux wrapper builds with Clang and opens SDL when that execution environment has desktop access:

```sh
p4-play-game GAME_FOLDER_ID
```

Use a managed background execution when the window should remain open while chatting; preserve the PID and per-game log so you can close only that runner. If this standalone route lacks display access, report that limitation; do not widen sandbox permissions merely to preview. A bounded automated run can use `p4-play-game GAME_FOLDER_ID --frames 120`, but this does not replace interactive play. The upstream `make play-game` currently expects a macOS app-bundle path and is unsuitable inside this Linux container. Read `tools/p4-game-host/play_game.c` for controls or supported runner flags rather than guessing.

After edits, rerun the relevant tests and rebuild the same game. The helper keeps ASan/UBSan checks enabled; leak scans are unavailable when the nested sandbox cannot see its PID in `/proc`, and this is recorded in build status. Full leak checks run in image validation outside that nested task sandbox. Do not report a skipped leak scan as a pass. Keep normal source, `game.json`, assets and artwork provenance under `games/`; keep learner state and preview logs in private Git-ignored `.gamechangers/`. Do not copy accounts, secrets or machine-specific paths into a future commit.

## When the game is ready for Tab5

Only move to installation when the instructor requests it, using `esp32-add-game` and `esp32-webserial`. Preview success does not verify device FPS, real touch/audio hardware, SD installation or OS compatibility. Keep those acceptance checks separate. Do not reflash the OS just to test a compatible game update, and do not claim the board was tested from an SDL run.
