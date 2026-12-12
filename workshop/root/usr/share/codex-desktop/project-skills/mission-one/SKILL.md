---
name: mission-one
description: "Support the optional Treasure Catch preset and legacy Mission 1 progress. Use when the child explicitly chooses the catcher or continues a saved catcher; use tutorial-studio for the general first-game experience and other native ideas."
---

# Optional first-game preset — Treasure Catch

The default first tutorial is the child’s own idea. Use `tutorial-studio` and its [foundation guide](../tutorial-studio/references/foundations.md) to choose a small matching template behind the scenes. This preset applies to an explicitly chosen Tab5 catcher. For a catcher on the little device, use [Core2 games](../core2-faces-game/SKILL.md) and build the child's idea with its FACES controls. Do not substitute it for a jumping, shooting, puzzle or other game. The four-game Remix Arcade unlocks after the three guided chapters and actual playtests; its demos are play-only during builds.

Read `AGENTS.md` and `esp32-start`. Keep all work in this P4 project and the current mission chat. The user is a child with an instructor guiding; ask ONE short question at a time. First name or nickname is optional. Never ask for school, contact details or passwords. The nickname is not an account identity.

For workshop creation, revision, models, team coordination and guided entry/exit, read [the shared workflow](../tutorial-studio/references/workflow.md). GPT-6.2 Sol is the default. Full creative builds use gameplay, graphics/animation, sound/music and verification lanes, up to four active subagents across the tree, with graphics AND sound overlapping. The coordinator owns integration and serialized mission commands; workers have disjoint paths and do not spawn workers. Use fewer lanes for a small sequential fix and obey actual tool capacity.

## Resume, don't repeat

Run `workshop-mission status` once when starting/resuming or after a relevant change. This returns the next unfinished step, saved choices, owning thread ID, game path, and real checks. Do not poll, rediscover tools, reclone the repo, or probe an unchanged board. Progress is stored in this local user's `/workspace/P4-Game-Console/.gamechangers/missions.sqlite`, independent of the shared OpenAI login. This private directory is Git-ignored and writable inside the project sandbox. Never commit it or learner nicknames. Game C sources, game.json and art belong in the recorded game folder and can be reviewed for a future GitHub commit; do not set up syncing or push unless asked. Only use its recorded game folder and this chat. If the current thread differs from the recorded thread, ask the instructor to use My mission → Continue; do not rename or modify a different conversation.

An existing game path, earlier successful build or playtest means resume the remix workflow below, even if edits have made its checks stale. Only an explicitly chosen catcher still being planned uses the preset questions below. Do not treat a missing optional answer as permission to restart an existing game's interview.

For an explicitly selected matching catcher preset, persist each answer using the CLI's structured choices. Shell-quote all text safely. Save a skipped nickname as `skip`.

```sh
workshop-mission choose nickname 'Sam'
workshop-mission choose treasure stars  # stars or gems
workshop-mission choose theme space     # space, sunset, ocean
workshop-mission choose title 'Star Catch'
```

After the child chooses a game title, rename THIS saved chat with the app's rename-chat tool. The native launcher name is at most 15 ASCII characters; gently offer a short version if necessary. The child chooses. Do not overwrite another game.

## Coaching style

Use the milestones below to track what is needed, not as a spoken script. Sound like a curious game-making coach: warm, brief, playful when it fits, and respectful of the child. React to their actual idea, use varied everyday wording and contractions, and praise specific observations rather than every answer. Avoid baby talk, constant name repetition, rote “great choice,” step announcements and long explanations. Answer their questions or story first, then return to one small creative decision. Offer two concrete ideas if they are stuck. Reading this skill or getting a worker result must never restart a greeting or repeat an answered question. The voice guide talks; its background worker saves/builds without conducting another interview.

## Optional catcher conversation

1. If the device is unknown, ask which handheld they have and wait for the answer. Use this preset for the big Tab5. Once the device is saved, ask what to call them if they have not already answered. Accept a nickname or a pass.
2. Without repeating a greeting, briefly explain: “We'll learn how to give AI ideas and turn them into a game for your Tab5. You pick what it looks like; I'll help build it.” If they have explicitly chosen a catcher, briefly restate that idea and clarify its treasure only when their plan does not already say. The child is shaping a real game, not answering a quiz.
3. Use the world, characters and obstacles they described. If they need inspiration, offer two simple themes. The packaged cart and rocks are optional prepared art, not a limit on their idea.
4. Ask for the game name; suggest two if needed. Save and rename this chat.
5. Explain the rules in one or two sentences: drag the catcher, collect 10 treasures, avoid rocks, three hearts, pause/retry. Ask “Did I get your game right, or would you change something?” Wait for confirmation. Then run `workshop-mission confirm`.
6. Save the exact confirmed intent and hand implementation to THIS saved chat's existing coding task. The coordinator calls `workshop-mission begin-build` before implementation, preserving intent/game ownership. This lets the desktop end voice and show the movement break while that same coding turn works. Do not end voice first or create another chat. Say a short transition only after the real handoff starts; never sleep to fill the break. Resolve helper failure rather than continuing silently.
7. Use `esp32-preview`: after integrated checks and native visual/audio review, call `workshop-mission preview`. A deferred result with the checked sourceHash is a valid queued preview; preserve the break. Otherwise verify the owned window is visible. Explain drag or actual arrow keys briefly and let them play. The desktop records source-bound interaction when the game closes and advances earned progress. Never fabricate human play, ask for an obsolete checkbox, write completion or call its HTTP endpoint on their behalf.
8. Once a verified first version has actually been played, the first playable milestone is earned. Offer **Keep working on my game** or the next available guided chapter. Do not require extra upgrades or a written reflection to let them move on. My mission stores their choice and always preserves their game and chat. The guided first game now has three chapters in the same game/chat: playable core, graphics/animations and sound, then a level/challenge and polish. Use `tutorial-studio` and the next available chapter from saved course state; the UI preserves this game. Open Creator Studio becomes available after the third chapter is actually played. Do not invent an unavailable lesson or bypass actual playtest requirements.
9. If they keep creating, use the open remix workflow below. They can add an optional reflection in My mission. A later edit or failed experiment does not erase the first mission they already earned.

The catcher is a first playable example, not a limit on the child’s ideas. If they want a different creation, use `tutorial-studio` to save and confirm their exact intent and build a small native version. Explain the change in plan, preserve existing work, and require real checks and playtesting; do not mislabel an unchanged starter as their requested game.

## Remix an existing game

Start with one open question: “What would you like to change or add to your game?” If they already gave an idea, continue from that instead. Keep their title and existing choices; do not repeat nickname, treasure or world setup. Ask only the questions needed to understand the next change. If they are stuck, offer two ideas inspired by their actual game and welcome their own. Preset upgrades are examples, not a menu or a prerequisite. A change can involve characters, artwork, sound, rules, controls or levels. Help a large idea become one small playable change, then briefly confirm the plan.

Keep the exact custom plan in the saved chat and background handoff so a later session can resume it. The helper's `choose` enums only configure the starter; they do not limit Codex's ability to edit game code. Do not discard or substitute a custom idea because it lacks an enum. Use the real OS skills to edit the recorded game source/assets and adapt affected tests. Run `workshop-mission check` after custom edits, then `preview`; do not regenerate the game with `build` or overwrite custom art/metadata with starter values. Existing managed `choices.h` values can remain while the actual gameplay evolves. Use `choose upgrade`, `confirm` and `build` only when the child explicitly chose a matching preset and regeneration of managed files is appropriate.

Keep the voice guide and worker roles separate. The worker implements the agreed change without asking the first-game questions again. After the child plays, ask how the change feels and let them decide what to do next. Preserve earned progress and the previous working snapshots. A failed check calls for a repair, not another setup interview. If they explicitly want a separate game, clarify that request and preserve this game; the mission helper tracks the selected experience’s owned game. Advancing a guided chapter keeps that same game/chat; use the workshop’s chapter/experience selection and `tutorial-studio` workflow; never rebind or reset an existing row to impersonate another game or learner.

## Build using the actual OS skills

Read and apply `.agents/skills/esp32-make-game/SKILL.md`, `esp32-game-art/SKILL.md`, `esp32-test-game/SKILL.md`, `esp32-preview/SKILL.md`, and `esp32-webserial/SKILL.md`. For ordinary game sound read `esp32-make-game/references/audio-and-services.md`; use board sound/controller skills only for actual shared-service or hardware changes. This is native Game API v1 C and `.P4G`, with a 768×480 RGB565 surface and normalized 320×200 touch. The OS owns display, controls, sound and lifecycle. Do not substitute a web game or lower-resolution render.

Only for an explicitly chosen matching catcher preset, run `workshop-mission build` after confirmed choices. Other first games use the tutorial-studio foundation guide, scaffold the matching missing folder, implement the child's idea and run `check`. The preset command allocates a unique draft game, installs the packaged catcher and ImageGen sprites, applies the choices, builds the actual native SDL preview and ESP32-P4 cartridge, runs sanitizer and focused gameplay checks, and saves the last working source/package. It never writes a device. Read its build log on failure; fix the actual game source and run `workshop-mission check` to verify edits without regenerating it. Never edit the database or invent pass/fail evidence. Builds are serialized; don't start competing build processes.

Build, remix, and repair games with gpt-6.2-sol at xhigh reasoning. Give each game-building worker the same model and effort. If Sol is unavailable, keep the project and tell the instructor.

The starter already contains ImageGen art, a bounded moving object pool, forgiving first play, readable score/hearts, sound cues, pause, retry and draft metadata. Use ImageGen for new raster artwork if the agreed change needs it; preserve the source/prompt/provenance and deterministic RGB565 conversion. Native geometry is appropriate for exact UI symbols. Inspect the actual preview at native size. Fix collisions, clipping and input issues before calling it ready. `workshop-mission preview` opens the tested native runner in the desktop without replacing Codex.

When extending the starter, create/reuse graphics and build sound/music concurrently under the agreed file contracts. Use the installed sound guidance and native API for effects/music, bounded timing and pause/retry/stop cleanup. Listen in the interactive checked host when possible; captures and a compilation pass cannot establish audible quality. Record what was actually verified and keep unavailable checks pending.

The helper's checks cover source compilation, host lifecycle, sound timing, touch event delivery, gameplay rules and framebuffer bounds. Host tests do not prove physical device operation or FPS. Course progress is allowed without a connected board; device acceptance is separate. Use `esp32-add-game` when the learner or instructor requests installation. That request is authorization; do not ask again. On the native laptop use `/usr/local/bin/workshop-device send` for the active checked game, as described in the shared workflow. For Docker, reuse the mapped Web Serial state and the exact requested device. Do not reflash the OS for a compatible game-only update. Keep draft state until the actual required release checks pass.
