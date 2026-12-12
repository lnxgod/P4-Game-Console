"""Child-safe view of real desktop-owned input requests, kept in memory only.

Structured requestUserInput and agentMessage.questions have answer routes.
Permissions, secrets, MCP elicitation, and unknown request types retain Codex's
instructor controls. IDs never come from the browser; replies bind to one relay.
"""
import hashlib
import json
import time
import uuid


QUESTION_METHOD = 'item/tool/requestUserInput'
AUTOMATIC = {'item/tool/call', 'account/chatgptAuthTokens/refresh',
             'attestation/generate', 'currentTime/read'}
MAX_REQUESTS = 32
MAX_REQUEST_BYTES = 24576
MAX_REPLY_BYTES = 49152
REPLY_OPEN = '<send_user_message_question_reply>'
REPLY_CLOSE = '</send_user_message_question_reply>'


def reply_ids(content):
    """Read only the real native async-answer envelope; never infer plain text."""
    if not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict):
        return []
    value = content[0].get('text') if content[0].get('type') == 'text' else None
    if not isinstance(value, str) or len(value) > MAX_REQUEST_BYTES:
        return []
    value = value.strip()
    if not value.startswith(REPLY_OPEN) or not value.endswith(REPLY_CLOSE):
        return []
    try:
        values = json.loads(value[len(REPLY_OPEN):-len(REPLY_CLOSE)])
        if isinstance(values, dict):
            values = [values]
        if not isinstance(values, list) or len(values) > 3:
            return []
        return [text(item['questionItemId'], 320) for item in values
                if isinstance(item, dict) and isinstance(item.get('answer'), str)]
    except (ValueError, KeyError):
        return []


def identity(value):
    # JSON-RPC permits both integer and string IDs; 7 and "7" are different.
    return (type(value).__name__, value) if type(value) in (str, int) else None


def text(value, limit, *, empty=False):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise ValueError('The question needs instructor help in Codex.')
    if any(ord(char) < 32 and char not in '\n\t' for char in value):
        raise ValueError('The question needs instructor help in Codex.')
    return value


def public_questions(params):
    questions = params.get('questions')
    if not isinstance(questions, list) or not 1 <= len(questions) <= 3:
        raise ValueError('The question needs instructor help in Codex.')
    result = []
    seen = set()
    for question in questions:
        if not isinstance(question, dict) or question.get('isSecret') not in (None, False):
            raise ValueError('This request needs an instructor in Codex.')
        key = text(question.get('id'), 320)
        if key in seen:
            raise ValueError('The question needs instructor help in Codex.')
        seen.add(key)
        options = question.get('options')
        if options is None:
            options = []
        if not isinstance(options, list) or len(options) > 8:
            raise ValueError('The question needs instructor help in Codex.')
        choices = []
        for option in options:
            if not isinstance(option, dict):
                raise ValueError('The question needs instructor help in Codex.')
            choices.append({'label': text(option.get('label'), 240),
                            'description': text(option.get('description', ''), 600, empty=True)})
        if len({option['label'] for option in choices}) != len(choices):
            raise ValueError('The question needs instructor help in Codex.')
        result.append({'id': key, 'header': text(question.get('header', ''), 160, empty=True),
                       'question': text(question.get('question'), 2000),
                       'options': choices, 'allowOther': True})
    if len(json.dumps(result).encode()) > 24000:
        raise ValueError('The question needs instructor help in Codex.')
    return result


class Inbox:
    """Called only while the relay's lock is held; never stores a transcript."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.epoch = uuid.uuid4().hex
        self.requests = {}
        self.receipts = {}
        self.answered_ids = set()
        self.answered_questions = set()
        self.turns = {}
        self.turn_versions = {}
        self.hydrating = set()
        self.calls = {}
        self.overflow = False

    def mark_answered(self, thread, ids):
        for key in ids:
            if len(self.answered_questions) >= 256:
                self.answered_questions.pop()
            self.answered_questions.add((thread, key))
        for key, request in list(self.requests.items()):
            if request['threadId'] != thread or request.get('transport') != 'async':
                continue
            remaining = [question for question in request['questions'] if question['id'] not in ids]
            if not remaining:
                self.requests.pop(key, None)
            elif remaining != request['questions']:
                request['questions'] = remaining
                request['revision'] = uuid.uuid4().hex

    def set_turn(self, thread, turn_id, status):
        if not isinstance(thread, str) or not isinstance(turn_id, str):
            return
        prior = self.turns.get(thread)
        if prior and prior['id'] != turn_id:
            for key, request in list(self.requests.items()):
                if request['threadId'] == thread and request.get('transport') == 'async':
                    self.requests.pop(key, None)
        if len(self.turns) >= 64 and thread not in self.turns:
            self.turns.pop(next(iter(self.turns)))
        self.turns[thread] = {'id': turn_id, 'status': status}
        self.turn_versions[thread] = self.turn_versions.get(thread, 0) + 1

    def observe_item(self, thread, turn_id, item):
        if not isinstance(item, dict) or not isinstance(thread, str) or not isinstance(turn_id, str):
            return
        if item.get('type') == 'userMessage':
            self.mark_answered(thread, reply_ids(item.get('content')))
            return
        if item.get('type') != 'agentMessage' or not item.get('questions'):
            return
        latest = self.turns.get(thread)
        if latest and latest['id'] != turn_id:
            return  # Late items from a superseded turn are never new questions.
        if not latest:
            self.set_turn(thread, turn_id, 'inProgress')
        item_id = text(item.get('id'), 160)
        key = ('async', thread, item_id)
        if len(self.requests) >= MAX_REQUESTS and key not in self.requests:
            self.overflow = True
            return
        source = item['questions']
        fingerprint = hashlib.sha256(json.dumps([turn_id, source], sort_keys=True).encode()).hexdigest()
        previous = self.requests.get(key)
        if previous and previous['fingerprint'] == fingerprint:
            return
        request = {'id': self.epoch + ':' + uuid.uuid4().hex, 'revision': uuid.uuid4().hex,
                   'kind': 'instructor', 'threadId': thread, 'turnId': turn_id, 'itemId': item_id,
                   'transport': 'async', 'nativeId': None, 'fingerprint': fingerprint, 'status': 'pending',
                   'questions': [], 'message': 'Your helper needs an instructor. Open Codex together to continue.'}
        try:
            if not isinstance(source, list) or not 1 <= len(source) <= 3:
                raise ValueError('Unsupported question.')
            normalized = []
            for index, question in enumerate(source):
                if not isinstance(question, dict) or set(question) - {'title', 'options'}:
                    raise ValueError('Unsupported question.')
                options = question.get('options') or []
                if not isinstance(options, list):
                    raise ValueError('Unsupported options.')
                normalized.append({'id': json.dumps(['request_user_input_async', item_id, index], ensure_ascii=False, separators=(',', ':')),
                                   'header': 'Your idea', 'question': question.get('title'),
                                   'options': [{'label': value, 'description': ''} for value in options]})
            # Native async IDs include the item ID plus the question index.
            result = public_questions({'questions': normalized})
            result = [question for question in result if (thread, question['id']) not in self.answered_questions]
            if not result:
                return
            request.update(kind='question', questions=result, message='Your helper has a question for your game!')
        except ValueError:
            pass
        self.requests[key] = request

    def upstream(self, message):
        method = message.get('method')
        params = message.get('params') or {}
        if not isinstance(params, dict):
            return
        if not method:
            call = self.calls.pop(identity(message.get('id')), None)
            if call and 'error' not in message:
                self.mark_answered(call['threadId'], call.get('answers', []))
                result = message.get('result') or {}
                data = result.get('thread') or {}
                turns = data.get('turns') or []
                if call['method'] == 'thread/turns/list' and call.get('latestPage'):
                    rows = result.get('data') or []
                    data = {'id': call['threadId']}
                    turns = rows[:1]
                if (turns and isinstance(turns[-1], dict)
                        and self.turn_versions.get(call['threadId'], 0) == call.get('turnVersion', 0)):
                    last = turns[-1]
                    self.set_turn(data.get('id'), last.get('id'), last.get('status'))
                    for item in last.get('items') or []:
                        self.observe_item(data.get('id'), last.get('id'), item)
                if call['method'] == 'thread/items/list':
                    thread = call['threadId']
                    latest = self.turns.get(thread) or {}
                    if call.get('turnId') not in (None, latest.get('id')):
                        return
                    if call.get('ascending') and result.get('nextCursor'):
                        self.hydrating.add(thread)
                    else:
                        self.hydrating.discard(thread)
                    for entry in result.get('data') or []:
                        if isinstance(entry, dict) and entry.get('turnId') == latest.get('id'):
                            self.observe_item(thread, entry['turnId'], entry.get('item'))
            return
        if method in ('turn/started', 'turn/completed'):
            turn = params.get('turn') or {}
            self.set_turn(params.get('threadId'), turn.get('id'),
                          turn.get('status', 'inProgress' if method == 'turn/started' else 'completed'))
            for item in turn.get('items') or []:
                self.observe_item(params.get('threadId'), turn.get('id'), item)
        elif method in ('item/started', 'item/completed'):
            self.observe_item(params.get('threadId'), params.get('turnId'), params.get('item'))
        if method == 'serverRequest/resolved':
            key = identity(params.get('requestId'))
            old = self.requests.get(key)
            if old and old['threadId'] == params.get('threadId'):
                self.requests.pop(key, None)
            return
        if method in ('thread/closed', 'thread/deleted'):
            for key, old in list(self.requests.items()):
                if old['threadId'] == params.get('threadId'):
                    self.requests.pop(key, None)
            return
        key = identity(message.get('id'))
        if not method or key is None or method in AUTOMATIC:
            return
        thread = params.get('threadId')
        if thread is not None and (not isinstance(thread, str) or len(thread) > 160):
            thread = None
        # Retain only a bounded fingerprint of the raw request, never approval
        # commands, auth URLs, tokens, secret question text, or file contents.
        fingerprint = hashlib.sha256(json.dumps(message, sort_keys=True).encode()).hexdigest()
        previous = self.requests.get(key)
        if previous and previous['fingerprint'] == fingerprint:
            return
        self.answered_ids.discard(key)
        if len(self.requests) >= MAX_REQUESTS and key not in self.requests:
            self.overflow = True
            return
        request = {'id': self.epoch + ':' + uuid.uuid4().hex, 'revision': uuid.uuid4().hex,
                   'kind': 'instructor', 'threadId': thread, 'nativeId': message['id'],
                   'fingerprint': fingerprint, 'status': 'pending',
                   'questions': [], 'message': 'Your helper needs an instructor. Open Codex together to continue.'}
        if method == QUESTION_METHOD:
            try:
                request['questions'] = public_questions(params)
                request.update(kind='question', message='Your helper has a question for your game!')
            except ValueError:
                pass
        self.requests[key] = request

    def downstream(self, message):
        if 'method' in message:
            params = message.get('params') or {}
            key = identity(message.get('id'))
            if (message['method'] in ('thread/read', 'thread/resume', 'thread/start', 'turn/start', 'turn/steer',
                                     'thread/turns/list', 'thread/items/list')
                    and key is not None and isinstance(params, dict)):
                if len(self.calls) >= 64:
                    self.calls.pop(next(iter(self.calls)))
                self.calls[key] = {'method': message['method'], 'threadId': params.get('threadId'),
                                   'answers': reply_ids(params.get('input')), 'turnId': params.get('turnId'),
                                   'turnVersion': self.turn_versions.get(params.get('threadId'), 0),
                                   'latestPage': params.get('cursor') is None and params.get('sortDirection') in (None, 'desc'),
                                   'ascending': params.get('sortDirection') in (None, 'asc')}
            return False
        key = identity(message.get('id'))
        request = self.requests.get(key)
        if request is None:
            return key in self.answered_ids
        if request['status'] in ('submitted', 'uncertain'):
            # The Workshop already used this exact native request. Suppress a
            # late response from its still-rendering Codex card; no duplicate.
            return True
        self.requests.pop(key, None)
        return False

    def duplicate_async_reply(self, message):
        if message.get('method') not in ('turn/start', 'turn/steer'):
            return False
        params = message.get('params') or {}
        thread = params.get('threadId')
        ids = reply_ids(params.get('input'))
        reserved = {question['id'] for request in self.requests.values()
                    if request['threadId'] == thread and request.get('transport') == 'async'
                    and request['status'] in ('submitted', 'uncertain') for question in request['questions']}
        return any((thread, key) in self.answered_questions or key in reserved for key in ids)

    def snapshot(self, thread):
        values = []
        used = 0
        omitted = False
        for request in self.requests.values():
            if request['threadId'] not in (None, thread) or request['status'] == 'submitted':
                continue
            value = {key: request[key] for key in ('id', 'revision', 'kind', 'questions', 'message')}
            if request['status'] == 'uncertain':
                value.update(kind='instructor', questions=[],
                             message='Your answer may have arrived. Ask your instructor to check Codex before answering again.')
            size = len(json.dumps(value).encode())
            if used + size > 32768:
                omitted = True
                continue
            used += size
            values.append(value)
        return {'ownerId': self.epoch, 'requests': values,
                'instructorRequired': self.overflow or omitted or any(value['kind'] == 'instructor' for value in values)}

    def instructor_needed(self, thread, activity):
        """A child question must never cover another chat's approval or error."""
        if activity.global_attention or activity.voice_errors or self.overflow or thread in self.hydrating:
            return True
        pending = [value for value in self.requests.values() if value['status'] != 'submitted'
                   and (value['threadId'] == thread or value.get('transport') != 'async')]
        if any(value['threadId'] != thread or value['kind'] != 'question' or value['status'] != 'pending'
               for value in pending):
            return True
        covered = any(value['threadId'] == thread and value['kind'] == 'question' for value in pending)
        for owner, state in activity.threads.items():
            if not state.get('attention'):
                continue
            flags = state.get('attentionFlags') or []
            if (owner == thread and covered and not state.get('systemError')
                    and flags and set(flags) <= {'waitingOnUserInput'}):
                continue
            return True
        return False

    def validate_answer(self, thread, body):
        if (not isinstance(body, dict) or set(body) != {'id', 'revision', 'answers'}
                or not isinstance(body['id'], str) or not isinstance(body['revision'], str)):
            raise ValueError('Refresh this question before answering.')
        receipt = self.receipts.get(body['id'])
        fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        if receipt:
            if receipt == (thread, fingerprint):
                return None, None, fingerprint
            raise ValueError('This question was already answered. Refresh the workshop.')
        request = next((item for item in self.requests.values() if item['id'] == body['id']), None)
        if (not request or request['revision'] != body['revision'] or request['threadId'] != thread
                or request['status'] != 'pending'):
            raise ValueError('That question changed or was answered in Codex. Refresh the workshop.')
        if request['kind'] != 'question':
            raise ValueError('This request needs an instructor in Codex.')
        answers = body['answers']
        if not isinstance(answers, dict) or set(answers) != {q['id'] for q in request['questions']}:
            raise ValueError('Answer each question before sending it to your helper.')
        validated = {}
        for question in request['questions']:
            answer = answers[question['id']]
            if (not isinstance(answer, dict) or set(answer) != {'answers'}
                    or not isinstance(answer['answers'], list) or len(answer['answers']) != 1):
                raise ValueError('Choose one answer, or write your own idea.')
            validated[question['id']] = {'answers': [text(answer['answers'][0], 2000)]}
        return request, validated, fingerprint

    def submitted(self, thread, request, fingerprint):
        request['status'] = 'submitted'
        if len(self.receipts) >= 64:
            self.receipts.pop(next(iter(self.receipts)))
        self.receipts[request['id']] = (thread, fingerprint)
        return {'submitted': True, 'alreadySubmitted': False}

    def answer(self, thread, body, write):
        request, validated, fingerprint = self.validate_answer(thread, body)
        if request is None:
            return {'submitted': True, 'alreadySubmitted': True}
        if request.get('transport') == 'async':
            raise ValueError('Use the connected game helper to answer this question.')
        # Reserve before writing. A disconnect can leave delivery uncertain, so
        # neither this button nor the native card may blindly send it again.
        request['status'] = 'uncertain'
        write((json.dumps({'id': request['nativeId'], 'result': {'answers': validated}}) + '\n').encode())
        if len(self.answered_ids) >= 64:
            self.answered_ids.pop()
        self.answered_ids.add(identity(request['nativeId']))
        return self.submitted(thread, request, fingerprint)


def selected_progress():
    from missions import Progress
    progress = Progress()
    thread = progress.read().get('threadId')
    progress.assert_current()
    return progress, thread


def pending():
    import voice_handoff as voice
    progress, thread = selected_progress()
    result = {'available': False, 'threadId': thread, 'requests': [], 'instructorRequired': False}
    if not thread:
        return result
    deadline = time.monotonic() + 1.5
    for path in voice.relay_paths():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            value = voice.exchange(path, {'action': 'questions', 'threadId': thread}, timeout=min(.35, remaining))
            result['instructorRequired'] |= value.get('instructorRequired') is True
            if value.get('available') is not True:
                continue
            result['available'] = True
            result['requests'].extend(value['requests'])
        except (OSError, ValueError, KeyError, TypeError):
            continue
    progress.assert_current()
    return result


def answer(body):
    import voice_handoff as voice
    if (not isinstance(body, dict) or set(body) != {'id', 'revision', 'answers'}
            or not isinstance(body['id'], str) or len(body['id']) != 65):
        raise ValueError('Refresh this question before answering.')
    progress, thread = selected_progress()
    if not thread:
        raise ValueError('Open your saved game before answering.')
    owner = body['id'].split(':', 1)[0]
    for path in voice.relay_paths():
        try:
            value = voice.exchange(path, {'action': 'questions', 'threadId': thread}, timeout=.35)
        except (OSError, ValueError):
            continue
        if value.get('ownerId') != owner or value.get('available') is not True:
            continue
        progress.assert_current()
        # One owner, one write; never fall through to another relay on failure.
        return voice.exchange(path, {'action': 'answer-question', 'threadId': thread, 'answer': body}, timeout=8)
    raise ValueError('That question is no longer connected. Refresh, or ask your instructor to open Codex.')
