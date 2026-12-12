# Review the rendered game, not just the art

The workshop pilot passed framebuffer/ASan checks while an opening instruction
was clipped to “Missed stars cost a he…” and heart icons crowded together.
Those are presentation failures even though no memory access was out of bounds.
A generated asset, successful conversion or `opened: true` receipt cannot close
this visual check.

Review the changed game at its actual 768×480 RGB565 surface. For a whole-scene
art change, inspect opening, active play, pause and results where those states
exist. For a narrow fix, inspect the affected state and neighboring layout.
Use the agreed design and existing controls; do not add screens or questions to
an app that does not need them.

- Fit all visible instructions and labels inside their intended panels. Measure
  using the game's actual font/glyph metrics. Wrap, shorten wording without losing
  meaning, or adjust layout; never silently crop the end of an instruction.
  Check the actual title and largest reachable score/counter values.
- Keep hearts, scores, pause/Home controls and captions clearly separated.
  Check active play with the maximum HUD count, moving objects and effects;
  a quiet title screenshot does not prove the HUD remains readable.
- Make moving targets and hazards easy to distinguish from scenery during
  active play. A decorative star must not look like a catchable star. Judge
  foreground/background contrast, scale and visual clutter with the opening
  modal gone; tune the composition while keeping the agreed art style.
- Check both movement edges and the full animated sprite extent. Visible players,
  pickups and hazards should agree with their hitboxes. Deliberate entry/exit
  clipping is fine when readable; accidental cut-off actors or alpha fringes are
  defects. Keep native 768×480 output and canonical 320×200 touch mapping.
- Check the relevant animation start/end, pause/resume and retry/reset states.
  A sprite-sheet still alone cannot prove movement, cleanup or transitions.

## Coordinated review

Use [the shared workflow](../../tutorial-studio/references/workflow.md) for workshop build ownership, GPT-6.2 Sol at extra-high reasoning, bounded repair and guided entry/exit. The verification lane can review graphics while the sound lane implements its separate module, but the coordinator waits for all source writers and integrates before source-bound `check`, `capture` or `preview`. Never run those state-changing commands concurrently or count an earlier worker snapshot as final acceptance.

Visual and audio acceptance are separate evidence for the same integrated checked game. Review sound/music in the interactive native host, including cues, volume/overlap, pause/resume, retry and exit cleanup. Captures contain no audible output. When listening or image inspection is unavailable, record the corresponding acceptance as pending instead of inventing a pass. No automated evidence records the learner's actual play.

## Packaged native frame capture

After `workshop-mission check`, run `workshop-mission capture` for the opening
screen. It links the exact checked game objects and public Game API in the
workspace sandbox, without SDL, display access or new dependencies. The JSON
result gives PNG paths and an `evidencePath` under private `.gamechangers/captures/`.
Read those images with an available image-view tool. The command does not open
USB, start a model, change game source/progress, or mark a child as having played.
An older checked build without capture fingerprints needs one ordinary `check`;
do not edit the saved fingerprints to bypass this.

For other states, write a small replay in `.gamechangers/review.json`, then run:

```sh
workshop-mission capture --replay .gamechangers/review.json
```

For a game where A starts and START pauses, this example captures the opening,
active play and pause. Adapt inputs to the actual game's agreed controls; a
capture label does not prove that the named state was reached.

```json
{"schema":1,"steps":[
  {"frames":0,"capture":"opening"},
  {"frames":1,"buttons":["A"]},
  {"frames":120,"capture":"playing"},
  {"frames":1,"buttons":["START"],"capture":"pause"},
  {"frames":60,"capture":"pause-later"}
]}
```

Each frame defaults to 16 milliseconds (`dtMs` may be 1–100). Buttons are the
held set for that step: UP, DOWN, LEFT, RIGHT, A, B, START, BACK. Repeating A in
two adjacent steps keeps it held; include a frame with no buttons to release it
before another press. `touch:[150,100]` uses canonical 320×200 logical coordinates
and passes through the same public input mapper as the real host. Omitting touch
releases it. The top-left Home region can cause an actual Back/exit. A zero-frame
step only captures the current image: omit its input/timing fields. Replays allow
1–256 steps, 6000 total frames and 1–16 uniquely named captures; names contain
letters, numbers, hyphens or underscores. Input is bounded JSON, not arbitrary
code. Framebuffer dimensions follow the descriptor (normally 768×480 for Tab5).

Screenshots preserve the runner's CPU framebuffer between renders and check
row-stride/outer guards with ASan/UBSan. Required audio, storage/save and device
services are explicitly unsupported by this headless helper; packaged resource
payloads also require interactive review. Optional unsupported services remain
unavailable, and evidence lists descriptor/available capability masks. Do not
claim audio, saved-game behavior or device acceptance from these images. Use the
real interactive runner for those requirements. If the game exits before a
requested capture or changes during the run, the evidence is marked failed.
Read the returned `capture.log` path; correct the cause instead of fabricating a
successful frame. A visual defect does not become a pass just because rendering
and memory checks succeeded. When image inspection is unavailable, record visual
acceptance as pending. The native runner itself supports `--frames`, not a
`--screenshot` flag.

After a concrete defect, add a narrow regression when it can detect recurrence:
for example, actual text-width/panel bounds or non-overlap of HUD slots. Keep
framebuffer guards and sanitizers, but do not describe them as visual review.
Update `design-plan.md` with the checked source version, reviewed states and
image paths, what was corrected, and any remaining visual or device checks.


## Drawing and painting apps

These checks apply when the agreed creation has freehand painting or erasing.
Use the actual app's controls and canvas; they are not extra interview questions.

- Draw a fast diagonal stroke with widely spaced touch samples. Paint and eraser
  should form continuous strokes. Release, move elsewhere, and draw again:
  separate strokes must not connect across the pen lift.
- Hold a stationary touch for at least twenty seconds, then draw and erase.
  Idle frames must not silently consume a finite point/segment list. Exercise any
  storage limit in a focused native test; either keep drawing within a bounded
  representation or show an understandable limit and a working way to continue.
  A fixed-size canvas buffer or coalesced segments are possible designs, not
  requirements. Respect the device's memory budget.
- Test corners and a fast swipe toward each canvas edge. Clip the full brush,
  eraser and stamp extent, not just the touch center. Paint must not overwrite
  toolbars, Home, labels or margins.
- Make the selected color/tool obvious and keep tool labels readable at the
  native size. Check color changes, stamps and erasing after earlier work; Clear cancellation
  keeps the picture, confirmation clears it, and drawing works afterward.
  If saving across sessions was requested, test that separately in the real host.
- Use the public touch mapper for the top-left Home region as well as keyboard
  Back. The app must honor Back even when the mapped input also contains touch.

Keep a small source-bound replay for representative visual states and meaningful
native assertions for stroke separation, capacity behavior and canvas bounds.
Inspect the rendered result. These automated checks support, but never record,
the learner's actual playtest.
