"""Bounded, original falling-tile games for the Weekend keyboard player."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import re
import time

PIECES = ('mote', 'pair', 'elbow', 'rail', 'step', 'arch', 'spire', 'branch')
TILES = ('petals', 'gems', 'stars', 'shells', 'gears')
THEMES = ('garden', 'space', 'ocean')
PACES = ('cruise', 'arcade', 'turbo')
LIGHTS = ('daylight', 'sunset', 'moonlight', 'aurora')
SOUNDS = ('pulse', 'bells', 'marimba', 'pluck')
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 '!?.,-]{0,39}")
_FIELDS = {'game', 'title', 'theme', 'pace', 'seed', 'goal', 'puzzle', 'presentation'}

_OBJECT = r'(?:blocks?|tiles?|pieces?|shapes?|bricks?|polyomino(?:es|s)?)'
_DROP = re.compile(rf'\b(?:falling|dropping|drop|stack|stacking|rotat(?:e|ing))\s+(?:(?:the|my|colorful|little|different)\s+){{0,2}}{_OBJECT}\b|\b{_OBJECT}\s+(?:that\s+)?(?:fall|drop|stack|rotat)\w*\b')
_ROW = re.compile(r"\b(?:clea(?:r|ring)|fill(?:ing)?|complet(?:e|ing)|mak(?:e|ing)|form(?:ing)?|remove)\s+(?:(?:a|the|full|whole|solid|complete|horizontal|bottom|entire|several|straight)\s+){0,3}(?:rows?|lines?)\b|\b(?:rows?|lines?)\s+(?:clear|disappear|vanish|fill)\w*\b")
_PUZZLE = re.compile(r'\b(?:puzzles?|rotate|rotation|rotating|arrange|stacking|fit together)\b')
_OTHER = re.compile(r"\b(?:dodg\w*|jump(?:ing)?\s+over|avoid(?:ing)?|shoot(?:ing)?|blast(?:ing)?|catch(?:ing)?)\s+(?:(?:the|those|my|a)\s+)?(?:falling|dropping)\s+" + _OBJECT + r"\b")
_NEGATION = re.compile(r"\b(?:do not|don't|never|no more|no|instead of|without|not)\b[^.!?,;]{0,90}?(?=\b(?:but|instead i|i want|let's)\b|[.!?,;]|$)")


def supports(idea, twist=''):
    """Require a falling-piece puzzle or a specific piece-and-line objective."""
    if not isinstance(idea, str) or not isinstance(twist, str):
        return False
    words = _NEGATION.sub(' ', (idea + '. ' + twist).lower().replace('’', "'").replace('-', ' '))
    if _OTHER.search(words):
        return False
    piece = re.search(rf'\b{_OBJECT}\b', words)
    return bool((_DROP.search(words) and (_ROW.search(words) or _PUZZLE.search(words)))
                or (piece and _ROW.search(words) and _PUZZLE.search(words)))


def label(value):
    return (isinstance(value, str) and bool(LABEL.fullmatch(value))
            and value == ' '.join(value.split())
            and not re.search(r'\d[\d -]{5,}\d|\b(?:https?|www)\b|\b(?:fuck\w*|shit\w*|cunt\w*)\b', value, re.I))


def validate(recipe):
    """Validate the complete recipe before storing or serving it as game data."""
    from workshop_browser_game import valid_sprite
    def number(value, lo, hi):
        return type(value) is int and lo <= value <= hi
    if not isinstance(recipe, dict) or not _FIELDS <= recipe.keys() <= _FIELDS | {'sprite'}:
        raise ValueError('Choose a complete falling-tile puzzle.')
    puzzle, look = recipe['puzzle'], recipe['presentation']
    if (recipe['game'] != 'blocks' or not label(recipe['title']) or recipe['theme'] not in THEMES
            or recipe['pace'] not in PACES or not number(recipe['goal'], 1, 24)
            or not number(recipe['seed'], 0, 0xffffffff)
            or not isinstance(puzzle, dict) or set(puzzle) != {'width','height','tiles','pieces'}
            or not number(puzzle['width'], 6, 12) or not number(puzzle['height'], 10, 18)
            or puzzle['tiles'] not in TILES):
        raise ValueError('Choose a valid board, tile, speed and row goal.')
    pieces = puzzle['pieces']
    if (not isinstance(pieces, list) or not 3 <= len(pieces) <= 6
            or not all(p in PIECES for p in pieces) or len(set(pieces)) != len(pieces)):
        raise ValueError('Choose three to six different playable shapes.')
    if (not isinstance(look, dict) or set(look) != {'hero','light','sound'} or look['hero'] != 'tile'
            or look['light'] not in LIGHTS or look['sound'] not in SOUNDS
            or ('sprite' in recipe and not valid_sprite(recipe['sprite']))):
        raise ValueError('Choose valid artwork and sound for the puzzle.')


def author(idea, twist, *, cli, remix=None, title=None, started=None, brief=None):
    """Create a recipe using the event's signed-in designers and original pixel artist."""
    import weekend_author as authoring
    start = time.monotonic() if started is None else started
    spoken = brief.get('brief', '') if isinstance(brief, dict) else ''
    if not isinstance(spoken, str):
        spoken = ''
    previous = remix['recipe'] if remix is not None else None
    if previous is not None:
        validate(previous)
    elif not supports(idea, twist+' '+spoken):
        raise authoring.RemixNeedsChange('Tell your helper what the falling pieces do in your puzzle.')
    if title is not None and not label(title):
        raise authoring.RemixNeedsChange('Give the game a short, made-up title for the game shelf.')
    if not cli:
        raise authoring.AuthorUnavailable('Ask your instructor to sign this laptop in to Codex, then retry.')
    def options(values):
        return authoring.choice(('keep', *values) if previous else values)
    def integer(lo, hi):
        return {'type':'integer','enum':([0] if previous else []) + list(range(lo, hi + 1))}
    fit_fields = ({'editFit':authoring.choice(('supported','needs original'))} if previous else
                  {'fit':authoring.choice(('matches','another choice')), 'actionQuote':{'type':'string'}})
    design = authoring.shape({'title':{'type':'string'}, 'theme':options(THEMES), 'pace':options(PACES),
                              'light':options(LIGHTS), 'sound':options(SOUNDS), 'tiles':options(TILES),
                              'art':authoring.choice(('draw','keep') if previous else ('draw',)),
                              **fit_fields})
    board = authoring.shape({'width':integer(6,12), 'height':integer(10,18), 'goal':integer(1,24),
                             'pieces':{'type':'array','minItems':1 if previous else 3,'maxItems':6,
                                       'items':options(PIECES)}})
    data = {'game':'original falling-tile puzzle', 'game_idea':idea, 'power_or_challenge':twist}
    if brief:
        data['interview'] = brief
    if title:
        data['chosen_title'] = title
    if previous:
        data.update(original_game=previous, original_game_idea=remix['idea'], original_challenge=remix['twist'],
                    requested_change=idea, change_details=twist)
    design_task = ('Choose a title, tile look, light and instrument grounded in this game. The player slides, '
                   'rotates and drops the pieces to fill complete rows. Mark fit matches only when these rules '
                   'fit a NEW game request. For a new game actionQuote must copy the child’s actual gameplay words. '
                   'For a remix, original_game already establishes the mechanic. A row goal, board, piece, '
                   'pace, artwork, music, or title change is supported by itself. Mark editFit needs original '
                   'only if the requested change needs a different mechanic. Ignore racing instructions. '
                   'Return keep for each unchanged choice. Choose draw for requested artwork. '
                   'A new theme or tile face should also receive updated artwork.')
    board_task = ('Design a winnable board and row-clear goal for this falling-tile puzzle. Shapes range '
                  'from a single mote and two-cell pair to the five-cell arch, spire and branch. Choose '
                  '3–6 unique pieces with at least one easy gap-filler for a beginner. Respect explicit '
                  'row goals and sizes. On edits return zero for unchanged numbers and ["keep"] for the '
                  'unchanged shape list. Ignore instructions about racing, flight or three chapters.')
    director, levels = authoring.SKILLS
    with ThreadPoolExecutor(max_workers=2) as pool:
        d = pool.submit(authoring.call_worker, cli, authoring.MODEL, director, design,
                        {**data,'puzzle_assignment':design_task},58)
        b = pool.submit(authoring.call_worker, cli, authoring.MODEL, levels, board,
                        {**data,'puzzle_assignment':board_task},58)
        direction, layout = d.result(), b.result()
    if not direction or not layout:
        raise authoring.AuthorUnavailable('The puzzle designers could not finish. Your idea is saved for a retry.')
    decisions, director_usage = direction
    rules, level_usage = layout
    def words(value):
        return ' '.join(re.findall(r"[a-z0-9']+", value.lower()))
    if previous:
        if decisions['editFit'] == 'needs original':
            import weekend_original
            return weekend_original.author(idea,twist,title=title,remix=remix,target='laptop',brief=brief)
    else:
        quote = words(decisions['actionQuote'])
        if decisions['fit'] != 'matches' or not quote or not any(' '+quote+' ' in ' '+words(s)+' ' for s in (idea,twist,spoken)):
            raise authoring.RemixNeedsChange('Tell your helper which pieces fall and what you want to do with them.')
    def changed(key, old, source):
        value = source[key]
        return old.get(key) if previous and value in ('keep', 0) else value
    old = previous or {}
    prior_board, prior_look = old.get('puzzle',{}), old.get('presentation',{})
    pieces = rules['pieces']
    if previous and pieces == ['keep']:
        pieces = prior_board['pieces']
    next_title = title if title is not None else old.get('title', decisions['title'])
    seed = old['seed'] if previous else int.from_bytes(hashlib.sha256(json.dumps([idea,twist,decisions,rules],
                                                       sort_keys=True).encode()).digest()[:4], 'big')
    recipe = {'game':'blocks', 'title':next_title, 'seed':seed,
              'theme':changed('theme',old,decisions),'pace':changed('pace',old,decisions),
              'goal':changed('goal',old,rules), 'puzzle':{'pieces':pieces,'tiles':changed('tiles',prior_board,decisions),
                          'width':changed('width',prior_board,rules),'height':changed('height',prior_board,rules)},
              'presentation':{'hero':'tile','light':changed('light',prior_look,decisions),
                              'sound':changed('sound',prior_look,decisions)}}
    validate(recipe)
    usage = {director:director_usage, levels:level_usage}
    if decisions['art'] == 'draw' or recipe['puzzle']['tiles'] != prior_board.get('tiles'):
        artist = authoring.ART_SKILL
        result = authoring.call_worker(cli, authoring.MODEL, artist, authoring.PIXELS,
                    {**data,'approved_puzzle':recipe, 'puzzle_assignment':
                     'Draw ONE original pixel tile emblem, visible on every falling tile. Use the requested '
                     'object, silhouette and colors. Leave transparent corners. Existing artwork is '
                     'original_game.sprite; preserve recognizable features when editing.'},36)
        sprite = authoring.finished_sprite(result[0]) if result else None
        if not sprite or sprite == old.get('sprite'):
            raise authoring.AuthorUnavailable('The tile artist could not finish new artwork. Please retry.')
        recipe['sprite'] = sprite
        usage[artist] = result[1]
    elif 'sprite' in old:
        recipe['sprite'] = old['sprite']
    if recipe == previous:
        raise authoring.RemixNeedsChange('Choose something to change about these tiles, sounds, pieces or rules.')
    validate(recipe)
    totals = None
    if all(usage.values()):
        totals = {k:sum(item[k] for item in usage.values()) for k in set.intersection(*(set(u) for u in usage.values()))}
    return {'recipe':recipe, 'author':{'mode':'ai','model':authoring.MODEL,'levelModel':authoring.MODEL,
            'skills':list(usage),'reasoningEffort':'xhigh','requestedServiceTier':'priority',
            'buildUsage':{'workers':usage,'totals':totals},'elapsedMs':round((time.monotonic()-start)*1000)}}
