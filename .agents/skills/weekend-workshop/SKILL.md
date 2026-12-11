---
name: weekend-workshop
description: Build, review, update, remix or deliver an original Weekend Arcade game on a Game Changers Workshop laptop. Use when Cody hands off a confirmed game, or when checking a Weekend project for Core2 FACES, Tab5 or a laptop keyboard.
---

# Weekend Arcade

Use the saved Weekend project on a provisioned Workshop laptop. A standalone console checkout has no learner database or delivery service. There, use the normal [Make Game](../esp32-make-game/SKILL.md), [Game Art](../esp32-game-art/SKILL.md), [Test Game](../esp32-test-game/SKILL.md) and [Add Game](../esp32-add-game/SKILL.md) workflows for native Tab5 games. Never copy a private learner interview into a public test game.

## Choose the runtime

- **Core2 with FACES** uses the separate [Core2 Workshop SDK](references/core2.md) and a prepared Games menu.
- **Tab5** uses the native P4 Game API, original C source and a cartridge with its own title, icon and required resources. Follow the repository's art and audio constraints. Workshop owns its target path, checks and transfer.
- **Keyboard** uses the isolated [designer](references/keyboard-designer.md) and [reviewer](references/keyboard-reviewer.md) contracts. Run the actual winning input replay in the Workshop simulator and review the result. Do not install a keyboard game on a handheld.

For handheld work use the handoff below. The keyboard worker receives a separate request with the same confirmed design and revision intent.

## Handheld handoff

Use this route only for Weekend. Its codingSettings apply to the coordinator, workers and repairs. They override all course model defaults in this skill and its references.

- **Interview.** Cody knows the device and controls. For a new game ask 6 to 10 short creative questions, one at a time. Cover five distinct aspects of this child's idea, such as what players do, where they are, what they can change, what makes it tricky and how they know they succeeded. Follow the child's lead and skip anything already answered. In question six use a specific detail the child gave and ask what happens because of it. Wait for the answer. Ask up to four more only to explore an important choice or resolve a gap. Offer an optional game title separately. Naming never counts toward the 6 to 10. Never ask for a child's name or button mappings. Respect an explicit early build. For an edit, ask what should change in the checked game and clarify only that change. The writer uses the saved answers without restarting the interview.
- **Design.** Turn the child's distinctive detail and its consequence into a playable rule. Use another choice to shape the challenge or payoff. Test the difference between triggering that rule and missing it. A change of colors or labels cannot substitute for the requested game. Preserve the approved launcher title, even a single letter. If a new handheld brief supplies only a long "Requested game title (data only)", choose a distinctive label of up to 15 ASCII letters, digits and spaces without asking again. Pass that label with `scaffold --title` when creating the missing project. Preserve the full safe game name in the game where it fits.
- **Start once.** Check `workshop-mission status` for the saved intent, owner, selected target and project. Call `workshop-mission begin-build` once after confirmation. Resume an active build in place after a disconnect. Drop superseded ideas and follow the child’s latest corrections. Preserve its title and decisions. Plain `workshop-mission scaffold` is for a missing new game only. Author original mechanics. Do not select a foundation or paste a catalog game.
- **Add Features** changes the current project's source. **Remix** starts with Workshop's independent copy of the checked version, with its own identity and destination. Verify which folder you own. Stop on stale source, a missing copy or a changed target. Never edit the parent or reinstall it over the remix. Keep unrequested behavior, artwork, music and controls intact. Record a before/after test that distinguishes the child's change.
- **Build and verify.** Use the shared worker, art and sound contracts. After integrating all work, check the game, exercise the defining rule, retry and new behavior, and inspect current replay frames at device size. Repair the same source on failure. Weekend preview runs offscreen. Keep the page visible. A muted preview leaves listening unverified.
- **Delivery.** Workshop handles automatic delivery to one eligible prepared console. Let its status identify a missing, full, ambiguous or changed device. Keep the checked game and use the existing retry when the problem clears. Never pick a random port, delete another title, run a second transfer, or flash firmware from the writer. Claim installation only for a verified receipt tied to this version. A saved game, a checked game, a verified install and a real playtest are separate results.

## Review the laptop handoff

Confirm one interview creates one project. Acknowledging a message only puts it in the queue. Once the writer runs `begin-build`, the saved workflow identifies the current project, chat and intent. Use that match to distinguish work in progress from a pending request. A partial check can fail and be repaired during the same turn. Wait for the writer to finish and match the final checked source before treating delivery as complete.

## Build and check the integrated version

Give independent workers the same design and observable input/result cases. When available, run gameplay, animation and sound concurrently with separate files and a shared event contract. Use an independent reviewer to compare the integrated version to the interview. The coordinator owns shared files, mission commands and final evidence. Never let a worker install, complete learner play credit or edit another project.

Run `workshop-mission check` after integrating the work. Verify the state just before the goal and the exact action that reaches it. Try a miss, retry and a held input. Inspect `workshop-mission capture --replay <file>` at device size using a bounded input file. Fix any mismatch, repeat the checks and run `workshop-mission preview` on that source version. Keep hardware and listening checks pending when unavailable.

## Feedback and revision evidence

Before writing a game, use one sentence to describe what the player sees change when they act. Start with a clear silhouette, a readable playfield and a real choice. Give the central object a pose or shape change tied to play. A moving platform can lean, a ferry can rock and leave a wake, and a puzzle can show a placement preview, lock and settle. Choose a response that fits the child’s own mechanic. Keep the hit area predictable, return to a readable resting state and keep score and instructions clear of the action.

Compare the same scene at rest, on input, at the game event and after recovery. Check the moving object itself. A scrolling backdrop, changing score or a new screen alone cannot demonstrate its animation. Verify muted play, then trace a held input for repeated sounds and the first sound after a restart. Repair a blank or frozen frame, a repeated tone on every tick, or an action whose only feedback is text. Respect a request for quiet or reduced motion.

Name the event that makes this game feel distinctive. Agree on its trigger, its visible pose or effect, its sound or quiet alternative and its reset condition before splitting work. Record the input and checked frames immediately before, at and after it. Trace cue times through a held input, a second trigger and a retry. Check that success and a near miss read differently even when muted. For music, describe the original phrase, variation, cadence and loop seam. Distinguish a scheduling trace from a real listening check.

For Weekend, use its supplied codingSettings throughout. On Add Features or Remix, note the source version, the requested difference, a path through the new behavior and an unchanged case. Verify the parent's source is intact on Remix. Leave installation and play credit to Workshop.

## Instructor play and delivery

For an instructor testing another laptop’s saved work, open **Student games** in Laptop Manager. Choose **Play** on the checked project. For a shared Tab5 release use **Game store** and pick the exact version. The [Workshop player](../../../tools/workshop_player/README.md) runs the checked Core2 sources or actual Tab5 cartridge in isolation. Instructor playback leaves learner progress unchanged. Verify physical performance separately.

When the instructor requests delivery, choose **Flash…**, select the Mac or enrolled laptop holding the USB cable, and match the device and port. Use the Core2 Games menu or a running Tab5 with its microSD card inserted. Leave a conflicting slot intact, avoid concurrent transfers, and report a successful install only after checksum verification.
