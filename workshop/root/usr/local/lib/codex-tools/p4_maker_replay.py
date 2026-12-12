"""Read the bounded, declarative player inputs for one cartridge's simulator check."""
import json
from pathlib import Path

PHASES = ('start', 'action', 'outcome', 'restart')
BUTTONS = {name: 1 << bit for bit, name in enumerate(('UP', 'DOWN', 'LEFT', 'RIGHT', 'A', 'B', 'START'))}
MAX_FRAMES = 1800
MAX_ROWS = 128
MAX_BYTES = 32768

AUTHOR_GUIDE = '''Implement the player experience first, then write playtest.json for this version with four ordered input phases (start, action, outcome, restart) and an outcome_probe. Each phase holds steps such as {"frames":1,"buttons":["A"]}, {"frames":2,"touch":[160,100]}, or {"frames":4}. Insert neutral frames between taps or repeated presses. Use 1-600 frames per step, up to 128 steps and 1800 total frames. Buttons are UP, DOWN, LEFT, RIGHT, A, B, START. The runner checks BACK and replays action after restart.
Each simulated tick advances exactly 16 milliseconds. Include the two extra neutral ticks after EVERY phase when timing a jump, moving target, cooldown or firing window. Derive the route from the actual motion and input code; place inputs comfortably inside their valid windows. Keep the game responsive to real device elapsed_ms.
Touch events use 320x200 coordinates; render and outcome probes use 768x480 pixels. Compare touch and hitbox in the same coordinate system. For example a logical tap at (160,180) hits physical pixel (384,432). A logical x range 116..204 must also be scaled if compared with the pixel position. Verify that taps on the actual moving objects or controls exercise the requested mechanic.
Use the five named fields directly in the root object, with optional controller and action_probe fields. The separate controller-only run repeats the same phases, mapping a screen touch to A when the step has no buttons. If your controller path uses different inputs or timings, add a "controller" object containing the same four phases with only buttons and frames. Both paths must reach the visible result, restart and play again. The examples above describe step syntax only, not a game design. Choose the input path, timings and visible milestone from the implemented mechanic. A longer game can use an early meaningful milestone within the replay budget; it must still deliver its intended progression outside that short route. Do not reduce a game to a small number of stationary taps to match a sample test. Choose a probe from a real result or milestone that exists for the player, with a color and rectangle derived from the actual palette and draw code.

Make the goal and touch controls readable on the opening screen. Show the player the result of their action and how to try again. Keep update and draw loops bounded and avoid per-frame allocations. Preserve existing controls and save identity across revisions.
Start at the normal opening screen and enter playable state (an idle start is OK for automatic startup). During action, exercise the game's distinguishing mechanic with real player input. During outcome, reach a specific visible result, for example winning a round, scoring, completing a puzzle, or finishing a drawing. Put the input that reaches the goal in outcome. Place the event completing that milestone in outcome so it is still absent after action. For updates, exercise the changed behavior. Restart must use normal input to clear the result and leave the player able to perform the mechanic again. Pick a meaningful early milestone for longer games. A separate playthrough uses only touchscreen events; choose usable touch controls for all actions including restart. For that run, digital buttons become taps on the standard on-screen controls. The runner also withholds actions and checks real frames, lifecycle and normal exit.
The outcome_probe is {"rect":[x,y,width,height],"rgb565":INTEGER,"min_pixels":INTEGER}. Use physical pixels in the native 768x480 framebuffer, a decimal RGB565 color value, and a threshold of at least 4 pixels. The color count in that rectangle must be below the threshold at the end of start and action, reach it at outcome, and fall below it again at restart. Select a visible, player-facing feature of the actual result (a score digit, completed tile, result banner, or badge) that matches those conditions. Check the same rectangle during ordinary pickups, power use and loss when those occur. A shared green flash or common banner stripe can also light on a non-winning input. Choose a distinctive part of the actual result that stays absent on that input. Do not add test-only graphics, controls or code paths. Keep the test current when changing the game. The console only receives the compiled game.
If the game displays intermediate progress, also include action_probe with the same rect/rgb565/min_pixels structure. Sample a meaningful visible near-goal milestone, such as a changed score digit, completed route section or correctly placed puzzle piece. Its color count must be below threshold at start and restart, reach threshold after action and after replaying action, and stay below threshold at the omitted-action checkpoint. The same probe must work for primary, touchscreen-only and controller-only play. If targets or choices are independent, use a different valid order in the controller phases (for example targets 1 then 3 instead of 1 then 2), reaching the same displayed progress. Count actual completed targets, not the last target index. Reuse the real player-facing progress display; do not add test-only marks. Omit action_probe only when the design has no suitable intermediate progress. These checks reuse the existing playthroughs.'''


# These exit statuses are emitted by the trusted verification driver, allowing
# the worker to identify the gate reached independently of compiler/game output.
class SimulationFailure(ValueError):
    exit_code = 42


class NativeCompileFailure(SimulationFailure):
    exit_code = 43


class GameplayFailure(SimulationFailure):
    exit_code = 44


def _integer(value, low, high, field):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'playtest.json {field} must be an integer from {low} to {high}.')
    return value


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'playtest.json repeats the field {key[:60]}.')
        result[key] = value
    return result


def _read_plan(game_dir):
    try:
        with (Path(game_dir) / 'playtest.json').open('rb') as file:
            data = file.read(MAX_BYTES + 1)
    except FileNotFoundError as error:
        raise ValueError('Missing playtest.json for this game version.') from error
    if len(data) > MAX_BYTES:
        raise ValueError('playtest.json exceeds 32 KiB.')
    try:
        plan = json.loads(data.decode('utf-8'), object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError('playtest.json must contain valid UTF-8 JSON.') from error
    optional = {'controller', 'action_probe', 'cold_launch'}
    if isinstance(plan, dict) and set(plan) - optional == {'phases', 'outcome_probe'}:
        phases = plan['phases']
        if isinstance(phases, dict) and set(phases) == set(PHASES):
            plan = {key: value for key, value in plan.items() if key != 'phases'} | phases
    if not isinstance(plan, dict) or set(plan) - optional != {*PHASES, 'outcome_probe'}:
        raise ValueError('playtest.json requires start, action, outcome, restart and outcome_probe.')
    return plan


def _probe(value, field='outcome_probe'):
    if not isinstance(value, dict) or set(value) != {'rect', 'rgb565', 'min_pixels'}:
        raise ValueError(f'playtest.json {field} requires rect, rgb565 and min_pixels.')
    rect = value['rect']
    if not isinstance(rect, list) or len(rect) != 4:
        raise ValueError('playtest.json rect requires [x, y, width, height].')
    x = _integer(rect[0], 0, 767, 'rect x')
    y = _integer(rect[1], 0, 479, 'rect y')
    w = _integer(rect[2], 1, 768 - x, 'rect width')
    h = _integer(rect[3], 1, 480 - y, 'rect height')
    color = _integer(value['rgb565'], 0, 65535, 'rgb565')
    minimum = _integer(value['min_pixels'], 4, w * h, 'min_pixels')
    return x, y, w, h, color, minimum


def outcome_probe(game_dir):
    return _probe(_read_plan(game_dir)['outcome_probe'])


def action_probe(game_dir):
    plan = _read_plan(game_dir)
    return _probe(plan['action_probe'], 'action_probe') if 'action_probe' in plan else None


def cold_launch(game_dir):
    plan = _read_plan(game_dir)
    if 'cold_launch' not in plan:
        return None
    value = plan['cold_launch']
    if not isinstance(value, dict) or set(value) != {'earn', 'inspect', 'probe'}:
        raise ValueError('cold_launch needs earn and inspect input arrays and a visible saved-value probe.')
    routes = {}
    for name in ('earn', 'inspect'):
        steps = value[name]
        if not isinstance(steps, list) or len(steps) > 64 or (name == 'earn' and not steps):
            raise ValueError('cold_launch needs a nonempty earning route and at most 64 steps per route.')
        rows = [_step(step) for step in steps]
        if sum(row[0] for row in rows) > (3600 if name == 'earn' else 600):
            raise ValueError('cold_launch earn is limited to 3600 ticks and inspect to 600 ticks.')
        routes[name] = rows
    return {**routes, 'probe': _probe(value['probe'], 'cold_launch.probe')}


def _step(step):
    if not isinstance(step, dict) or 'frames' not in step or set(step) - {'frames', 'buttons', 'touch'}:
        raise ValueError('Each playtest.json step needs frames and optional buttons or touch.')
    frames = _integer(step['frames'], 1, 600, 'frames')
    names = step.get('buttons', [])
    if not isinstance(names, list) or len(names) > len(BUTTONS):
        raise ValueError('playtest.json buttons must be an array of P4 button names.')
    buttons = 0
    for name in names:
        if not isinstance(name, str) or name not in BUTTONS or buttons & BUTTONS[name]:
            raise ValueError('playtest.json contains an unsupported or repeated button.')
        buttons |= BUTTONS[name]
    x = y = -1
    if 'touch' in step:
        touch = step['touch']
        if not isinstance(touch, list) or len(touch) != 2:
            raise ValueError('playtest.json touch must contain [x, y].')
        x = _integer(touch[0], 0, 319, 'touch x')
        y = _integer(touch[1], 0, 199, 'touch y')
    return frames, buttons, x, y


def _phases(plan, *, controller=False):
    phases = {}
    row_count = frame_count = 0
    for phase in PHASES:
        steps = plan[phase]
        if not isinstance(steps, list) or not steps:
            raise ValueError(f'playtest.json phase {phase} needs a nonempty array of steps.')
        row_count += len(steps)
        if row_count > MAX_ROWS:
            raise ValueError(f'playtest.json exceeds {MAX_ROWS} total steps.')
        rows = [_step(step) for step in steps]
        if controller and any(x >= 0 for _, _, x, _ in rows):
            raise ValueError('The controller replay supports only frames and buttons.')
        if phase in ('action', 'restart') and not any(buttons or x >= 0 for _, buttons, x, _ in rows):
            raise ValueError(f'playtest.json phase {phase} must exercise a player control.')
        frame_count += sum(row[0] for row in rows)
        if frame_count > MAX_FRAMES:
            raise ValueError(f'playtest.json exceeds {MAX_FRAMES} total frames.')
        phases[phase] = rows
    return phases


def load_plans(game_dir):
    plan = _read_plan(game_dir)
    probe = _probe(plan['outcome_probe'])
    if 'action_probe' in plan:
        _probe(plan['action_probe'], 'action_probe')
    primary = _phases(plan)
    if 'controller' in plan:
        alternate = plan['controller']
        if not isinstance(alternate, dict) or set(alternate) != set(PHASES):
            raise ValueError('The controller replay requires the same four input phases.')
        controller = _phases(alternate, controller=True)
    else:
        controller = {phase: [(frames, buttons or (BUTTONS['A'] if x >= 0 else 0), -1, -1)
                              for frames, buttons, x, _ in steps] for phase, steps in primary.items()}
    return primary, controller, probe


def load(game_dir):
    return load_plans(game_dir)[0]
