---
name: tab5-cartridge-assets
description: Create and verify the artwork, HUD, launcher icon and optional audio that ship in a standalone GameChangers AI Tab5 cartridge. Use for new native games, remixes and updates that need coherent artwork, state feedback and event sound while preserving existing work.
---

# Tab5 Cartridge Assets

Use the learner's approved game idea and the playable hook as the art brief. Name the child's signature detail and the game event where it comes to life. Carry a recognizable shape or color from the cartridge icon into play. Coordinate the pose, effect and optional cue for that event. Establish one palette, camera, scale and movement style before making assets. Default to original 16-bit-era art direction with carefully shaped silhouettes, pixel clusters and readable shading; retain a different style explicitly chosen by the learner. For a tribute, use the genre's broad mechanics as inspiration and design original characters, scenery, layout, symbols, title and music. Reuse approved GameChangers AI artwork when it fits the idea. Record which assets are reused, generated or drawn by code.

## Define the assets with the game

| What the player sees or hears | What to make |
| --- | --- |
| Opening and launcher tile | Give the tile a recognizable silhouette at shelf size. When the learner changes its subject, palette or pose, update the embedded launcher art too. Use the opening to show the first playable action. |
| Main action | One readable player silhouette and the relevant targets, obstacles and pickups. Choose original frames or poses that communicate the actual idle, action, contact, recovery or empowered states that exist. Share the actor's pivot and feet; extra frames without a readable state change are not the goal. |
| Stage or track | A compact palette, reusable tiles or native-drawn geometry, and stage landmarks. Give hazards, safe surfaces, routes and boundaries distinct shapes. Change landmarks as the player advances or the world responds; avoid using the same background as the only evidence of a new stage. |
| Action feedback | A clear response to a hit, pickup, jump, turn or other agreed event. Draw the effect from its own bounded state so it stays visible after an actor or pickup disappears. |
| HUD, pause and result | Draw text, digits and symbols natively. Size them against the longest actual title, score and status. Keep concise high-contrast text and accessible controls clear of the main action. Show how to start, which action matters, and how to retry or leave. Large title/help panels should not consume the playfield. |
| Sound when it serves the game | Compose short original cues whose pitch, rhythm and envelope distinguish important events and are triggered by the actual transition. Add original music when it fits the agreed pace and scope. Keep cues visible and the game playable with audio muted or unavailable. |

For a wave shooter, prioritize ship silhouettes, readable shots, a distinct power-up symbol and the next wave's cue. For a side-scroller, prioritize running and landing poses, traversable edges, background layers and the exit marker. For a track racer, prioritize kart headings, track borders, lane markings, pickup and boost feedback, and a legible lap or finish cue. Use the agreed controls and keep the same visual language between laptop preview and Tab5.

## Build the scene at gameplay size

Give the art worker the playfield bounds, camera angle, intended on-screen actor size and actual event names. Place the playable choice where the child's touching finger will leave the target and approaching cue visible. Distinguish a temporary pickup, a spent power and a completed goal through the world or HUD so a child can read which happened. Name the player's choice and the movement or landmark that makes its consequence readable. Start with the hero, one terrain section and the reward together at actual play size. Adjust the scale and contrast here before filling an atlas. For a chase kart, put the rear tires, cockpit or helmet and steering lean in the silhouette. Ground it with a contact shadow, align lane markings with the projected road and repeat roadside objects at shrinking distances. A color swap leaves the pose and depth unchanged.

Use movement to communicate what the simulation is doing. Share a baseline and pivot between poses to prevent accidental jitter. Trigger the pickup cue on collection, carry the active effect while the power is usable, then show it taper out. If rendering is procedural, author the contours, surfaces, lighting and motion that distinguish this game's objects. Reusable strips, sprite mirrors and indexed art can keep the whole sequence compact. Verify the finished gameplay frame with each asset integrated.

## Keep detailed stages responsive

Target 60 presented FPS. The workshop floor of 23 FPS gives the whole Tab5 frame 43.5 ms, including gameplay and presentation. Keep the original silhouettes, color and motion. For a layered scene, trace one active frame from the background to the HUD. Identify which large opaque areas get painted several times and which fixed contours get scan-converted on every draw.

Compose overlapping stationary scenery into compact row spans or reusable tiles at asset build time. Keep moving actors and effects in their original draw order, including foreground occlusion. Check table bytes against the cartridge budget. Draw the complete current framebuffer using its supplied stride. A rotating framebuffer cannot hold permanent scenery between frames.

For an expensive scene, compare the original and optimized native pixels at representative actions and results, count span writes or repeated polygon work, and report those counts in the art handoff. Physical frame-rate qualification needs measurements on the Tab5 with the exact cartridge.

## Source and produce

1. Inspect the owning game's assets, provenance, converters and existing hooks first. In the installed Workshop, `/usr/share/codex-desktop/mission-one/` contains the original hover cart, star, gem and rock atlas and a packed `sprites.h`. Read its `artwork.json`, use the sprites that fit and copy their source and provenance into the game.
2. If the environment offers ImageGen and the design calls for new bitmap art, request crop-safe art at useful source dimensions. Specify the camera, palette, grid, shared baseline, transparent padding and frames. Inspect the result before packing. In the offline Game Maker editor, use available owned assets, original small pixel tiles or native-drawn shapes. Use code for exact symbols and legible text.
3. Keep editable source and provenance in the owning game, preferably under `assets/`. Record source or author, license or approval, and SHA-256 for reused files. For generated art, also record the tool, prompt and date. Record atlas frame geometry, dimensions, transparency and conversion settings. Preserve existing provenance records on a remix. Summarize the actual content in `game.json`'s `assets` field.
4. Pack the runtime graphics and launcher icon using [the native packing contract](references/packing.md). Attach graphics and cues to the event and state names the gameplay code uses. Preserve gameplay timings, hitboxes and save identity on updates unless the learner chose a change.

## Coordinate and verify

In the Workshop, use the [restricted workshop contract](../tab5-arcade-design/references/restricted-workshop.md) for a creative build. The coordinator provides agreed style, sizes, event names, output paths and a shared cartridge budget. For every playable game build, remix and update, follow the dispatch mode in the build request. The workshop or the coordinator assigns one worker per discipline. When using native delegation, start their tasks with `[P4 ART]` and `[P4 AUDIO]`. A worker takes its own assignment directly. Hand off files, provenance, event interfaces, byte/state cost and checks. Keep written observations with the discipline that owns them, for example existing assets/artwork.json or assets/artwork.md for art and assets/audio.md for sound. Return short findings in the handoff when no file is needed. The lead summarizes the integrated playtest in design-plan.md. A focused update has each specialist inspect and preserve unrelated work; a no-change verification is valid. The audio specialist preserves intentional silence and supplies visual feedback checks instead of adding unwanted sound. A metadata-only rename is separate. The coordinator owns shared interfaces and `game.json`, integrates assets with gameplay, and runs the final check.

Inspect the real native render for the opening, active action, important effects, changing HUD, retry and result. Exercise the actual control path that reveals each changed asset. Check texture edges and text at 768×480, including near controls and at the edges of the playfield. Test one audio cue per event, retry, pause and exit, and play one round muted. If music is present, listen through the loop and overlapping cues. Save source-bound check and preview evidence through the available Workshop workflow. Keep actual listening, player play and exact-device acceptance pending until observed. Report the packaged byte count and the assets in the checked build.
