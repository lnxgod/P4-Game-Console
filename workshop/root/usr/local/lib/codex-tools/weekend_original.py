"""Author laptop games in a limited keyboard and framebuffer environment."""
from pathlib import Path
import json
import logging
import os
import re
import shutil
import subprocess
import time

SKILL = 'weekend-original-designer'
REVIEW_SKILL = 'weekend-original-reviewer'
LOG = logging.getLogger(__name__)
BUILD_SECONDS = 150
SOURCE_LIMIT = 12000
TRACE_LIMIT = 1800
FIELDS = {'game', 'version', 'title', 'goal', 'controls', 'source'}
TEXT = re.compile(r'[ -~]+\Z')
SOURCE = re.compile(r'[\n\r\t -~]+\Z')
LIMITS = {'title': 40, 'goal': 120, 'controls': 120, 'source': SOURCE_LIMIT, 'solution': TRACE_LIMIT}
SCHEMA = {'type': 'object', 'required': list(LIMITS), 'additionalProperties': False,
          'properties': {key: {'type': 'string', 'minLength': 1, 'maxLength': limit}
                         for key, limit in LIMITS.items()}}
REVIEW_SCHEMA = {'type': 'object', 'required': ['verdict', 'reason'], 'additionalProperties': False,
                 'properties': {'verdict': {'type': 'string', 'enum': ['matches', 'revise']},
                                'reason': {'type': 'string', 'minLength': 1, 'maxLength': 140}}}


def validate_recipe(recipe):
    if not isinstance(recipe, dict) or set(recipe) != FIELDS:
        return False
    if recipe['game'] != 'original' or type(recipe['version']) is not int or recipe['version'] != 1:
        return False
    # Store and enrolled stations can validate a game without the authoring service.
    title = recipe['title']
    if (not isinstance(title, str) or title != ' '.join(title.split()) or
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 '!?.,-]{0,39}", title) or
            re.search(r'\d[\d -]{5,}\d|\b(?:https?|www)\b|\b(?:fuck\w*|shit\w*|cunt\w*)\b', title, re.I)):
        return False
    for key in ('goal', 'controls'):
        value = recipe[key]
        if not isinstance(value, str) or not value.strip() or len(value) > 120 or not TEXT.fullmatch(value):
            return False
    source = recipe['source']
    return isinstance(source, str) and 1 <= len(source) <= SOURCE_LIMIT and bool(SOURCE.fullmatch(source))


def checker_path():
    name = 'share/codex-desktop/weekend-event/web/play/original-check.mjs'
    module = Path(__file__).resolve()
    candidates = [p / name for p in module.parents if p.name == 'usr']
    candidates.extend([module.with_name('browser-player') / 'original-check.mjs', Path('/usr') / name])
    return next((p for p in candidates if p.is_file()), candidates[-1])


def simulate(source, solution, timeout=22):
    node = shutil.which('node')
    script = checker_path()
    if not node or not script.is_file():
        return {'passed': False, 'error': 'The laptop game simulator needs its installed game package.'}
    if not isinstance(solution, str) or len(solution) > TRACE_LIMIT:
        return {'passed': False, 'error': 'Supply a bounded, real keyboard solution.'}
    try:
        result = subprocess.run([node, '--max-old-space-size=96', str(script)], cwd=script.parent,
                                input=json.dumps({'source': source, 'solution': solution}).encode(),
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                env={'PATH': os.defpath, 'LANG': 'C'}, timeout=timeout)
        if len(result.stdout) < 1024:
            receipt = json.loads(result.stdout)
            if isinstance(receipt, dict) and receipt.get('passed') is (result.returncode == 0):
                return receipt
    except (subprocess.TimeoutExpired, OSError, ValueError):
        pass
    return {'passed': False, 'error': 'Game simulator timed out or the round exceeded its limits.'}


def author(idea, twist, *, title=None, remix=None, target='laptop', brief=None, deadline=None, progress=None):
    import weekend_author as workers
    import weekend_brief
    import weekend_model
    model = weekend_model.settings()['model']
    started = time.monotonic()
    deadline = min(deadline or started + BUILD_SECONDS, started + BUILD_SECONDS)
    if target != 'laptop':
        raise workers.AuthorUnavailable('Choose the laptop keyboard to build this game.')
    if title is not None:
        title = weekend_brief.checked_title(target, title)
    cli = workers.native_cli()
    if not cli:
        raise workers.AuthorUnavailable('Sign the Workshop in to Codex, then try building again.')
    request = {'target': target, 'game_idea': idea, 'power_or_challenge': twist}
    if title is not None:
        request['chosen_title'] = title
    if brief:
        request['child_brief'] = brief
    previous = None
    if remix is not None:
        previous = remix.get('recipe', remix)
        request['previous_game'] = previous
        original_title = previous.get('title') or 'Game'
        if not title or title.casefold()==original_title.casefold():
            # The copy has its own shelf entry even if the guest skips naming.
            suffix = ' Mix 2' if original_title.casefold().endswith(' mix') else ' Mix'
            base = original_title[:-4] if suffix == ' Mix 2' else original_title
            title = base[:LIMITS['title']-len(suffix)].rstrip()+suffix
            request['chosen_title'] = title
        request['previous_idea'] = remix.get('idea', '')
        request['previous_challenge'] = remix.get('twist', '')
    original_request = dict(request)
    reports = {}
    worker_calls = 0
    for attempt in range(2):
        seconds = min(90, int(deadline - time.monotonic()) - 22)
        if seconds < 5:
            break
        stage_start = time.monotonic_ns()
        worker_calls += 1
        if progress:
            progress('improving' if attempt else 'designing')
        job = workers.call_worker(cli, model, SKILL, SCHEMA, request, seconds)
        LOG.info('Original game worker attempt=%d elapsed_ms=%d accepted=%s', attempt + 1,
                 (time.monotonic_ns() - stage_start) // 1000000, bool(job))
        if not job:
            request['repair_feedback'] = 'Return all five required fields within their limits, with a short winning keyboard playthrough.'
            continue
        design, usage = job
        reports['design' if attempt == 0 else 'repair'] = usage
        recipe = {'game': 'original', 'version': 1, **{k: design.get(k) for k in ('goal', 'controls', 'source')}}
        recipe['title'] = title or design.get('title')
        if not validate_recipe(recipe):
            LOG.info('Original game attempt=%d result=invalid_recipe', attempt + 1)
            request['repair_feedback'] = 'Use a short title, brief printable goal and controls, and printable ASCII JavaScript below 12000 characters.'
            continue
        if previous and previous.get('source') == recipe['source']:
            raise workers.RemixNeedsChange('The rules stayed the same. Describe the change and try the remix again.')
        remaining = deadline - time.monotonic()
        if remaining < 1:
            break
        stage_start = time.monotonic_ns()
        if progress:
            progress('testing')
        receipt = simulate(recipe['source'], design.get('solution'), timeout=min(16, remaining))
        LOG.info('Original game playtest attempt=%d elapsed_ms=%d passed=%s', attempt + 1,
                 (time.monotonic_ns() - stage_start) // 1000000, receipt['passed'])
        if receipt['passed']:
            review_seconds = min(27, int(deadline - time.monotonic()))
            if review_seconds < 3:
                break
            worker_calls += 1
            # Share measured behavior with the independent reviewer. The winning
            # input trace belongs to this attempt only and stays out of the game.
            review_request = {'brief': original_request, 'game': recipe,
                              'solution': design['solution'], 'simulation': receipt.copy()}
            stage_start = time.monotonic_ns()
            if progress:
                progress('reviewing')
            review = workers.call_worker(cli, model, REVIEW_SKILL, REVIEW_SCHEMA, review_request, review_seconds)
            matched = bool(review and review[0]['verdict'] == 'matches')
            LOG.info('Original game review attempt=%d elapsed_ms=%d matched=%s', attempt + 1,
                     (time.monotonic_ns() - stage_start) // 1000000, matched)
            if not review:
                raise workers.AuthorUnavailable('Your game idea is saved. The design review timed out. Try the build again.')
            reports['review' if attempt == 0 else 'review_repair'] = review[1]
            if not matched:
                request['previous_attempt'] = design
                request['repair_feedback'] = 'Address this missing part of the child\'s game: ' + review[0]['reason']
                continue
            receipt['matchesBrief'] = True
            totals = None
            if len(reports) == worker_calls and all(reports.values()):
                counters = set.intersection(*(set(r) for r in reports.values()))
                totals = {k: sum(r[k] for r in reports.values()) for k in counters}
            return {'recipe': recipe, 'author': {
                'mode': 'ai', 'model': model, 'skills': [SKILL, REVIEW_SKILL],
                'elapsedMs': round((time.monotonic()-started)*1000),
                'reasoningEffort': weekend_model.MODELS[model][1],
                'workerEfforts': {role:weekend_model.MODELS[model][1] for role in (SKILL, REVIEW_SKILL)},
                'requestedServiceTier': 'priority',
                'buildUsage': {'workers': reports, 'totals': totals}, 'playtest': receipt}}
        request['previous_attempt'] = design
        request['repair_feedback'] = receipt['error']
    raise workers.AuthorUnavailable('The original game did not finish its keyboard playtest. Your idea is saved. Try the build again.')
