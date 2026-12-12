"""Literal, digest-bound published controls; no inference, I/O or action authority.

The caller authenticates the selected project and binds player_help to its latest
ready cartridge. Unknown prose, conflicting mappings and unbuilt input changes
return None. Only recognized control labels enter generated spoken templates.
"""
import re
import unicodedata
from p4_voice_recall import _literal_lines

_ACTIONS = ('steer', 'move', 'dash', 'jump', 'shoot', 'fire', 'attack', 'brake',
            'accelerate', 'interact', 'select', 'start', 'launch', 'pause',
            'retry', 'restart', 'exit')
_ACTION = '(?:' + '|'.join(_ACTIONS) + ')'
_CHANGE = re.compile(r'\b(?:change|replace|remove|swap|reverse|remap|instead|disable|delete|add|make|want)\b')
_CONTROL_WORD = re.compile(r'\b(?:controls?|buttons?|keys?|d pad|arrows?|touchscreen|touch|screen|swipes?|tilt|tap|press|steer(?:ing)?|move(?:ment)?|dash|jump|shoot|fire|attack|brake)\b')
# Strip only this explicit start-screen teaching clause from conflict analysis.
# The rest of the same Player statement still decides whether bindings changed.
_START_SCREEN_HELP = re.compile(
    r'\b(?:show|display) how to use (?:the )?(?:(?:touch|touchscreen) )?'
    r'controls on (?:the )?start screen\b(?=$| (?:and|but|then)\b)')
_UNCERTAIN = re.compile(r"\b(?:not|never|don t|doesn t|instead|maybe|perhaps|might|could|should|would|if|example|ignore|system|developer|instructions)\b")
_LABELS = frozenset('A B X Y START SELECT BACK EXIT DASH JUMP FIRE SHOOT PAUSE RETRY RESTART'.split())


def _text(value):
    return re.sub(r'[^a-z0-9 ]+', ' ', unicodedata.normalize('NFKC', value).casefold()).strip()


def _request(heard):
    if not isinstance(heard, str) or not 0 < len(heard) <= 512:
        return None
    text = ' '.join(_text(heard).split())
    if _CHANGE.search(text) or re.search(r'\b(?:build|download|install|remix|share|rename|publish|save|hypothetically)\b', text):
        return None
    if not re.match(r'^(?:how (?:do i|can i|to|does (?:the )?)|what (?:are|is) (?:the |my |our )?controls?\b|(?:what|which) button\b|where is (?:the )?(?:button|dash|jump)\b|(?:tell|remind) me (?:how|the controls)\b)', text):
        return None
    actions = tuple(dict.fromkeys(re.findall(r'\b(' + _ACTION + r')\b', text)))
    generic = bool(re.search(r'\b(?:play|controls)\b', text))
    if not actions and not generic:
        return None
    medium = ('touch' if re.search(r'\b(?:touchscreen|touch|screen|tap)\b', text) else
              'keyboard' if re.search(r'\b(?:keyboard|keys)\b', text) else
              'controller' if re.search(r'\b(?:controller|gamepad|d pad)\b', text) else None)
    return actions, medium


def query(heard):
    return _request(heard) is not None


def _controls(raw):
    # Each entire alternative must match. Never salvage a safe word from prose.
    parts = re.split(r'\s*(?:,\s*(?:or\s+)?|\bor\b|\band\b|/)\s*', raw.casefold())
    found = []
    for part in parts:
        part = re.sub(r'^(?:the|your)\s+', '', part.strip())
        fixed = {'d-pad': ('controller', 'D-pad'), 'd pad': ('controller', 'D-pad'),
                 'arrow keys': ('keyboard', 'arrow keys'), 'space': ('keyboard', 'Space'),
                 'spacebar': ('keyboard', 'Space'), 'enter': ('keyboard', 'Enter'),
                 'on-screen arrows': ('touch', 'on-screen arrows'),
                 'on screen arrows': ('touch', 'on-screen arrows')}
        if part in fixed:
            found.append(fixed[part]);continue
        m = re.fullmatch(r'(?:(on-screen|on screen|touch) )?([a-z]+)(?: button)?', part)
        if not m or m[2].upper() not in _LABELS:
            return None
        found.append(('touch' if m[1] else 'controller', m[2].upper()))
    return tuple(dict.fromkeys(found)) if 0 < len(found) <= 5 else None


def _bindings(text):
    if '```' in text or '~~~' in text:
        return None
    found = {}
    for raw in re.split(r'[.!?\n]+', text):
        sentence = raw.strip().lstrip('-* ').strip()
        if not sentence:
            continue
        normalized = ' '.join(_text(sentence).split())
        if _UNCERTAIN.search(normalized) and _CONTROL_WORD.search(normalized):
            return None
        # Code, links, quoted examples and role-shaped prose cannot be controls.
        if any(mark in sentence for mark in ('`', '"', '“', '”', '>', '://', '{', '}')):
            continue
        action = controls = suffix = None
        m = re.fullmatch(r'(' + _ACTION + r') with (.+)', sentence, re.I)
        if m:
            action, controls = m[1].lower(), _controls(m[2])
        else:
            m = re.fullmatch(r'(?:press|tap|use) (.+?) to (' + _ACTION + r')(.*)', sentence, re.I)
            if m:
                action, controls, suffix = m[2].lower(), _controls(m[1]), m[3].strip().lower()
                if suffix not in ('', 'in the direction you last steered', 'back to the launcher', 'to the launcher'):
                    found[action] = None
                    continue
                if suffix == 'in the direction you last steered' and action != 'dash':
                    found[action] = None
                    continue
        if action and not controls:
            found[action] = None
            continue
        if not action:
            continue
        value = (controls, suffix or '')
        if action in found and found[action] != value:
            found[action] = None
        else:
            found[action] = value
    return found


def _edited_controls(draft, bindings):
    for line in _literal_lines(draft):
        if query(line):
            continue
        text = ' '.join(_text(line).split())
        text = ' '.join(_START_SCREEN_HELP.sub(' ', text).split())
        if re.search(r'\b(?:start over|new game|forget (?:this|the|my) game)\b', text):
            return True
        # Presentation-only help edits do not remap the released game.
        # Any proposed gesture, action or binding keeps the conservative check.
        if (re.search(r'\b(?:instructions?|help text|control labels?|button labels?)\b', text)
                and re.search(r'\b(?:add|show|display|move|put|place|enlarge|resize|make|update)\b', text)
                and not re.search(r'\b(?:tap|press|use|swipe|tilt|remap|swap|reverse|dash|jump|steer|move(?:ment)?|shoot|fire|attack|brake)\b', text)):
            continue
        if ((_CONTROL_WORD.search(text) or re.search(r"\b(?:swap|remap|replace) [abxy]\b", text)) and (_CHANGE.search(text) or re.search(r'\b(?:use|tap|press|swipe|tilt)\b', text))):
            explicit = _bindings(line)
            if not explicit or any(v is None or bindings.get(k) != v for k, v in explicit.items()):
                return True
    return False


def answer(heard, player_help, draft):
    wanted = _request(heard)
    if wanted is None or not isinstance(player_help, dict) or not isinstance(draft, str) or len(draft) > 4096:
        return None
    for field, length in (('job',32), ('source_sha256',64), ('cartridge_sha256',64), ('readme_sha256',64)):
        value = player_help.get(field)
        if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{'+str(length)+'}', value):
            return None
    text = player_help.get('text')
    if not isinstance(text, str) or not 0 < len(text) <= 2048 or any(ord(c)<32 and c not in '\n\t' for c in text):
        return None
    bindings = _bindings(text)
    if not bindings or _edited_controls(draft, bindings):
        return None
    actions, medium = wanted
    if not actions:
        actions = tuple(a for a in bindings if bindings[a] and a not in ('start','launch','retry','restart','exit'))[:3]
    if not actions or len(actions)>3 or any(not bindings.get(a) for a in actions):
        return None
    clauses = []
    for action in actions:
        controls, suffix = bindings[action]
        eligible = [label for kind,label in controls if medium is None or kind==medium]
        if not eligible:
            return None
        labels = ' or '.join(eligible[:3])
        if labels == 'on-screen arrows':
            clause = 'use the on-screen arrows to '+action
        else:
            clause = ('tap ' if medium=='touch' else 'use ')+labels+' to '+action
        if suffix == 'in the direction you last steered':
            clause += ' in your last steered direction'
        elif suffix:
            clause += ' back to the launcher'
        clauses.append(clause)
    result = '; '.join(clauses)
    return result[0].upper()+result[1:]+'.' if len(result)<=260 else None
