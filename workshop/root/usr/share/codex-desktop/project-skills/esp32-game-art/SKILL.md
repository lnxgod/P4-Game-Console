---
name: esp32-game-art
description: Create or upgrade P4 Console game sprites, textures, launcher artwork and native-resolution UI assets. Use for game art direction, ImageGen asset production, deterministic RGB565 packing and visual review; use the native game skill for gameplay changes.
---

# ESP32 - Game Art

## Workshop coordination

In the Game Workshop, apply [the shared workflow](../tutorial-studio/references/workflow.md) for guided entry/exit, confirmed intent, the same saved chat/game, models and team ownership. For Weekend, use the supplied codingSettings for the lead, workers and repairs. In the regular Workshop, build, remix, and repair games with gpt-6.2-sol at xhigh reasoning. Give each game-building worker the same model and effort. If the selected model is unavailable, keep the project and tell the instructor. Keep child prompts brief: reuse answers, ask one useful question and avoid another interview after confirmation.

Full creative builds coordinate gameplay, graphics/animation, sound/music and verification with explicit contracts and separate file ownership, up to four active subagents across the tree and any lower tool capacity. Start graphics AND sound concurrently; workers do not spawn workers. The coordinator integrates and serializes all state-changing `workshop-mission` commands after source writers finish, with real checks/render/audio evidence. Small fixes or hardware-only tasks use only useful lanes. Parallel work does not authorize device operations or replace the exact-board gates below; preserve pending human play and device acceptance.

Before parallel art work, receive the agreed style/animation, real asset dimensions, memory/alpha budget, named output paths and integration interface from the coordinator. Own only those graphics files; propose shared source/manifest changes for integration. Run graphics/animation alongside the sound/music lane, exchanging event/timing needs through the coordinator without blocking one lane on the other's completed assets. Deliver native-ready assets, provenance and honest render evidence; do not turn another lane's work into a serial art-first workflow.

Read `AGENTS.md`, `docs/GAME_ART.md`, `docs/GAME_PERFORMANCE.md` and
`docs/LAUNCH_QUALITY.md`. Inspect the current game and its asset converter before
choosing new art. Preserve gameplay, saves, hitboxes and normalized controls.

Design the complete native 768×480 scene for every maintained Tab5 game:
launcher, opening, active play, menus/pause and results. Establish the actual
runtime surface first; a 320×200 framebuffer or per-title OS downgrade is a
resolution defect, not the art target. Follow **Fix Console** to correct it.
Do not produce a low-resolution visual workaround or upscale a completed frame.

Use crisp exact text for labels, scores and cards. Keep floors/backgrounds
quiet enough that actors, paths, obstacles, pickups and hazards read immediately;
use clear silhouettes, outlines and non-color symbols. Inspect native-size
moving/overlapping states rather than judging texture detail in isolation.
Preserve direct touch interaction and canonical 320×200 input coordinates.
ANSI remixes retain their terminal identity with native glyphs and borders.
Legacy fallback views are compatibility evidence only.

Use the environment's built-in ImageGen tool for new raster illustrations,
sprites and textures. Specify dimensions, camera, palette, atlas cells, padding
and crop-safe bounds; request actual alpha for cutouts. View an existing local
image before editing it. Use editable SVG/code geometry for exact symbols or
an established vector design. Do not pass an unsuccessful generation off as a
finished asset or silently switch to a paid API requiring private credentials.

Save selected source art inside the owning game's assets directory, with its
exact prompt, generator, date, SHA-256 and provenance. Built-in Doom/Chex covers
live under `components/console_shell/assets/game-covers`. Match the actual game
and era; no newer-sequel artwork on a classic-game tile. Keep third-party game
data separate and preserve its acquisition/license policy.

Use the game's deterministic converter and `scripts/pack-game-icon.py`; retain
the editable input and conversion settings. Budget RGB565/alpha/indexed bytes,
cartridge size and working memory before adding detail. Never decode PNGs or
allocate image loaders in the game loop. Re-run conversion and verify identical
output, then inspect packed native-resolution views for clipping, contrast,
glyph readability, transparency fringes and animation continuity.

Use `esp32-test-game` for real SDL play and focused sanitizer checks.
Artwork and host timings cannot qualify the device frame rate. Record actual
P4 cadence and physical feedback separately before declaring release quality.

For native cartridges, require `video-highres` in the manifest and
`P4_GAME_CAP_VIDEO_HIGH_RES` in the C descriptor. Verify the actual runtime
`surface=768x480` on the exact package/OS/unit. Target 60 presented FPS and
qualify the applicable device floor separately from host art review: 30 FPS
generally, or the explicit 23 FPS Game Maker workshop policy. Preserve stricter
per-title targets and near-60-FPS scrolling; measure the exact package/OS/unit.
Preserve missing or failed device readability/cadence acceptance.
