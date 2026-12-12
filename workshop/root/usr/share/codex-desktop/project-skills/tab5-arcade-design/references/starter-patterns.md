# Starter patterns

Use the branch that fits the agreed game. The scenarios below are examples the learner can change. Supply a genre-informed world, visual response and sound vocabulary around their explicit choices; these examples are not mandatory mechanics or asset quotas. Favor original 16-bit-era silhouettes and state poses, reusable terrain and landmarks that reveal where play is going. An existing game's focused update keeps unrelated presentation.

Handoff examples: for a racer, art ties lean and roadside motion to steering/speed while audio distinguishes boost onset from verge recovery; for a side-scroller, art makes takeoff, contact and route landmarks legible while audio places short original notes at jump, landing or delivery; for a puzzle, art makes selection and changed relationships clear while audio marks a useful change or undo. A calm or silent game may express all of these visually. Give workers the actual state/event names rather than asking them to invent duplicate gameplay logic.

## Track racer

Inspect the installed `/usr/share/codex-desktop/tutorials/foundations/track-racer/` when authoring a kart game. The editable `starter.c` provides a chase view, and `rules_test.c` exercises its original rules. Under `files/`, the Ember kart, GameChangers boost star and launcher artwork have editable sources and provenance in `assets/`, packed graphics in `src/` and their converter in `tools/`. Adopt pieces that fit the learner's theme. In the generated Docker game, adapt the descriptor, include paths and template variables to the assigned identity and list the actual C files in the manifest. In the Workshop the scaffold sets up its owned game copy. Edit an existing remix in place.

For a baseline on a pilot laptop with the checked racer preview installed, open the course's Pocket Rally demo in the Workshop. After edits use the owned game's checked capture and preview for evidence about *that version*. Keep the baseline source, baseline runner and modified game's results identified separately.

For a kart racer, start with the picture the driver needs as the next corner approaches. A chase view can project horizontal road strips from a narrow horizon to a wide foreground. Curve each strip with course distance and advance curb patterns, lane marks and roadside sprites using distance traveled. Place a distant landmark against a slower-moving skyline. Scale, clip and overlap roadside objects by depth. A follow-camera overhead racer can use layered scrolling terrain, kart headings, banking poses, tire trails and a clear racing line. Keep a full-course diagram small if the driver needs one.

Give each section an identity and a decision. A forgiving opening straight can introduce steering. A turn beneath an orchard arch can offer an inside boost with less room to drift wide. Show the pickup early, leave a steady outside line and let a runner recover from the verge. Animate steering, collection, boosted speed and recovery through game state. The opening frame should show a recognizable vehicle, its direction, and a place worth driving toward.

Keep world progress and lateral position independent of projection. Put bends, landmarks and gates in editable course data. Count a lap only after the required ordered markers. For a remix, move the boost from the straight to the turn, predict which route will be faster, then run both. Verify steering response, ordered progress, pickup duration, off-road recovery and retry. Inspect the same bend on approach and exit so the speed and intended line are visible.

## Formation shooter

When a learner chooses Star Patrol, start with the working `arcade-shooter` copy. Six robots arrive in pairs in each of three sectors. The spark warning locks onto the player's lane before the volley. Sliding aside after the warning keeps the ship safe. A pilot can clear a gold scout early or wait for its dive to earn a medal. Touch drags steer and fire together. Reuse the original purple and teal robots, cobalt ship, impact frames and nebula in `assets/`. The editable converter is `tools/pack_patrol_art.py`.

For a shield remix, let the player earn a charge by collecting a star. Try the same incoming spark after skipping the pickup and after earning it. Compare the heart count, check that the ring vanishes on use, then fly on or retry. For a new shooter, choose a formation and a reward that fit the child's world. Capture the warning, the player's choice and the consequence with sound off as well as on.

## 2D side-scroller

Use `side-scroller` for the movement and camera foundation. For this course, aim for about 45 seconds of active play from first movement to the goal on a clean beginner run. Set route length from the actual movement speed and time spent jumping or exploring. Time an end-to-end run with pauses, menus and retries excluded. A short simulator milestone can prove a jump while a full playthrough measures the level.

Introduce the jump on safe ground, vary the spacing or height, then combine it with the child's power-up before a visible finish. Place a landmark at each transition, give far scenery slower scroll, and lead the camera enough to reveal the next landing. Give the avatar a distinct pose for rising, falling and landing. Match the visible contact feet to the collision point. A stored high jump might reach a sunny upper path while the lower route stays open. Check both paths, a missed landing, recovery and a fresh retry. Record the observed time and who or what played the run.

## One-button timing or hopping

Keep the requested tap/A control. Build a visible timing choice around an approaching target, reachable landing or changing opportunity, with immediate takeoff feedback and a readable reason to wait or act. Introduce the rhythm safely, vary one element, then combine what the player learned. A miss can lose a streak, change the next opportunity or return quickly to a safe position; it need not cost a life. Keep an intentional very easy or accessible version forgiving. Preserve any requested target count, character, colors and correction. Choose scenery, poses and small stage details that make this specific world recognizable.

Compare a deliberately timed input sequence with an ordinary mistimed press and continuous or rapid repeated input. If blind repeating is always equally good, refine the timing cue and consequence unless repetition itself is the requested activity. Test press/hold/release and one-handed restart. A short technical milestone can show a catch while quality captures show the approach, missed opportunity, recovery and later variation. Do not shorten the entire game to that milestone.

## Calm toys, creative apps and simple play

Keep the child's chosen pace and purpose. A drawing toy can offer expressive strokes, satisfying snapping or playful transformations; a gentle collector can use changing arrangements and clear responses without punishment. An undo, reset or alternative creation may be the relevant recovery. Do not invent a failure state, timer, enemy or precision challenge solely to satisfy an arcade example. Explain which scenario roles do not apply and show the meaningful interaction that does.

## Other course options

| Genre | A readable decision | A remix with a visible consequence |
| --- | --- | --- |
| Maze chase | A pursuer signals a turn at a fork. Take the long clear path or loop back for fruit. | Move a gate and compare escape routes. |
| Drifting ship | Coast to collect salvage or thrust away before a tumbling rock crosses the route. | Tune thrust or coast drag and compare stopping distances. |
| Tilt marble | Read the rim of a pit and brake on a grippy patch before a narrow bridge. | Change one patch's grip. Check the same physics with tilt and the touch/button fallback. |
| Lane defense | Preview range and an approaching wave. Choose the bend that keeps it in range longer. | Move one build spot and count how many runners make it through. |
| Flight | Bank to line up with visible gates and level out above a marked landing strip. | Move a gate or change its height and compare the approach. |
