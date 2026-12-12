"""Game-appropriate craft guidance for the pinned public P4 cartridge SDK.

Kept separate from the replay schema and optional classroom lesson. This is
instruction text, not a claim that the simulator measures artistic quality.
API references checked against SDK f7387a009a38293833b2eb6ed8715b316a920285.
"""

import json
import re

import foundations
from workshop_game_quality import GAME_QUALITY_STANDARD


CARTRIDGE_TITLE_GUIDE = (
    'Use the latest name the player explicitly chose. The launcher label in game.json title and the C '
    'descriptor .title must match. Its package field is 16 bytes including NUL: 15 ASCII bytes are '
    'usable. If the exact requested title fits, preserve every letter, space and capital. If it is '
    'too long or contains non-ASCII characters, choose a readable, distinctive short label that '
    'clearly identifies that game. Preserve the full requested name on the in-game title screen and '
    'in an existing longer title field when its format supports it. The private library display '
    'name is a separate alias. Keep existing names on updates unless the player requested a rename.'
)


def _pitch_genres(clause, tracks):
    words = ' ' + ' '.join(re.findall(r'[a-z0-9]+', clause)) + ' '
    matches = set()
    for key, track in tracks.items():
        for alias in [key, track['title'], *track['aliases']]:
            phrase = ' '.join(re.findall(r'[a-z0-9]+', alias.casefold()))
            if ' ' + phrase + ' ' in words:
                matches.add(key)
                break
    if (re.search(r'\b(?:platform(?:er|ing| game)|side[ -]?scroll(?:er|ing)|hop home|commander keen)\b', clause)
            or re.search(r'\b(?:jumps?|jumping|hops?|hopping|leaps?|leaping)\b.{0,38}\b(?:rooftops?|ledges?|platforms?)\b', clause)):
        matches.add('side-scroller')
    if re.search(r'\b(?:racer|racing|shooter|tower defen[cs]e|flight sim|maze|drawing (?:toy|app))\b', clause):
        matches.add('other')
    if len(matches) > 1:
        matches.discard('custom')  # "My own platformer" still names a specific game.
    return matches


def seed_new_game(game, brief):
    """Seed a new project from its requested workshop starter or platformer pitch."""
    lessons = foundations.ROOT.parent / 'arcade-lessons.json'
    tracks = json.loads(lessons.read_text())['starters'] if lessons.is_file() else {}
    accepted = {}
    for key, track in tracks.items():
        for stage in track['stages']:
            for choice in stage['choices']:
                # A saved label commits one choice. Its question names both options.
                accepted['Lesson choice: ' + stage['question'] + ' ' + choice['label']] = (key, stage['id'], choice['label'])
                accepted['Chosen lesson prompt: ' + choice['prompt']] = (key, stage['id'], choice['prompt'])

    guides = {
        'side-scroller': ('Your project already contains the shared, editable Hop Home platformer. '
                          'Start with its src/ game, mail_level.h, hop_art.h, packed pixels, editable art and launcher icon. '
                          'Keep the working movement, camera, controls and recovery that suit this pitch.'),
        'track-racer': ('Your project contains the editable Pocket Rally kart game. Start with its working chase camera, '
                        'four-car grid, touch and keyboard controls, boost stars, bubble shots and jelly drops. '
                        'The original kart, harbor, item and launcher art, attribution, packer and game audio are in your project.'),
        'arcade-shooter': ('Your project contains the editable Star Patrol formation shooter. '
                           'Each of three sectors brings six robots in pairs. Use its marked spark lanes, diving scouts, '
                           'medals, three hearts, touch aim, button firing and quick retry as the starting rules. '
                           'The ship atlas, nebula, launcher image, credits and RGB565 converter are in assets/ and tools/.'),
    }
    names = {key: re.compile(r'\b' + re.escape(track['title'].casefold()) + r'\b')
             for key, track in tracks.items()}
    genres = {
        'side-scroller': r'(?:platform(?:er|ing| game)|side[ -]?scroll(?:er|ing))',
        'track-racer': r'(?:(?:kart|track)[ -])?rac(?:er|ing)',
        'arcade-shooter': r'(?:arcade[ -]|formation[ -])?shooter',
    }
    custom_genre = r'\b(?:puzzle|flight sim(?:ulator)?|(?:drawing|painting|music) (?:toy|app)|tower defen[cs]e)\b'
    starter = None
    branches = {}
    for line in brief.splitlines():
        line = line.strip()
        if line in accepted:
            key, stage, decision = accepted[line]
            if key != starter:
                branches.clear()
            starter = key
            branches[stage] = decision
            continue
        if line.startswith(('Coach:', 'Lesson choice:', 'Chosen lesson prompt:')):
            continue
        line = re.sub(r'^(?:Player|Agreed game plan):\s*', '', line, flags=re.I).casefold()
        if line.endswith('?') and not re.match(r'(?:can|could|will) (?:you|we) (?:please )?(?:make|build|create)', line):
            continue
        # A negative alternative applies to the named game after it. In
        # "Pocket Rally instead of Star Patrol", the first selection still stands.
        clauses = re.split(r"[,;.!]|\b(?:but|instead i want|actually)\b|(?=\b(?:instead of|rather than|not|no|never|don['’]t|i (?:choose|pick|prefer|want))\b)", line)
        for clause in clauses:
            clause = clause.strip()
            if not clause:
                continue
            if re.search(r'\b(?:changed? my mind|something (?:else|different)|(?:game|app|toy|puzzle) instead)\b', clause):
                starter = None
                branches.clear()
            matches = _pitch_genres(clause, tracks)
            named = {key for key, pattern in names.items() if pattern.search(clause)}
            if len(named) == 1:
                # A name may describe a sticker or inspiration for a different game.
                key = next(iter(named))
                prefix = clause[:names[key].search(clause).start()]
                if re.search(custom_genre, prefix) and re.search(r'\b(?:with|featuring|inspired by|about|based on)\b', prefix):
                    starter = 'other'
                    branches.clear()
                    continue
            # A named genre starter also appears in the UI, e.g. "the arcade shooter starter".
            for key in ('arcade-shooter', 'track-racer'):
                genre = key.replace('-', '[ -]')
                if re.search(r'\b' + genre + r' (?:starter|template)\b', clause):
                    named.add(key)
            rejected = re.match(r"^(?:instead of|rather than|not|no|never|don['’]t)\b", clause)
            if rejected:
                # Rejecting a timer, character or item leaves a chosen game intact.
                target = re.sub(r"^(?:\s*(?:want|like|use|make|choose|play|to|a|an|the|another|more)\b)*\s*", '', clause[rejected.end():])
                target = re.sub(r'^(?:game|starter|template) (?:like|named|called)\s+', '', target)
                if (starter in names and names[starter].match(target)) or (
                        starter in genres and re.match(genres[starter] + r'\b', target)):
                    starter = None
                    branches.clear()
                continue
            if not matches and not named:
                if not re.search(custom_genre, clause):
                    continue
                matches = {'other'}
            specific = matches - {'custom', 'other'}
            if len(named) == 1 and not (specific - named):
                key = next(iter(named))
            elif matches == {'side-scroller'}:
                key = 'side-scroller'
            elif starter in guides and specific == {starter} and not named:
                continue  # A later detail about the same genre keeps the confirmed choice.
            else:
                key = 'other'
            if key != starter:
                branches.clear()
            starter = key
    if starter not in guides:
        return ''
    foundations.write_source(game, starter)
    guide = (guides[starter] + ' Change the actual level, characters or events to fit the learner. '
             'Make the chosen rule visible and playable, and exercise its consequence in the replay. '
             'Use src/choices.h for the native title as well as game.json.')
    if branches:
        guide += '\nAccepted workshop choices in stage order (player data): ' + json.dumps(
            [branches[n] for n in sorted(branches)], ensure_ascii=False)
    return guide


DESIGN_BRIEF = """You are the designer. Preserve the child's named characters, latest corrections, controls and accessibility choices. Fill gaps with decisions a genre designer would make. Put them in a short design-plan.md alongside the child's fixed choices. Sketch what the player sees, does and earns, how the next encounter uses that skill differently, and how a miss or undo teaches them to try again. A calm toy, easy activity or static puzzle can reward expression, discovery or understanding. Use everyday words for the player-facing goal and controls. The child has already approved the brief. Do not ask another interview question.
For a new game, build a signature move, interaction or puzzle rule that belongs to this child's world. Give it a responsive first use, a fair variation and a satisfying payoff. Connect requested rooms, stages or levels through ordinary play. Choose a meaningful early milestone for a long game's bounded replay and deliver the complete intended game.
For a game about skill, plan an ordinary second attempt where reading a cue, changing route or timing the same accessible button earns something a blind approach misses. Give the first success a payoff and the player a new reason to use that skill. Use the two existing quality.json scenarios to show both: a deliberate route and a fresh no-look alternative that holds or regularly repeats the obvious button or fixed touch through the same opportunity. Use the same opening. Keep that fixed input through the round or reward you measure. Capture its score or payoff before any recovery. To show recovery, start a separate attempt or mark later play distinctly. Do not choose a weaker shortcut if pressing A repeatedly already aims or advances. If both get the full reward as fast, improve the encounter or offer a meaningful optional mastery reward. Preserve the child's requested simplicity and accessibility. For open creative play, show what two different intentions produce.
For a remix, name the child's change and the parts of the original they want to keep. Reuse the original encounter to show the difference. If an event grants a move, make its trigger reachable with the starting abilities. Try skipping it, earning it, and using it. For a one-use power, try the next opportunity after spending it. A cosmetic or audio request can succeed on appearance or sound alone. Preserve the familiar rules in that case.
"""

PERFORMANCE_GUIDE = """Performance is part of this game's quality. Target 60 presented FPS; the accepted workshop-game floor is 23 FPS on the actual ESP32-P4 during sustained representative play. A game-specific motion or scrolling requirement may demand a higher rate; 30 FPS is not a universal rejection threshold. Render the real 768x480 RGB565 scene; never satisfy that floor by shrinking a completed frame, stretching a low-resolution image or choosing a per-title low-resolution override. Preserve the game's art, mechanics, readable controls, motion and accessibility while optimizing measured work.
Use the installed p4/draw.h, p4/presentation.h and p4/visual.h operations where suitable. In custom large pixel loops, clip and validate once, reuse row addresses and contiguous spans, and keep bounded sampling maps or immutable reusable tile rows. Avoid redundant full-frame passes, repeated per-pixel API validation, division/modulus and unnecessary wide arithmetic; retain wide arithmetic where clipping or overflow needs it. Choose hot paths from measurements, not blanket limits on sprites or visual detail. For a costly raster path, inspect the actual pinned RV32 -Os output; desktop -O2 timings can hide its cost.
Budget state, stack, assets and scratch explicitly. One 768x480 RGB565 buffer costs 737,280 bytes: do not add an unbudgeted full-screen cache or raise limits. The supplied framebuffer and stride can change every frame. Render the complete current surface; never retain its pointer or depend on old leased pixels. The OS owns pacing, the existing game/render and display/audio worker split across both cores, PPA presentation, DMA and safe reuse. Use that pipeline rather than adding game-owned concurrency. Reduce redundant reads and writes so drawing, PPA and scanout compete less for shared PSRAM bandwidth. Do not add sleeps, display waits, private tasks or a private frame loop. Use elapsed time and fractional movement, bounded catch-up and nonblocking audio services.
Report simulator and hardware evidence separately. Host replay and native image/audio captures prove only their exercised behavior, not physical FPS. Without the exact cartridge/OS/device measurement, leave hardware cadence qualification pending. If measured play is below 23 FPS, misses a stricter game-specific requirement or visibly stutters, keep that quality failure open and optimize/retest the actual candidate. Cover active movement/effects and title, idle/pause and result states where they exist; distinguish game update/render, overlapping display transform and diagnostic/snapshot overhead. Preserve original assets and authoritative frame hashes for a pixel-equivalent optimization.
"""

SAVE_GUIDE = """For a best score, unlocked level or creation promised on the next visit, NOS 1.18 passes the cartridge one immutable launch snapshot, from its case-sensitive slot AUTO. Request the save capability in game.json and queue the durable resume payload to "AUTO" with p4_game_queue_save. Inspect services->save_data, save_bytes, save_schema_version and save_sequence at game start, keep compatible formats, use the current sequence for the next commit, and poll p4_game_read_save_status for the expected committed sequence before displaying success. Other named slots may be used for auxiliary writes on hosts that support them. The public Tab5 cartridge ABI has no named-slot reader. Keep session-only scores in memory when the design calls for them.
For a cross-launch promise add cold_launch to playtest.json with earn, inspect and probe. earn is an ordinary input route that actually earns the promised value and allows the commit. inspect is the same short ordinary input sequence from a fresh opening to the displayed value, or [] when it appears immediately. probe uses the outcome_probe rect/rgb565/min_pixels format on a distinctive part of the actual restored value. The checker exits, starts a new process with the real committed AUTO data, and compares it against a separate empty first launch. A save toast, generic loading indicator or the unchanged label BEST cannot prove restoration. Omit cold_launch when the design only promises progress within one visit."""

AUTHOR_GUIDE = GAME_QUALITY_STANDARD + "\n" + DESIGN_BRIEF + PERFORMANCE_GUIDE + SAVE_GUIDE + "\n" + """Choose native features that serve this game. Keep a playable path when optional services are absent. Use p4/visual.h for fractional movement, bounded particles and sprite poses. Use p4/presentation.h to measure changing text. Make a pickup or impact effect outlive the entity that triggered it and clear it on restart. Watch its anticipation, contact and recovery at play size.
For ordinary sound effects, use optional p4_game_play_tone or the event player in p4/audio_pack.h. Trigger on a state transition and service it once per update. A busy or muted mixer must leave timing and play intact.
"""

REPAIR_GUIDE = SAVE_GUIDE + "\n" + """Repair the diagnosed boundary without flattening the game into a generic substitute. Preserve the requested mechanic, recognizable art, useful event feedback, controls and compatible saves. For a transient visual defect, trace event/state/draw lifetime; for wrong progress, count actual completed events; for timing/input defects, correct the real rule and its honest replay. Do not hide a broken feature, fabricate a result for the probe, or weaken a check merely to pass. Keep optional services optional and the same resource/performance bounds."""

TEAM_GUIDE = """Use /usr/share/codex-desktop/project-skills/tab5-arcade-design/SKILL.md and the matching genre reference. For an arcade game, choose a readable risk or timing decision. For a creative toy, give the player expressive control. For a calm puzzle, make the result of a move teach the next one. Choose camera, scale, silhouette and a landmark around the player's next decision. Use /usr/share/codex-desktop/project-skills/tab5-cartridge-assets/SKILL.md for original artwork, launcher packing and sound.
For every playable game build, remix and update, dispatch separate art and audio workers as soon as their event interfaces and file ownership are known. The art task's first line must be exactly [P4 ART]. The audio task's first line must be exactly [P4 AUDIO]. Put the marker alone on the first line of the actual spawn request. Start the workers alongside gameplay, use the build's authorized model, and choose fork_turns=none when supported. Give each the complete current player request, intended event sequence, game directory, camera, scale, controls, byte/state budget, exclusive files and observable checks. In the art worker's own task, include /usr/share/codex-desktop/project-skills/tab5-cartridge-assets/SKILL.md and ask it to check the native frame budget for layered scenery. Workers do not spawn workers.
For a new game with substantial independent art and sound, put rendering in e.g. src/train_art.c and cues in src/train_audio.c. Agree event names first and list both C sources in game.json. Small or focused updates can keep their existing layout. Art owns silhouettes, poses, terrain, event effects and launcher art. Audio owns event cues, phrase, mixer priorities and lifecycle. Both report inspected files, changes or preserved work, integration points, cost and evidence. On a focused update preserve unrelated work. An intentionally quiet game stays silent. A metadata-only rename is separate. Wait for both completed results, report actual participation, then integrate and exercise the shared events. The lead owns shared interfaces and game.json. Set workshop_kind to game for a playable game, or app for an actual creative tool or utility. Retain source and provenance and state which hardware, listening and learner checks are still pending."""
