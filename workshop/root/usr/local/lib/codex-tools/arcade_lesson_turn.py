"""Interpret one learner's answer using the same authored lesson on either device."""
import re

from arcade_course import lesson_tracks, common_answers


def _words(text):
    return ' '.join(re.findall(r"[a-z0-9]+", text.casefold().replace("’", "'").replace("'", "")))


def _contains(words, phrase):
    return bool(phrase) and ' ' + phrase + ' ' in ' ' + words + ' '


def _matches(words, labels):
    return any(_contains(words, _words(label)) for label in labels)


def identify_starter(text):
    words = _words(text)
    # Genre words also occur in children's original pitches and saved drafts.
    # Enter an authored lesson when they name its game or ask for a starter.
    wants_lesson = bool({'starter', 'lesson'}.intersection(words.split()))
    matches = []
    for key, track in lesson_tracks().items():
        title = _words(track['title'])
        named = words == title if key == 'custom' else _contains(words, title)
        if named or text.strip() == key or (wants_lesson and _matches(words, [key, *track['aliases']])):
            matches.append(key)
    return matches[0] if len(matches) == 1 else None


def _stage(starter_id, stage_id):
    track = lesson_tracks().get(starter_id)
    if not track or type(stage_id) is not int:
        raise ValueError('Choose a game and a lesson step.')
    for stage in track['stages']:
        if stage['id'] == stage_id:
            return stage
    raise ValueError('Choose a game and a lesson step.')


def _is_question(text, words):
    return '?' in text or re.search(r'\b(?:i wonder|i want to know|tell me|can you explain|help me understand)\b', words) or re.match(r'^(?:what|how|when|which|why|where|who|can|could|does|do|is|are|should|will|would)\b', words) is not None


def _faq(words, stages):
    best, best_size = None, 0
    for stage in stages:
        for entry in stage.get('answers', []):
            for key in entry['keys']:
                phrase = _words(key)
                if len(phrase) > best_size and _contains(words, phrase):
                    best, best_size = entry['reply'], len(phrase)
    return best


def answer(starter_id, stage_id, text, *, previous=None):
    """A choice records a plan. Only the game's normal workflow can grant build/play credit."""
    if not isinstance(text, str) or not text.strip() or len(text) > 1800:
        raise ValueError('Give your idea in a short sentence.')
    stage = _stage(starter_id, stage_id)
    choices = stage['choices']
    words = _words(text)
    prior = next((x for x in choices if x['id'] == previous), None)
    options = ' or '.join(x['label'].rstrip('?.!') for x in choices) + '?'
    result = {'kind': 'clarify', 'accepted': False, 'choiceId': None, 'reply': options,
              'prompt': '', 'test': stage['test'], 'question': stage['question'],
              'facts':[stage['help'], *(row['reply'] for row in stage.get('answers', []))]}
    if re.search(r'\b(?:repeat|say (?:it|that|the question) again|ask (?:it|that|me) again)\b', words):
        return dict(result, kind='repeat', reply=prior['reply'] if prior else stage['question'])
    if _matches(words, ['havent played', 'have not played', 'didnt try', 'did not try', 'not tried', 'havent tried']):
        return dict(result, kind='help', reply=stage['test'])
    if _matches(words, ['not sure', 'dont know', 'no idea', 'need help', 'im stuck', 'i am stuck',
                        'dont understand', 'help me choose']) or words in ('help', 'help please', 'unsure', 'stuck', 'idk'):
        return dict(result, kind='help', reply=stage['help'] + ' ' + (prior['reply'].split('. ')[-1] if prior else options))
    if re.fullmatch(r'(?:(?:yes|ok|okay|please) )*(?:build|start building) (?:it|this|my game|the game)(?: now| please)?', words):
        return dict(result, kind='build-request', reply='Open your prompt in Write my idea to build this change.')
    polite = re.fullmatch(r'(?:(?:can|could|may) (?:i|we)|(?:is it|would it be) okay (?:if i|to)) (?:please )?(?:choose|pick|take|try) (.+)', words)
    if polite:
        words = polite.group(1)
    other_stages = [s for s in lesson_tracks()[starter_id]['stages'] if s['id'] != stage_id]
    fact = _faq(words, [stage, *other_stages])
    if not polite and _is_question(text, words):
        proposing = re.search(r'\b(?:could|can|should|if) (?:we|i|you) (?:add|invent|design|create|replace)\b', words)
        if proposing:
            return dict(result, kind='open-question', reply='That is an idea to design. What should the player be able to do?')
        fact = fact or _faq(words, [{'answers':common_answers()}])
        if fact:
            return dict(result, kind='question', reply=fact)
        return dict(result, kind='open-question', reply='I don’t have an answer for that detail yet. ' + stage['help'])
    if prior and _matches(words, ['use the example','use that example','use this example','use that prompt','use the sample prompt']):
        return dict(result, kind='use-example', accepted=True, choiceId=prior['id'], prompt=prior['prompt'],
                    reply='You chose the example prompt.')
    if prior and _matches(words, ['read the prompt','read the example','give me a prompt','give me an example','show the example']):
        return dict(result, kind='example', prompt=prior['prompt'], reply=prior['prompt'])
    if not words or words in ('yes', 'no', 'ok', 'okay', 'sure', 'both', 'either', 'whatever'):
        return result
    ordinal = re.fullmatch(r'(?:(?:i (?:pick|choose|want)|lets (?:pick|try)|ill (?:take|try)) )?(?:the )?'
                           r'(?:(?:option|choice|number) )?(first|second|one|two|1|2)(?: one)?(?: please)?', words)
    if ordinal:
        matches = [choices[int(ordinal.group(1) in ('second', 'two', '2'))]]
    else:
        # "Not the star, the crate" must never be saved as the star.
        positive = words if polite else re.split(r'\b(?:but|instead i(?:d)? (?:want|choose|pick)|i mean)\b|[,;]', text.casefold())[-1]
        if re.search(r"\b(?:not|never|no|dont|do not)\b", _words(positive)):
            return result
        matches = [x for x in choices if _matches(_words(positive), [x['id'], x['label'], *x.get('aliases', [])])]
    if re.search(r'\b(?:password|phone number|home address|my school is|my full name is|my name is)\b|\S@\S', text, re.I):
        return dict(result, kind='help', reply='Use a made-up game idea. ' + stage['question'])
    exact_choice = any(words in (_words(label) for label in [x['id'], x['label'], *x.get('aliases', [])]) for x in matches)
    correction = bool(re.match(r'^(?:instead|actually|switch|change|rather|i mean|i choose|i pick|the other)\b', words))
    if len(matches) > 1:
        return result
    if prior and words in ('same', 'the same', 'keep it', 'keep my choice'):
        matches = [prior]
        exact_choice = True
    if prior and not ordinal and not exact_choice and not correction:
        if stage_id in (2, 5):
            if words in ('cool', 'nice', 'ok', 'done', 'nothing yet'):
                return dict(result, reply='What did you see or hear when you tried it?')
            return dict(result, kind='observation', accepted=True, choiceId=prior['id'], detail=text.strip(),
                        reply='Keep that observation for your comparison.', prompt=prior['prompt']+' My observation: '+text.strip())
        detail = text.strip().rstrip(' .!')
        # Speak a short, game-specific detail verbatim only when all its words are familiar.
        safe = set('a an at and around as before after behind blue bend bubble circle corner crate down end entrance exit faster first frog front gold green hare high in inside it jelly kart left little middle on orange out outside pink purple raccoon red right round second slower square star start straight the then to top triangle turn way yellow'.split())
        recap = ('You chose “' + detail + '”.' if 0 < len(detail) <= 70 and set(_words(detail).split()) <= safe
                 else 'I’ll use your detail for this change.')
        return dict(result, kind='detail', accepted=True, choiceId=prior['id'], detail=text.strip(),
                    prompt=prior['prompt']+' Use my detail for this change: '+text.strip(), reply=recap)
    if matches:
        choice = matches[0]
        return dict(result, kind='choice', accepted=True, choiceId=choice['id'], label=choice['label'], reply=choice['reply'], prompt=choice['prompt'])
    if fact:
        return dict(result, kind='question', reply=fact)
    return dict(result, kind='custom', accepted=True, reply='Try your idea and look for what happens. ' + stage['test'],
                prompt=text.strip())


def lesson_turn(saved, context, heard):
    """Produce a turn and the state to commit atomically with its successful spoken reply."""
    tracks = lesson_tracks()
    words = _words(heard)
    stage_request = re.fullmatch(r'(?:(?:lets|can we|please) )?(?:(?:go|return|skip|switch) to |start |open )?'
                                 r'(?:stage|step|lesson) (one|two|three|four|five|[1-5])(?: please)?', words)
    named = identify_starter(heard)
    starter = saved.get('starter') or identify_starter(context.get('title', '')) or context.get('draft_starter')
    asking = _is_question(heard, words)
    if named and (not starter or not asking):
        starter = named
    if not starter or starter not in tracks:
        return None
    state = dict(saved) if saved.get('starter') == starter else {
        'starter':starter, 'stage':2 if context.get('state') == 'ready' and context.get('latest_job') else 1, 'choices':{}}
    state['choices'] = dict(state['choices'])
    stage_id = state['stage']
    new_step = False
    built_stage = None
    if stage_request:
        ids = ['one','two','three','four','five']
        key = stage_request.group(1)
        stage_id = int(key) if key.isdigit() else ids.index(key) + 1
        state.pop('awaiting', None)
        new_step = True
    elif (state.get('awaiting', {}).get('kind') in ('build','detail') and context.get('state') == 'ready' and
          context.get('latest_job') and context['latest_job'] != state['awaiting'].get('job')):
        built_stage = stage_id
        stage_id = min(stage_id + 1, 5)
        state.pop('awaiting')
        new_step = True
    state['stage'] = stage_id
    stage = _stage(starter, stage_id)
    choices = state['choices']
    selected = choices.get(str(stage_id))
    opening = not saved or (named and named != saved.get('starter'))
    result = answer(starter, stage_id, heard, previous=selected)
    if (context.get('native_course') and not stage_request and not asking and stage_id in (2, 5)
            and state.get('awaiting', {}).get('kind') == 'observation'
            and result['kind'] in ('clarify', 'custom', 'observation')):
        from p4_native_course import play_report
        if play_report(heard):
            result.update(kind='observation', accepted=True)
        else:
            result.update(kind='clarify', accepted=False, prompt='', reply='What happened when you tried that move?')
    if built_stage is not None:
        result['completedBuildStage'] = built_stage
    if stage_request or context.get('opening_starter') or ((opening or new_step) and not asking and result['kind'] not in ('choice','help','repeat')):
        result.update(kind='starter' if opening and (named or context.get('opening_starter')) and not stage_request else 'prompt',
                      accepted=False, reply=stage['question'], prompt='')
    elif words in ('next', 'next step', 'whats next', 'what next', 'what should i do next'):
        waiting = state.get('awaiting', {}).get('kind')
        tip = ('Say “build it now” to try your change.' if waiting == 'build' else
               'Play the same move, then tell me what happened.' if waiting == 'observation' else stage['question'])
        result.update(kind='help', accepted=False, reply=tip, prompt='')
    elif result['kind'] == 'observation' and state.get('awaiting', {}).get('kind') == 'observation':
        state.pop('awaiting')
        state['stage'] = min(stage_id + 1, 5)
        result['reply'] = ('You can share that observation with your partner.' if stage_id == 5 else
                           'Keep that observation. ' + _stage(starter, state['stage'])['question'])
    elif state.get('awaiting', {}).get('kind') == 'observation' and result['kind'] == 'custom':
        # A selection says what to try. A learner's report can continue the conversation.
        if re.search(r'\b(?:i (?:saw|heard|noticed|tried|missed|got|lost|won|played|caught)|it (?:was|went|felt|worked|didnt|did)|'
                     r'it (?:sped|slowed|turned|stopped)|was (?:faster|slower|easier|harder)|matched my|i could)\b', words):
            state.pop('awaiting')
            state['stage'] = min(stage_id + 1, 5)
            result.update(kind='observation', accepted=True, reply=(
                _stage(starter, state['stage'])['question'] if stage_id < 5 else 'Share what you noticed and which choice you made.'))
        else:
            result.update(kind='clarify', accepted=False, prompt='', reply='What did you see or hear when you tried it?')
    elif result['accepted']:
        choices[str(stage_id)] = result['choiceId'] or 'custom'
        if stage_id in (1, 3, 4):
            waiting = 'detail' if result['kind'] == 'choice' and '?' in result['reply'] else 'build'
            state['awaiting'] = {'kind':waiting,'job':context.get('latest_job')}
            if '?' not in result['reply']:
                result['reply'] += ' Should I build it now?'
        else:
            state['awaiting'] = {'kind':'observation'}
    return state, result
