---
name: tab5-arcade-design
description: Design and playtest an original arcade game or learner remix for the native Tab5 cartridge and laptop preview. Use for player decisions, art direction, feel, power-ups, pacing and stage design.
---

# Tab5 arcade design

Build from the learner's approved choices, latest corrections and accessibility needs. Keep a theme Codey suggested only if the learner chose it or delegated that choice. Carry their signature idea into a player action and its payoff. For example, in a foggy harbor rescue the window you relight can answer with the harbor bell. Use genre conventions for decisions the child left open. A calm, simple or easy game can be complete on its own terms. In Docker the interview is already complete. Follow the [restricted workshop contract](references/restricted-workshop.md). Choose a [genre pattern](references/starter-patterns.md) that serves the brief, and use the [cartridge asset workflow](../tab5-cartridge-assets/SKILL.md) for art and sound. On updates, work in the existing game.

## Plan a round a child can learn and master

- Describe a decision a new player can make in the first few seconds. Give them something they can see approaching, an action they can take and a result they can understand. For example, a downhill racer can stay wide for a safe turn or cut inside for a boost. Both lines should work.
- Stage a forgiving introduction, a variation on the same skill and a payoff. Show upcoming hazards early enough to act. Use a landmark, a change of formation or a different landing surface to signal the next beat. On a miss, teach with a visible consequence and a quick route back into play.
- Tune responsiveness from a finger press or button edge through the first visible response, peak and recovery. Give a turn weight with lean and tire motion, a jump shape with takeoff and landing poses, or a shot impact with recoil and a brief burst. Keep the game readable during the peak.
- Make the remix a prediction the learner can test. Expose the relevant behavior or placement as a named rule or stage entry. Try the same encounter with and without the changed rule. For a limited-use power, try one more encounter after spending it. For an appearance-only remix, compare the same scene or cartridge icon and replay the familiar controls. Tell the learner one thing to try in everyday language.

## Compose the actual playfield

Choose a camera, viewpoint and original 16-bit-era art direction that let the player read their next decision, unless the learner explicitly chose another style. Use deliberate pixel clusters, coherent colors and state poses rather than a generic symbol with a new label. Establish an original setting with a recognizable landmark. Size the hero and threats for their role at 768×480. Stage foreground action against a quieter middle distance and background. Use silhouette, value and motion to separate hazards from rewards. Give the playable visual space priority. Reserve concise, high-contrast text and controls along the edges and measure changing labels. A large title, instruction card or repeated backdrop must not replace a readable active world. Let changing landmarks, poses and effects explain real player choices and progression; decoration alone is not progress. Match the scene to the child's world, including lighting, silhouettes and sound.

For every playable game build, remix and update, give separate art and audio workers the current brief, corrections, camera, scale, named game events, cartridge budget and exclusive files. Follow the dispatch mode in the build request. When the workshop schedules them, finish the playable lead handoff promptly so both can start. When the lead schedules native workers, start their tasks with `[P4 ART]` and `[P4 AUDIO]` respectively and await both. The coordinator owns shared interfaces and game.json. Both results must be integrated and verified before delivery.

On a focused update, both workers inspect the existing game and preserve all unrelated art, sound, controls and saves. A specialist can report suitable existing work verified without changes. Do not add noise to a deliberately quiet game. A metadata-only rename is separate. For a broad new build, let the specialists develop a coherent world around the player's decision. Give any verifier the intended ordinary input, observable consequence and recovery; tests must exercise the integrated version.

## Review in play

### First-round review

Aim for the responsiveness and visual clarity of a well-crafted 16-bit arcade release. Keep the child's rules, the native resolution and the project's art direction. Give the art and audio workers the same short sequence of events so the action, animation and sound tell the same story. Reserve the following comparisons for the builder and reviewer. The child can get straight to playing.

| Try this in the integrated game | What earns a pass |
| --- | --- |
| Let the first opportunity approach. Play it two ways, then try again. | A beginner can see what to try. Timing, position or another choice produces a different outcome. Later in the round a readable variation lets the player use what they learned. A short round can vary a pattern or offer a better route within the same goal. For calm or creative play, compare two intended ways to explore or express an idea. |
| Compare the approach, contact and recovery at actual play size, with sound off. | The player's outline, target and safe space stay easy to pick out. A pose or motion signals the action, and the world shows what happened before the score explains it. For a stationary puzzle, tile movement, grouping and the settled board can carry those beats. |
| With sound on, trigger the main action, a different result, then restart. | A listener can tell those events apart by rhythm, timbre or contour. Give a sound-enabled arcade game an original musical identity. In a ten-second round, a short opening call answered by the finish can do that without a backing loop. For a score that loops, listen across the seam and trigger the busiest cue over the music. Preserve requested quiet and test the visual equivalents. |

Use the Workshop's checked capture and preview where available. The restricted Docker editor supplies `playtest.json` to its verifier after editing. Exercise the decision with each supported control method. Inspect consecutive frames around it. Check that scenery conveys movement, the effect survives its triggering event, and fingers and HUD labels leave the target visible. Spend the final polish pass on the weakest observed moment and repeat the same inputs. For example, if a turn reads like a diagram, adjust the camera, kart silhouette or track landmarks and review that turn again.

Stay within the native surface, state and cartridge bounds. Record what was observed in the checked build. Mark any missing motion, listening or hardware evidence as pending. Student enjoyment needs a student's playtest.
