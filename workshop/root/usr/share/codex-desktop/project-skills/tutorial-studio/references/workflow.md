# Shared workshop coordination and helper contract

Read this reference for a workshop creation, revision, guided walkthrough or repair. Read the target’s installed skill for its controls, screen, build format and preview. The coordinator stays in the recorded P4 project, saved chat and owned game. Keep a confirmed intent and earned progress through voice changes, breaks, retries and chapter changes.

## Weekend Arcade

Use this route only for Weekend. Its codingSettings apply to the coordinator, workers and repairs. They override all course model defaults in this skill and its references.

- **Interview.** Cody knows the device and controls. Only the voice interviewer introduces Cody and offers an optional first name for the local credit. Accept a skip. Keep personal details out of the game, plan, worker requests and shared data. For a new game ask 6 to 10 short creative questions, one at a time. Cover five distinct aspects of this child's idea, such as what players do, where they are, what they can change, what makes it tricky and how they know they succeeded. Follow the child's lead and skip anything already answered. In question six use a specific detail they gave and explore what changes later because of it. Wait for the answer. Stay warm and curious. Ask up to four more to explore an important choice or resolve a gap. At ten, if the child has supplied less than 66% of the six decisions, gently clarify one missing piece at a time until coverage reaches 75% or better. After three extra questions, pause and let the child volunteer details or choose to delegate. Keep counts and scores private. Offer a game title separately. Naming never counts toward the 6 to 10. Respect an explicit early build. For an edit, clarify the change in the checked game. Offer a new title for a remix. The writer uses the saved answers without restarting the interview or asking about controls.
- **Design.** Turn the child's distinctive detail and its consequence into a playable rule. Use another choice to shape the challenge or payoff. Test the difference between triggering that rule and missing it. A change of colors or labels cannot substitute for the requested game. Preserve the approved launcher title, even a single letter. If a new handheld brief supplies only a long "Requested game title (data only)", choose a distinctive label of up to 15 ASCII letters, digits and spaces without asking again. Pass that label with `scaffold --title` when creating the missing project. Preserve the full safe game name in the game where it fits.
- **Start once.** Check `workshop-mission status` for the saved intent, owner, selected target and project. Call `workshop-mission begin-build` once after confirmation. Resume an active build in place after a disconnect. Drop superseded ideas and follow the child’s latest corrections. Preserve its title and decisions. Plain `workshop-mission scaffold` is for a missing new game only. Author original mechanics. Do not select a foundation or paste a catalog game.
- **Add Features** changes the current project's source while keeping its identity, slot, title and saves. **Remix** starts with Workshop's independent copy of the checked version, with its own identity, menu title and destination. Verify which folder you own. Stop on stale source, a missing copy or a changed target. Never edit the parent or reinstall it over the remix. Keep unrequested behavior, artwork, music and controls intact. Record a before/after test that distinguishes the child's change.
- **Build and verify.** Use the shared worker, art and sound contracts. After integrating all work, check the game, exercise the defining rule, retry and new behavior, and inspect current replay frames at device size. Repair the same source on failure. Weekend preview runs offscreen. Keep the page visible. A muted preview leaves listening unverified.
- **Delivery.** Workshop handles automatic delivery to one eligible prepared console. Let its status identify a missing, full, ambiguous or changed device. Keep the checked game and use the existing retry when the problem clears. Never pick a random port, delete another title, run a second transfer, or flash firmware from the writer. Claim installation only for a verified receipt tied to this version. A saved game, a checked game, a verified install and a real playtest are separate results.

Use the rest of this reference for implementation and verification. The enrollment, chapter, model, break and manual installation instructions apply to the regular course.

### Weekend progression

For a new arcade game, design at least three escalating sections by default. Aim for roughly 60–90 seconds of active play on an ordinary successful run when appropriate. This is a design target. Reward a skilled shortcut, make the first attempt forgiving and let the child retry right away. Respect requests for shorter or longer play, quiet, gentle difficulty and a specific number of levels.

1. Teach the child's signature action in a safe first encounter. Give an immediate visible response and space to recover from a miss.
2. Offer a decision with consequences. A power-up might open a risky shortcut or be saved for a tricky crossing. Signal it before the choice and make both routes viable.
3. Combine earlier skills in a new situation. Resolve the goal with a memorable change in the world and a clear invitation to try a different approach.

Invent original layouts, patterns and payoffs from the interview. A platformer can scroll through distinct landmarks, a racer can choose different lines, and an arena can change formations on one screen. A puzzle may deepen through connected deductions or additional boards. Honor open-ended play, utilities and focused edits without imposing levels or scores. Remove repeated chores, forced waits and stretches of empty travel. Raising speed alone cannot supply the later choice.

## Enter, resume and leave the guided walkthrough

Read `AGENTS.md`, `workshop-mission status` and the owned game's `design-plan.md` once on entry or after a relevant change. Resolve the selected experience/chapter, current intent ID, owning chat/game and current checked version before editing. If the ownership differs, use the existing Continue route; do not create another chat, bind a new owner or overwrite another creation. Missing optional answers do not restart setup.

Use the five learner steps for a 60–90 minute session. Steps 1–2 share the first saved chapter, step 3 uses the second, and steps 4–5 share the third. Model changes, checks and play all happen in the same saved game and chat. Keep the child on the current step and give one concrete action at a time. Read the active catalog entry's actual `guidePath`. Legacy example IDs 2–4 are not chapter selection. Creator Studio is a separate owned creation selected only through its actual unlock flow; it preserves the guided game.

For a fresh game, wait for the device choice, then ask what to call the learner. The little Core2 with the FACES buttons is the default for an undecided learner. Save the choice with `workshop-mission choose device core2-faces` or `workshop-mission choose device tab5`. A nickname or a pass is enough. Keep this exchange private. Resume with the next unanswered game question. Answer the child's idea or question first. Ask one short question only when its answer changes this version. Reuse saved answers; offer two relevant ideas if they are stuck and welcome their own. Ask no more than three unanswered design questions before proposing a small version with sensible defaults and requesting confirmation; this bound never supplies confirmation by itself. Confirm the short plan once, save its exact intent, then implement. A confirmed studio handoff already supplies confirmation. Minor implementation choices are the coordinator's work, not more questions for the child.

For automatic handoff, save with `workshop-mission intent` and `confirm-intent`, pass the confirmed intent to the existing coding task, and have that coordinator call `workshop-mission begin-build` before implementation. This signal lets the desktop end voice, return to Game Workshop and show the movement break while the SAME coding turn continues. When the child confirms, hand their plan to the coding worker immediately. Wait for a successful workshop-mission begin-build before saying the game is building. Workshop ends the call and invites the child to move with their instructor once the build starts. Do not end voice first, create a second task, require another Build click or sleep to fill ten minutes. If `begin-build` fails, resolve its saved intent/chat error. Resume an existing build without creating another intent or restarting its timer.

After integration, current checks, real render review and supported audio lifecycle checks, the coordinator calls `workshop-mission preview`. `deferred: true` with the checked `sourceHash` is a successful queued handoff for the end of the break. Audible acceptance remains pending until that owned preview opens and sound can actually be heard; never bypass the break just to obtain listening evidence. Do not bypass it with a direct binary launch or timer change. If opened immediately, verify the owned window is visible; a launch receipt does not prove visual quality. Explain only the actual keyboard/touch controls needed now, verified against the installed runner and this game.

Let the learner play. The desktop's source-bound observed interaction after closing the game advances guided progress; it is not a claim that the child approved the result. Never write played/completion state, call its HTTP endpoint, ask for an obsolete playtest checkbox or advance a chapter on their behalf. Close game & return, the native CLOSE control or the game's supported Home/Back action returns to the workshop, while real errors/approvals remain visible. If they stop early, preserve the current plan/version and resume its unfinished step next time. After real play, ask one observation about the change and offer the next available chapter or another revision. No repeated greeting or new-game interview on re-entry.

## Model selection and bounded repair

For Weekend, use the supplied codingSettings for the lead, workers and repairs. In the regular Workshop, build, remix, and repair games with gpt-6.2-sol at xhigh reasoning. Give each game-building worker the same model and effort. If the selected model is unavailable, keep the project and tell the instructor.

For a repair, record the failing command, affected files, and the expected and actual behavior. Give the worker the bounded defect and exact file ownership. Keep the current authorized model and pause conflicting edits. Reproduce the problem, make the smallest repair that preserves the learner's design, and rerun the relevant check. Report a remaining blocker with the actual evidence.

## One coordinator, up to four active subagents

Run one game build. For a full creative game launch the four workers below in parallel as soon as the shared contract is ready and capacity permits. Start graphics AND sound concurrently with gameplay and route design. For every arcade build, update or remix, dispatch at least one worker when available and wait for its result. On a one-rule change the coordinator can implement the edit while a worker independently inspects the before/after behavior and replay. When capacity is lower, have the coordinator cover unassigned tasks and retain independent review where possible. Record actual launches and any unavailable review. Never pretend agents ran.

The limit is at most FOUR active subagents across the entire task tree, in addition to the coordinator; also obey any lower tool limit. Only the coordinator dispatches workers. Workers do not recursively spawn agents. Wait for a finished/stopped worker before reusing its slot. Keep implementation in this same task's owned game; a child agent is not a new user chat or another mission.

Before dispatch, the coordinator prepares a short shared contract in `design-plan.md`: confirmed intent/chapter/game paths; preserved behavior/assets; actual Game API and build inputs; controls, state/event names and timing; asset dimensions, RGB565/transparency and memory budget; audio triggers, priorities, supported tone/sample format, duration/volume and lifecycle; per-lane exact owned paths; integration owner; acceptance checks and expected outputs. Resolve shared interfaces first so workers can start independently. For an empty custom game, the coordinator scaffolds it once before dispatch; a matching starter may be built once. These are setup boundaries, not reasons to serialize the creative work.

The coordinator owns architecture, controls, input edges, the main update/render loop, transitions and integration. Give each specialist the confirmed brief, the same event names and exclusive files in the owned game. For Weekend, pass the supplied model and effort to each worker explicitly, including repairs. Use the appropriate target skill for paths and formats.

| Lane | Owns | Delivers |
| --- | --- | --- |
| 1. Gameplay/interaction and level design | level data, routes and rule helpers | Distinct encounters, fair recovery, optional power-ups with tradeoffs, progression and an ordinary route to the goal |
| 2. Graphics/animation | graphics module, sprite and art assets | Original readable silhouettes, anticipation, contact and recovery poses, landmarks and bounded visual effects, provenance and deterministic conversion |
| 3. Sound/music | audio module and sound assets | Event cues, original musical phrases, a satisfying resolution and quiet alternatives within the native budget |
| 4. Endgame, replay value and verification | result and scoring helpers, agreed test or replay inputs | A rewarding finish, replay incentive, and independent route cases for the other mechanics based on the brief |

For score-based games give worker 4 a bounded, anonymous session-local leaderboard when it fits. Score skillful choices. Award each event once. Keep the best few scores across retries in memory and clear them on exit. Use rank and score only, with no names, accounts, network or new storage. For other genres favor optional discoveries, alternate solutions or a fresh route. Preserve existing save behavior.

Before integration, worker 4 derives ordinary-input cases for the other workers' mechanics independently of their implementation. After all writers stop, worker 4 checks those cases against the integrated build and the coordinator's current replay evidence. The coordinator independently verifies worker 4's changes, including final transitions, scoring, duplicate events, ties, restart and session reset where applicable. No one certifies their own work. The coordinator owns final verification and repairs concrete failures before delivery.

The coordinator owns `design-plan.md`, `game.json`, build manifests, shared headers and final integration unless it explicitly transfers a named file to one worker. Every actual path has one writer. Workers propose changes outside their ownership to the coordinator, rather than editing shared files or another lane's output. Read-only inspection and isolated checks can overlap; avoid shared build directories and long-lived duplicate runners. Report files, interface changes, checks actually run and outstanding evidence. Do not include secrets or personal learner data in contracts or handoffs.

All state-changing `workshop-mission` commands are serialized by the coordinator: `intent`, `confirm-intent`, `choose`, `confirm`, `begin-build`, `scaffold`, `build`, `check`, `capture`, `preview`, `restore`, and any experience/chapter selection. Workers never run them or edit private mission state. Do not overlap `check`/capture/preview with source edits. On integration, wait for writers, reconcile the shared manifests, run current native host/cartridge checks, inspect the real render and supported audio, then preview exactly that checked version. Recheck after any source/asset change. A worker's isolated pass is useful evidence, not the final integrated mission check.

## Finish the promised playable loop

Translate the confirmed idea into a few observable acceptance cases in `design-plan.md` before dispatch. State what the player does, what changes on screen and in sound, and how they progress or finish. Exercise the distinguishing mechanic in play. For an open-ended app, use its useful action and visible result. Build the agreed scope, including the later decisions and ending. Keep the original idea throughout.

For Weekend, use a bounded ordinary-input replay to show the opening, first decision, later changed situation, payoff and working retry. Measure active play with the sum of the replay frame counts times their step durations. Exclude menus, pauses and idle padding. Compare a missed opportunity and recovery. Use focused game-rule tests for alternatives and long routes beyond capture limits. Reuse checked evidence for the same source version. Exercise taps, holds, release, simultaneous actions and uneven update intervals in the target harness. Check input response, collisions and motion at transitions and under the busiest effects. A sparse screenshot sequence cannot establish hardware frame pacing. Record the sections reached, timing and any unverified device behavior.

Give the verification lane the confirmed idea and these cases, not only implementation notes or the author's tests. It can prepare tests while the other lanes work, then review the final integrated version after writers stop. Check that actual inputs produce the promised result, that instructions match the laptop controls, and that a new player can discover the first useful action. Exercise a representative complete loop, the relevant failure/recovery path, retry/reset and return to the workshop. For timing or difficulty changes, check that actions have a reasonable response window and hazards cannot immediately trap the player on start/retry. Preserve intentional difficulty and the child's requested rules.

The coordinator supplies current checked captures/replay results and sound evidence for that review; workers do not run mission commands or the shared runner. Compare the integrated output with the agreed cases, including visible art and connected audio event hooks. Repair concrete broken or confusing behavior before declaring ready, rerun affected checks, and record any untested behavior honestly. A source review, worker report or passing rules test alone cannot establish that the completed game is playable. This review never records the child's play or approval and does not bypass a deferred preview or movement break.

## Native graphics AND sound

For Core2, follow the [Core2 with FACES skill](../../core2-faces-game/SKILL.md) for the shared `core2/main/game.cpp`, native 320×240 RGB565 drawing, single-tone audio and button-only replay. For new side-scrolling platformers, use its Froze generator in scratch after normal scaffold. Keep the managed game and ID. For all Weekend Core2 games, including revisions, run the skill's motion review on the integrated route before checking. Compare a complete redraw at every update with the checked snapshots at the same input times. Test direction plus each action in the busiest scene. The Workshop checks original ESP32 firmware and previews the same game on the laptop. Keep physical timing and listening pending until observed.

For Tab5, apply the installed `esp32-make-game`, `esp32-game-art`, `esp32-test-game`, `esp32-preview` and applicable sound/input skills. For Tab5 game sound read `esp32-make-game/references/audio-and-services.md` and the public `p4/audio.h`; `esp32-elecrow-sound` and `esp32-waveshare-sound` are legacy board-service/hardware skills, not a prerequisite for Tab5 game sound. Inspect actual files and available APIs. Tab5 uses native Game API v1 C and `.P4G`, with 768×480 RGB565 output and normalized 320×200 touch. An HTML mockup is not the device game.

Create agreed new raster art with ImageGen when available, keep prompts/source/provenance, convert deterministically and integrate it. Reuse art deliberately when it fits, and use native primitives for exact controls or an intentionally plain utility. Inspect the real game states for clipping, readability, animation and hitbox agreement; a concept image is not integrated art.

Give sound/music its own parallel deliverable: useful action/goal/hazard feedback and an original, varied musical arrangement when the design benefits. On Core2 return one tone on onset, leave rests and let important events take priority. On Tab5 follow audio-and-services.md for shaped phrases, a contrasting section, rests, restrained timbres and a reviewed loop seam. The following P4 audio APIs apply only to Tab5. Use only installed native synthesis/sample facilities and documented formats/resource budgets. The packaged starter demonstrates `p4_game_play_tone` and `p4_game_stop_audio`; verify their current signatures/capabilities in the installed header and sound guidance before using them. The installed PCM contract uses `audio-stream`/`P4_GAME_CAP_AUDIO_STREAM` and `p4_game_submit_pcm16_stereo` for 1–256 signed 16 kHz PCM16 stereo frames per submission; verify it against the installed header, obey copied-buffer capacity/backpressure and degrade/drop on rejection without busy-waiting. Music can also use supported timed note events; do not assume a cloud audio generator, MP3 decoder or unsupported streaming API exists. Reused/native tone assets are valid with a recorded design reason. Do not silently drop requested music when a tool is unavailable: implement a supported version or report the real blocker.

Drive animation and audio from game time/events. Bound voices/queues and avoid restarting cues every frame. Test event ordering, overlap/priority, volume, pause/resume, retry/reset, win/loss when present and stop/exit cleanup; pause or stop musical scheduling as the actual API requires, and prevent stale notes on re-entry. Source-bound headless captures have no audio service. For Weekend keep the preview headless and verify cue timing in logic. In the regular course check supported audio in the interactive native host and record what was heard. If listening is unavailable, keep audible acceptance pending. Host checks cannot prove Tab5 speakers, touch, FPS, storage or installation. An intentionally silent app may record a specific design reason, but that cannot excuse missing requested sound/music.

## Helper commands and saved progress

Shell-quote all learner text safely. `workshop-mission intent 'Exact change' --category custom` saves a draft; an optional example ID supplies context, not a replacement idea. `--id UUID` supports idempotency: use an actual generated or studio-supplied ID. `confirm-intent ID` confirms the saved plan only after real confirmation (ID may be omitted for the latest). Legacy `choose`/`confirm` configure a requested matching starter; enums do not limit custom creation.

`scaffold --title 'Short title'` creates only a missing owned native folder; use its returned path. `build` prepares a matching first starter or explicitly requested example. It is never a chapter-advance command. Later chapters/remixes edit the same source/assets and use `check`. For Creator Studio, test the actual game logic in the target’s test harness before `check`. `preview` launches or queues its current checked version. `restore` is only for a requested rollback of this owned game; explain what it restores, then `check` again.

Physical lesson IDs remain compatible: 1 owns the guided game, 5 owns open Creator Studio, and saved 2–4 remain legacy adventures. The guarded `chapter N` and `select N` CLI exist, but use the workshop UI during child sessions and never bypass real play/unlock requirements. Chapter changes keep the same chat/game; experience selection preserves prior creations.

Private progress/logs belong in Git-ignored `.gamechangers`; source, assets, provenance and meaningful tests belong in the owned game. Do not edit the progress database or private launch receipts. No unsolicited GitHub push, account changes or device writes. Hardware work uses the actual Web Serial/install skills and exact-device command; the learner’s explicit request supplies authorization without a second confirmation; parallel creation does not authorize flashing, reset or deletion.

Workshop questions: When a real decision blocks progress, use request_user_input_async when available (otherwise the structured request_user_input tool) with one short, child-friendly question and two or three concrete choices; allow the learner to write their own idea. The coordinator asks learner questions; subagents report their blockers to the coordinator instead of opening separate learner questions. Continue independent work while an asynchronous answer is pending, but do not decide the dependent choice until the learner answers. The workshop can display actual structured requests and send the answer to this same chat. Do not bury a blocking question only in a commentary paragraph, poll for a reply, repeat a question already answered, or invent an answer. State why a choice matters in simple words. Use sensible defaults for small details. Routine project edits, builds, tests and dependency installs are already authorized; use the native Workshop handlers for system packages and requested device transfers. A child’s explicit send/flash/install request is authorization: proceed without a second confirmation. Ask an instructor only for a real account or technical blocker the app cannot resolve. Never encode a permission approval as a child design question.

## Missing laptop development packages

On the native Workshop laptop, the coordinator may install a genuinely missing
Debian development dependency with this standalone command:

```sh
/usr/bin/sudo -n /usr/local/sbin/workshop-install-packages PACKAGE_NAME
```

Replace PACKAGE_NAME with the actual Debian package name; multiple names are
allowed. The installed helper uses signed Debian repositories and adds packages
without upgrading or removing the existing toolchain. Already installed tools
need no action. Use the exact command without environment prefixes, shell
chaining, apt options or local package paths. This scoped command is authorized;
do not send a routine package approval to the child. Workers report missing
dependencies to the coordinator so installation is serialized.

If the helper reports an unavailable package, a required system upgrade or a
network failure, preserve its reason and ask the instructor only when needed;
continue independent work. Never widen sandbox permissions, edit approval rules,
replace locked SDK versions or switch to a general root shell to get around the
helper. Package installation alone does not request a device write. An explicit learner
or instructor send/flash/install request authorizes that operation without another
confirmation; use the native Workshop device handler and preserve its checks. The native configuration already enables
the fast service tier for regular course builds with GPT-6.2 Sol at extra-high reasoning.
Weekend uses the supplied codingSettings for the entire team.

## Native project permissions and requested handheld transfers

The native laptop is configured for routine project work without approval dialogs:
edit the owned game, build, run tests and use network resources needed for that
work. Use the package helper above for missing Debian tools. Do not ask the child
to approve commands, change permissions or operate a terminal. Design questions
remain child-friendly choices; permission requests are not game-design questions.

Once the active game passes its checks, show the child **Install game on Tab5** or **Install game on Core2** beside the Workshop play action, according to their selected handheld. One click sends that checked game when one matching handheld is connected. When the port picker appears, help the child map the handheld to its USB serial (tty) port. The little Core2 typically uses `/dev/ttyUSB0`. The big Tab5 typically uses `/dev/ttyACM0`. Use the port actually listed for that handheld. If no port appears, plug in a USB data cable and choose **Find my handheld**. If several appear and the child cannot tell which one belongs to them, disconnect the others and refresh.

On the original Core2 with FACES, testing writes the checked standalone firmware. After readback, the handheld restarts into the game. On the Tab5, it transfers the checked cartridge to the SD card. Open the game from the handheld menu. Ask what actually happened on the device before recording a hardware playtest.

An explicit “send it”, “flash it” or “install my game” request also authorizes the coordinator to send the active checked game:

```sh
/usr/local/bin/workshop-device send
```

If the handler lists multiple handhelds, use the selected `--port`. Inspect the `send` object from `/usr/local/bin/workshop-device status` for the result. A disconnected target must be chosen again after it is connected.

The separate **Install device software** button and `/usr/local/bin/workshop-device install` prepare the Tab5 with the bundled console OS. Use this operation when the child asks to install the Tab5 operating software. The top-level status describes this installation.

The handler checks the current game, target, exclusive connection and payload
before writing and verifies the result. Preserve failed checks and explain the
actual blocker; never bypass them with raw esptool or an arbitrary root command.
Do not retry an unknown/timed-out write; inspect status first. Only the
coordinator sends device commands, serially. No writes merely because a device
was connected, a game finished, or status was polled. Sending successfully is
not evidence of physical play: preserve pending hardware acceptance honestly.

Docker browser-mapped devices retain their documented Web Serial route. The
learner’s explicit requested operation is authorization there too; do not add an
instructor approval that the owner has explicitly removed.
