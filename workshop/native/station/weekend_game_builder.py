"""Build a confirmed weekend cartridge recipe in the signed-in learner process."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import time

# The separate package owns the same checked recipe format the booth encodes.
sys.path.append('/usr/lib/gamechangers-weekend-arcade/lib')

MODEL = 'gpt-6.2-sol'
CLI = None  # Rehearsals can supply an isolated signed executable.
SKILLS = Path('/usr/share/codex-desktop/project-skills')
BUDGET_SECONDS = 125


class RemixNeedsChange(ValueError):
    pass


def checked_remix(target, remix):
    from weekend_brief import checked_remix as check
    return check(target, remix)


def skill_excerpt(path):
    text = (SKILLS / path).read_text(encoding='utf-8')
    # Use the installed skill's introductory guidance. Front matter and Markdown
    # headings are for the discovery UI, not instructions to the game designers.
    body = text.split('\n---\n', 1)[-1]
    prose = (line.strip() for line in body.splitlines() if line.strip() and not line.startswith('#'))
    return ' '.join(prose)[:1100]


def build_recipe(target, idea, twist, *, remix=None, title=None, interview=None):
    import weekend_brief as brief

    brief._check_target(target)
    idea, twist = brief._answer(idea), brief._answer(twist)
    kind = interview.get('game') if interview else brief.requested_game(idea + ' ' + twist)
    if remix is None and kind not in brief.GAMES:
        raise RemixNeedsChange('Keep this game idea for Workshop or choose a racing or flying game with your helper.')
    if title is not None:
        title=brief.checked_title(target,title)
    started = time.monotonic()
    deadline = started + BUDGET_SECONDS
    env = {key: value for key, value in os.environ.items()
           if key not in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENAI_BASE_URL')}
    env.update(HOME='/config', CODEX_HOME='/config/.codex')
    stable = Path('/opt/gamechangers/codex/bin/codex')
    cli = CLI or os.environ.get('WEEKEND_CODEX') or (str(stable) if os.access(stable, os.X_OK) else '/usr/lib/chatgpt/resources/codex.real')
    options = {'game': brief.GAMES, 'power': brief.POWERS,
               'theme': brief.THEMES, 'motif': ('auto', *brief.MOTIFS)}
    if target == 'p4':
        options['sound'] = brief.P4_SOUNDS
    if remix is not None:
        remix = brief.checked_remix(target, remix)
        options = {key:('keep',*values) for key,values in options.items()}
        options['course'] = ('keep','new')
    failure = 'Sol could not finish your game design. Your idea is saved here. Try Build again or ask your instructor.'

    def choose(role, keys, max_seconds, proposals=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError(failure)
        try:
            result = brief._model_pick(idea, twist, MODEL, fields={k: options[k] for k in keys},
                role=role, proposals=proposals, target=target, effort='xhigh',
                cli=cli, timeout=min(max_seconds, remaining), env=env, remix=remix, interview=interview)
        except (OSError, ValueError) as exc:
            raise ValueError(failure) from exc
        if result is None:
            raise ValueError(failure)
        return result

    if not brief._MODEL_SLOTS.acquire(blocking=False):
        raise ValueError('Your game builder is busy. Keep your idea here and try again in a moment.')
    try:
        board = {'p4':'P4 big-screen console', 'core2':'Core2 with the FACES gamepad',
                 's3':'CoreS3 handheld'}[target]
        limits = (f'Use the two prepared {board} event games. Patrol flies and aims; Rally steers and races. '
                  'Shield protects and boost increases speed. The bundled world art is fixed. ')
        if target == 'p4':
            limits += ('Match sound cues to the game: world uses the setting’s original sounds, bells rings, '
                       'pulse beeps, and pluck twangs. Space uses pulse, ocean bells, and garden pluck by default. '
                       'Honor a requested sound independently of the setting or course. ')
        else:
            limits += 'These consoles have fixed sound cues. '
        if remix is not None:
            limits += ('This is an edit of original_game.recipe. idea and power are the new spoken request. '
                       'Use keep for every field the child did not ask to change, including the title motif. '
                       'Choose a new course only if a different layout or challenge was requested. ')
        gameplay = (limits + 'Own gameplay. Choose the game and power that best realize what the child wants '
                    'to do, using this arcade design skill. ' + skill_excerpt('tab5-arcade-design/SKILL.md'))
        presentation = (limits + 'Own presentation. Choose the best bundled world and an approved title motif '
                        'the child mentioned, or auto. Do not promise custom graphics or sound. Use this skill '
                        'to match the child’s idea to a recognizable setting and its feedback. '
                        + skill_excerpt('tab5-cartridge-assets/SKILL.md'))
        # These are isolated, read-only Codex worker sessions. Each returns a
        # proposal with disjoint fields. The coordinator receives both outputs.
        with ThreadPoolExecutor(max_workers=2) as pool:
            mechanics = pool.submit(choose, gameplay, ('game', 'power', 'course') if remix else ('game', 'power'), 58)
            world = pool.submit(choose, presentation, ('theme','motif','sound') if target=='p4' else ('theme','motif'), 58)
            proposals = {'gameplay': mechanics.result(), 'presentation': world.result()}
        coordinator = (limits + 'Lead the build. Integrate the two specialist proposals into the playable '
                       'recipe. Resolve disagreements in favor of the child’s explicit choices. Do not '
                       'reopen the interview. A free-form name is never a valid motif.')
        if remix is None:
            options['fit']=('matches','different game')
            coordinator += (' Decide whether the requested core gameplay actually matches this tabletop-sized racing '
                            'or patrol engine. If it is a different activity, mark fit as different game, even when the '
                            'child mentioned racing, flight, or a track as scenery. A vague idea is insufficient.')
        integrated = choose(coordinator, options, 64, proposals)
        if remix is None:
            if integrated.pop('fit') != 'matches' or integrated['game'] != kind:
                raise RemixNeedsChange('Keep your original idea for Workshop or tell your helper the race or patrol you want to make.')
            integrated['game']=kind
            recipe = brief.finalize_recipe(target, idea, twist, integrated, MODEL, check_explicit=True)
        else:
            original = remix['recipe']
            selected = {k:original[k] if integrated[k]=='keep' else integrated[k] for k in ('game','theme','power')}
            keep_title = integrated['motif']=='keep'
            selected['motif'] = 'auto' if keep_title else integrated['motif']
            recipe = brief.finalize_recipe(target, idea, twist, selected, MODEL)
            if keep_title:
                recipe['title'] = original['title']
            if integrated['course'] == 'keep':
                recipe['seed'] = original['seed']
            same_sound = True
            if target=='p4':
                original_sound = original.get('sound','world')
                recipe['sound'] = original_sound if integrated['sound']=='keep' else integrated['sound']
                heard = brief.WORLD_SOUND[original['theme']] if original_sound=='world' else original_sound
                next_heard = brief.WORLD_SOUND[recipe['theme']] if recipe['sound']=='world' else recipe['sound']
                same_sound = heard == next_heard
            if title:
                recipe['title']=title
            if same_sound and all(recipe[k] == v for k,v in original.items() if k!='sound'):
                raise RemixNeedsChange('Choose a new sound, power, world or course.' if target=='p4'
                                       else 'Choose a new power, world, game, name or course.')
        if title:
            recipe['title']=title
        recipe.update(reasoningEffort='xhigh', requestedServiceTier='priority',
                      completedWorkers=['gameplay', 'presentation'],
                      designMs=round((time.monotonic()-started)*1000))
        return recipe
    except (OSError, ImportError) as exc:
        raise ValueError(failure) from exc
    finally:
        brief._MODEL_SLOTS.release()
