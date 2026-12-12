"""Bounded, deterministic recall of complete shipped requests for one game.

This is lexical retrieval, not a summary or another inference. Call only after
normal original-plus-recent context overflows. Caller supplies one project's
successful releases in chronological order; failed edits are never memories.
"""
from collections import Counter
import re
import unicodedata

LIMIT = 24576
NOTE = ('Some older shipped requests are omitted. Included requests are complete and oldest first; '
        'later corrections and the current draft take priority. If a needed fact is absent or ambiguous, '
        'ask instead of inventing it.')
BUILDER_NOTE = ('Some older shipped requests are omitted. Included requests are complete and oldest first; '
                'apply later corrections and then the current request. If an omitted detail is uncertain, '
                'preserve the existing implementation rather than inventing a past decision.')
_STOP = frozenset('a an and are as at be been but by can could did do does for from game games get '
                  'had has have how i if in into is it its just keep let like make me my now of on '
                  'or our please should so some that the their them then there these they this to '
                  'too up us was we were what when where which who will with would you your '
                  'player players add change update want need remember decide decided chose chosen'.split())
_TOPICS = (
    ('name names named naming call called rename renaming character characters hero heroes mascot pet pets', 'identity'),
    ('color colors colour colours colored coloured palette red orange yellow green blue purple pink violet white black gray grey gold cyan', 'color'),
    ('control controls controlling touch tap tapping swipe drag button buttons dpad keyboard move movement moving jump jumping hop hopping steer steering', 'controls'),
    ('goal goals collect collecting catch catching score scoring point points win winning lose losing lives life health hearts heart', 'goal'),
    ('sound sounds audio music tone tones song songs mute volume', 'sound'),
    ('save saved saving progress unlock unlocked level levels checkpoint checkpoints', 'progress'),
    ('speed fast faster slow slower difficulty difficult easy harder timer timing time seconds', 'difficulty'),
)
_TOPICS = [(frozenset(words.split()), tag) for words, tag in _TOPICS]


def _features(text):
    words = set(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', text).casefold()))
    terms = {word[:-3]+'y' if len(word)>5 and word.endswith('ies') else
             word[:-1] if len(word)>4 and word.endswith('s') and not word.endswith('ss') else word
             for word in words if word not in _STOP and (len(word)>2 or word.isdecimal())}
    topics = {tag for vocabulary, tag in _TOPICS if words & vocabulary}
    return terms, topics


def select(requests, query, limit=LIMIT):
    """Keep original/recent and relevant old facts with later topical corrections."""
    if not requests or sum(map(len, requests)) <= limit:
        return list(requests)
    query_terms, query_topics = _features(query or '')
    features = [_features(text) for text in requests]
    frequency = Counter(word for words, _ in features for word in words)
    scores = [sum(1 / frequency[word] for word in words & query_terms) + .4 * len(topics & query_topics)
              for words, topics in features]
    # The original and two most recent releases remain visible, even if the
    # current question concerns a much older detail. No request is cut in half.
    selected = set()
    used = 0
    def include(index):
        nonlocal used
        if index not in selected and used + len(requests[index]) <= limit:
            selected.add(index)
            used += len(requests[index])
            return True
        return index in selected
    for index in (0, len(requests)-1, len(requests)-2):
        if index >= 0: include(index)
    relevant = sorted((i for i, score in enumerate(scores) if score > 0),
                      key=lambda i: (scores[i], i), reverse=True)
    def with_correction(index):
        terms, topics = features[index]
        anchors = terms & query_terms
        topics = topics & query_topics
        # Prefer a matching subject category over a shared character name:
        # a later name change must not crowd out an earlier color correction.
        correction = next((j for j in range(len(requests)-1, index, -1)
                           if (topics & features[j][1] if topics else anchors & features[j][0])), None)
        if correction is not None:
            include(correction)
        if correction is None or correction in selected:
            include(index)
    # Resolve any queried fact in the mandatory original before filling space.
    for index in sorted(selected):
        if scores[index] > 0: with_correction(index)
    for index in relevant: with_correction(index)
    # Use spare space for recent context, but never add a superseded old fact
    # when its newer matching evidence could not fit alongside it.
    for index in range(len(requests)-1, -1, -1): with_correction(index)
    return [text for index, text in enumerate(requests) if index in selected]
