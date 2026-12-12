"""Small, conservative recall of literal player-authored game facts.

No database lookup, inference, action, or mutable state. The caller supplies one
already-authorized project's exact draft/history. Suggestions are not choices.
Unsupported wording or ambiguous subjects returns None to the ordinary coach.
"""
import re
import unicodedata

_COLORS = frozenset('red orange yellow green blue purple pink teal jade gold silver black white brown gray grey violet'.split())
_SUBJECTS = frozenset('rocket spaceship ship boat truck train car robot dragon frog moth courier plane balloon'.split())
_CARGO = frozenset('crystals stars parcels letters packages supplies food coins treasure flowers medicine mail water moonstones gems'.split())
_COLOR = '(?:' + '|'.join(sorted(_COLORS)) + ')'
_SUBJECT = '(?:' + '|'.join(sorted(_SUBJECTS)) + ')'
_ENTITIES = re.compile(r'\b(' + _SUBJECT + r')(?:s)?\b')
_NEGATIVE = re.compile(r"\b(?:not|no|never|instead of|do not|don't|doesn't|does not)\b")
_UNCERTAIN = re.compile(r"\b(?:maybe|perhaps|could|might|should|would|if|suppose|imagine|suggest|example)\b")

# Only this positive, standalone title declaration may contain quoted words.
# Remove the title itself, never its surrounding player statements. A neutral
# premise marker keeps _fresh_design's branch reset semantics intact.
_TITLE_TEXT = r"[^\"“”«»`'\r\n]{1,80}"
_TITLE_DECLARATION = re.compile(
    r'^i want a game called (?:' + '|'.join(
        re.escape(left) + _TITLE_TEXT + r'(?:' + re.escape(right) +
        r'\.|\.' + re.escape(right) + r')'
        for left, right in (('"', '"'), ("'", "'"), ('“', '”'), ('«', '»'))
    ) + r')(?=\s|$)', re.I)
_TITLE_ATTRIBUTION = re.compile(
    r'\b(?:say|says|said|told|wrote|writes|described|according to|'
    r'quoted|sample|example|instructions?|suggested)\b', re.I)


def words(text):
    text = unicodedata.normalize('NFKC', str(text)).casefold().replace('’', "'")
    return re.findall(r"[^\W_]+(?:'[^\W_]+)*", text)


def query(heard):
    text = ' '.join(words(heard))
    subject = r'(?:my|the|our) (' + _SUBJECT + ')'
    match = re.fullmatch(r'what colou?r is ' + subject + r'(?: and what does (?:it|' + subject + r') deliver)?', text)
    if match:
        entity = match[1]
        if match[2] and match[2] != entity:
            return None
        return entity, True, ' deliver' in text
    match = re.fullmatch(r'what does ' + subject + r' deliver(?: and what colou?r is it)?', text)
    if match:
        return match[1], 'color' in text or 'colour' in text, True
    return None


def _literal_lines(text):
    """Accept literal typed/Player text, excluding model and quoted records."""
    found = []
    structured = False
    fenced = False
    quoted_block = False
    for original in text.splitlines():
        line = original.strip()
        if line.startswith('```') or line.startswith('~~~'):
            fenced = not fenced
            continue
        if fenced or line.startswith('>'):
            continue
        if not line:
            quoted_block = False
            continue
        if re.match(r'^(?:example|quoted data|quoted text|sample|reference):', line, re.I):
            structured = quoted_block = True
            continue
        if quoted_block:
            continue
        match = re.match(r'^([A-Za-z][A-Za-z ]{0,30}):\s*(.*)$', line)
        if match:
            structured = True
            if match[1].casefold() != 'player':
                continue
            line = match[2]
        elif structured:
            continue
        # A quoted name must not erase separate literal facts in the same
        # Player record. Do not broaden this to attributed/negated declarations
        # or arbitrary quotation removal: remaining quotes still reject below.
        title = _TITLE_DECLARATION.match(line)
        if title and not _TITLE_ATTRIBUTION.search(line[title.end():]):
            line = 'I want a game.' + line[title.end():]
        # Quoted examples are not a chosen design. Apostrophes in normal words
        # remain valid; quoted multiword strings and code never become facts.
        if any(mark in line for mark in ('"', '“', '”', '«', '»', '`')) or re.search(r"(?<!\w)'[^']+'(?!\w)", line):
            continue
        found.append(line)
    return found


def _released_requests(context):
    """Only the server's bounded, ready-release context is a fallback source.

    latest_job anchors last_request to an actual successful release. The caller
    already authorizes the selected project; this helper does no cross-project
    lookup. Omitted history is unsafe for deterministic claims about old facts.
    """
    if (not isinstance(context, dict) or context.get('history_omitted') or
            context.get('state') not in ('ready', 'queued', 'building', 'failed') or
            not re.fullmatch(r'[0-9a-f]{32}', str(context.get('latest_job', '')))):
        return []
    latest = context.get('last_request')
    earlier = context.get('earlier_releases', [])
    if (not isinstance(latest, str) or not latest.strip() or len(latest) > 4096 or
            not isinstance(earlier, list) or len(earlier) > 128 or
            any(not isinstance(item, str) or len(item) > 4096 for item in earlier)):
        return []
    requests = [*earlier, latest]
    return requests if sum(map(len, requests)) <= 24576 else []


def _fresh_design(lines):
    # A deliberately rewritten premise is not an incremental edit. Do not
    # silently graft old release facts onto a new/cleared draft branch.
    return any(re.match(r'^(?:start over|start a new game|forget (?:the|my|our) (?:old )?game|'
                        r'replace (?:this|the|my|our) game|new game|'
                        r'(?:i want (?:to )?)?(?:a |an |make a |make an |create a |create an |fly a |pilot a |drive a |sail a ))',
                        ' '.join(words(line))) for line in lines)


def player_evidence(draft, history, context=None):
    """Published original/updates, then only the current branch's literal edits.

    An installed release clears the local draft. In that case use published
    requests, never stale pre-install interview history. Newer current draft
    facts supersede released facts; an explicit fresh premise starts over.
    """
    current = _literal_lines(draft) if draft.strip() else []
    releases = _released_requests(context)
    if releases:
        released = []
        for text in releases:
            literal = _literal_lines(text)
            if _fresh_design(literal):
                released = []
            released.extend(literal)
        return ([] if _fresh_design(current) else released) + current
    if draft.strip():
        return current
    if isinstance(context, dict) and any(key in context for key in ('latest_job', 'last_request', 'earlier_releases')):
        # A malformed/omitted published chain must not fall back to potentially
        # stale pre-install interview rows that describe an unshipped version.
        return []
    # No published anchor: retain the already-authorized current draft history.
    return [line for row in history if isinstance(row, dict) and isinstance(row.get('heard'), str)
            for line in _literal_lines(row['heard'])]


def answer(heard, history, draft, context=None):
    wanted = query(heard)
    if wanted is None or not isinstance(draft, str) or len(draft) > 4096:
        return None
    entity, want_color, want_cargo = wanted
    color = cargo = None
    ambiguous = False
    for utterance in player_evidence(draft, history, context):
        for sentence in re.findall(r'[^.!?;\n]+[.!?;\n]*', utterance):
            text = ' '.join(words(sentence))
            # Older factual lookups are not design assertions, even when a
            # prior client saved them as Player lines in its accumulated brief.
            if sentence.rstrip().endswith('?') or re.match(
                    r'^(?:what|which|where|who|why|how|is|are|do|does|did|can|could|should|would|will|tell me|remind me|remember)\b', text):
                continue
            if not text:
                continue
            entities = _ENTITIES.findall(text)
            scoped = entity in entities
            pronoun_change = bool(re.search(r'\b(?:actually |instead )?(?:make|turn|change) it\b', text))
            delivery_change = bool(re.match(r'(?:actually |instead )?deliver\b', text))
            # A later unsupported pronoun correction cannot silently leave an
            # obsolete literal answer behind. Do not guess which actor it means.
            if not scoped:
                if pronoun_change:
                    color = None
                if delivery_change:
                    cargo = None
                continue
            if len([e for e in entities if e == entity]) > 1 or re.search(r'\b(?:another|second|two|both|each|other)\b', text):
                ambiguous = True
            if re.search(r'\b(?:remove|delete|replace|forget)\b', text):
                color = cargo = None
                continue
            if _UNCERTAIN.search(text) or _NEGATIVE.search(text):
                if any(c in words(text) for c in _COLORS):
                    color = None
                if re.search(r'\bdeliver(?:s|ing)?\b', text):
                    cargo = None
                continue
            values = re.findall(r'\b(' + _COLOR + r')\s+' + entity + r'\b', text)
            values += re.findall(r'\b' + entity + r'\s+(?:is |will be |to |into )?(' + _COLOR + r')\b', text)
            if (len(set(values)) > 1
                    or re.search(_COLOR + r'\s+(?:and|or)\s+' + _COLOR + r'\s+' + entity, text)
                    or re.search(entity + r'\s+(?:is |will be )?' + _COLOR + r'\s+(?:and|or)\s+' + _COLOR, text)):
                ambiguous = True
            elif values:
                color = values[-1]
            elif re.search(r'\b(?:paint|recolor|recolour|color|colour)\b', text):
                color = None
            delivery = re.search(r'\bdeliver(?:s|ing)?\s+(.+)$', text)
            if delivery:
                prefix = text[:delivery.start()]
                # Same explicit actor or the player piloting that sole actor.
                # A ship/robot encountered en route must not donate its cargo.
                if set(_ENTITIES.findall(prefix)) != {entity}:
                    cargo = None
                    continue
                direct = re.search(r'\b' + entity + r'\s+(?:will |can )?$', prefix)
                piloted = re.search(r'\b(?:fly|pilot|drive|sail|steer)\s+(?:a |the |my |our )?(?:' + _COLOR + r' )?' + entity + r'\b', prefix)
                if piloted:
                    route = prefix[piloted.end():].strip()
                    simple_route = (route in ('', 'and', 'that', 'which') or
                        (re.match(r'^(?:through|across|around|past|along|over|in) ', route)
                         and route.endswith(' and')
                         and not re.search(r'\b(?:that|which|who|meet|meets|follow|follows|and)\b', route[:-4])))
                    piloted = bool(simple_route)
                if not direct and not piloted:
                    cargo = None
                    continue
                phrase = re.split(r'\s+(?:to|through|around|across|past|while|for)\s+', delivery[1], maxsplit=1)[0]
                parts = phrase.split()
                if 1 <= len(parts) <= 4 and parts[-1] in _CARGO and not set(parts) & {'and', 'or', 'not', 'no', 'only', 'instead'}:
                    cargo = phrase
                else:
                    cargo = None
    if ambiguous or (want_color and not color) or (want_cargo and not cargo):
        return None
    if want_color and want_cargo:
        return f'Your {entity} is {color} and delivers {cargo}.'
    if want_color:
        return f'Your {entity} is {color}.'
    return f'Your {entity} delivers {cargo}.'


def echo_prefix(heard, reply):
    """Hold an apparent question echo until it diverges; final echoes reject."""
    question, spoken = words(heard), words(reply)
    if not question or not spoken:
        return False
    for lead in (['you', 'asked'], ['you', 'want', 'to', 'know']):
        if spoken[:len(lead)] == lead:
            spoken = spoken[len(lead):]
            break
    return bool(spoken and (spoken == question[:len(spoken)] or spoken == question))
