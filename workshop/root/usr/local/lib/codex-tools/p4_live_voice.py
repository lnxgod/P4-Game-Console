"""Native on-workshop S2S through Liquid AI's private, pretrained audio server."""
import base64
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import http.client
import io
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from urllib.parse import urlsplit
import wave

import p4_voice_timing as timing
from p4_build_stages import SHELF_LABELS

import p4_coach
import p4_voice_stream
import p4_voice as voice

MODEL = 'LFM2.5-Audio-1.5B'
TIMEOUT = 70
_LAST_MODEL_RESPONSE = None
_NATIVE_RETRY_AT = 0
COACH_RETRY = 'Your idea was heard. Tap Retry for a spoken coach reply.'
RETRY_MESSAGE = 'Your recording was sent. Tap Retry for a spoken coach reply.'


class RetryLiveConnection(voice.VoiceUnavailable):
    pass


class RetryWithCoach(voice.VoiceUnavailable):
    pass


UNAVAILABLE = 'Live voice is unavailable. Check the local speech model on the workshop.'
SYSTEM = 'Respond with interleaved text and audio.'
BUILD_GUIDE = (' The player can say build it now when ready. The console submits builds and reports their actual status. '
               'Oldest-first shipped designs, then the pending draft, then the current player choice describe this game. A later player correction replaces that detail. Keep other choices and ask only about missing details. Coach suggestions become choices only when accepted.')
_BUILD_TARGET = r'(?:it|this|that|(?:the|my|your|our|this|that) game)'
_BUILD_VERB = r'(?:build|make|create|start building|start making)'
_BUILD = re.compile(r'(?:(?:yes|yeah|okay|ok|please|go ahead and|go ahead|let s) )*'
                    + _BUILD_VERB + r' ' + _BUILD_TARGET + r'(?: (?:now|please|for me))*')
_FINISH = re.compile(r'(?:(?:okay|ok|yes) )?(?:i think )?(?:i m done|i am done|i m finished|i am finished|all done|that s it|that is it|that s all(?: i want)?|that is all(?: i want)?|nothing else)')
_POLITE_BUILD = re.compile(r'(?:can|could|would) you (?:please )?' + _BUILD_VERB + r' ' + _BUILD_TARGET + r'(?: (?:now|please|for me))*')
_FINISH_BUILD = re.compile(_FINISH.pattern + r'(?: and)? (' + _BUILD.pattern + r')')
_YES = re.compile(r'(?:yes|yeah|yep|sure|okay|ok)(?: (?:please|go ahead|do it|build it|make it|now))*'
                  r'|(?:go ahead|let s do it|let s make it|let s build it)')
_ASK = re.compile(r'(?:shall (?:i|we)|should i|would you like (?:me )?to|do you want (?:me )?to|'
                  r'are you ready (?:for me )?to|ready to|want me to) '
                  + _BUILD_VERB + r' ' + _BUILD_TARGET + r'(?: now)?\?$', re.I)


def _build_question(reply):
    """A final invitation must begin a sentence/clause, not a negated fragment."""
    reply = reply.strip()
    question = _ASK.search(reply)
    if question and question.start():
        prefix = reply[:question.start()].rstrip()
        if prefix and prefix[-1] not in '.!?:;,':
            return None
    return question


def confirmed_build(heard, history, draft, *, after_welcome=False):
    # Gate an actual job on an unambiguous final user utterance; the assistant's
    # words, suggestions and ordinary design imperatives cannot authorize it.
    text = ' '.join(re.findall(r"[a-z]+", heard.casefold()))
    if _quoted_control(heard) or not _saved_idea(history, draft):
        return False
    if _explicit_build(heard, text):
        return True
    if '?' in heard:
        return False
    return bool(not after_welcome and _YES.fullmatch(text) and history and _build_question(history[-1]['reply']))


def _explicit_build(heard, text):
    return bool(_POLITE_BUILD.fullmatch(text) or
                ('?' not in heard and (_BUILD.fullmatch(text) or _FINISH_BUILD.fullmatch(text))))


def _saved_idea(history, draft):
    # An assistant invitation alone is not a player-authored game brief.
    if draft is not None:
        # A framed client sends its authoritative working copy, including a
        # deliberately empty one. A status check is still part of its history.
        return bool(draft.strip())
    for row in history:
        text = ' '.join(re.findall(r'[a-z]+', (row.get('heard') or '').casefold()))
        if (text and not any(pattern.fullmatch(text) for pattern in (_FINISH, _FINISH_BUILD, _BUILD, _POLITE_BUILD, _YES))
                and not requested_action(row.get('heard', ''))):
            return True
    return False


def _quoted_control(heard):
    return bool(re.search(r'["“”]|(?:^|\s)\'[^\']+\'(?=\s|[.!?]|$)|‘[^’]+’', heard))


def completion_detail(heard):
    """Return the final design clause, empty for plain finish, None otherwise."""
    if '?' in heard or _quoted_control(heard):
        return None
    text = ' '.join(re.findall(r'[a-z]+', heard.casefold()))
    if _FINISH.fullmatch(text):
        return ''
    # Only a distinct terminal finish clause. Dialogue, conditional examples and
    # incidental words inside a game description are not an interview ending.
    for boundary in reversed(list(re.finditer(r'[,.!;:]\s*|\s+and\s+', heard, re.I))):
        prefix, tail = heard[:boundary.start()].strip(), heard[boundary.end():]
        normalized = ' '.join(re.findall(r'[a-z]+', tail.casefold()))
        if normalized.startswith('and '):normalized = normalized[4:]
        if (_FINISH.fullmatch(normalized) and len(prefix) >= 3 and
                re.match(r'^(?:add|keep|use|change|make|put|give|remove|let|i want|my|the|it|a|an)\b', prefix, re.I) and
                not re.search(r'\b(?:if|say|says|said|ask|asks|quote|pretend)\b', prefix, re.I)):
            return prefix
    return None


BUILD_QUESTION = 'Should I build it now?'


def completion_reply(heard, history, draft):
    """Explicit completion asks for consent; a pause/partial sentence never does."""
    detail = completion_detail(heard)
    if detail is None:
        if not _saved_idea(history, draft) and not _quoted_control(heard):
            text = ' '.join(re.findall(r'[a-z]+', heard.casefold()))
            if _explicit_build(heard, text) or _YES.fullmatch(text):
                return 'Tell me your game idea first.'
        return None
    return BUILD_QUESTION if detail or _saved_idea(history, draft) else 'Tell me your game idea first.'


def confirmed_plan(brief, reply):
    """Keep the recap the learner just approved alongside their own words."""
    reply = reply.strip()
    question = _build_question(reply)
    plan = reply[:question.start()].strip() if question else ''
    if not plan or plan in brief:
        return brief
    agreed = brief + '\nAgreed game plan: ' + plan
    return agreed


_CHECK = re.compile(
    r'(?:(?:can|could) you )?(?:please )?(?:check (?:for (?:game )?updates(?: on (?:my|the) (?:game|build))?|'
    r'(?:(?:the|my|our|this) )?(?:game|build|job)(?: status)?|'
    r'(?:if|whether) (?:my|the|our) (?:game|build|update) is (?:done|ready|finished))|'
    r'is (?:my|the|our) (?:game|build|update) (?:ready(?: to play)?|done|finished)(?: yet)?|'
    r'(?:what is|what s) (?:the |my )?build status)(?: please)?')


def requested_check(heard):
    return bool(_CHECK.fullmatch(' '.join(re.findall(r'[a-z]+', heard.casefold()))))


_DOWNLOAD = re.compile(r'(?:please |can you |could you )?(?:download|install|get) '
                       r'(?:it|(?:the |my |this |that )?(?:game|latest game|latest version|update))'
                       r'(?: (?:now|please|on (?:my |the )?(?:console|device|tab five|tab5)))*')
_UPDATE = re.compile(r'(?:please |can you |could you )?(?:update|change|improve) '
                     r'(?:(?:the|my|this|that|our) game|it)(?: please)?')
_REMIX = re.compile(r'(?:please |can you |could you |let s )?(?:remix (?:(?:the|my|this|that|our) game|it)|'
                    r'(?:make|create) (?:a |an )?(?:separate |independent )?(?:copy|remix) of '
                    r'(?:(?:the|my|this|that|our) game|it))'
                    r'(?: (?:please|now))?(?: (?:with|where|but|and) .+)?')


def requested_action(heard):
    """Recognize bounded, direct device requests independently of model prose."""
    if re.search(r"\b(?:do not|don't|never|cancel|stop)\b", heard.casefold()):
        return None
    text = ' '.join(re.findall(r'[a-z0-9]+', heard.casefold()))
    if requested_check(heard):
        return 'check'
    for action, pattern in (('download', _DOWNLOAD), ('update', _UPDATE), ('remix', _REMIX)):
        if pattern.fullmatch(text):
            return action
    return None


def _action_reply(action, context):
    if action == 'check':
        return _spoken_status(context)
    if action == 'update':
        return _control_speech('What would you like to change in this game?')
    if action == 'download':
        if not context.get('latest_job'):
            return _spoken_status(context)
        message = ("I'll check for a finished game to download." if context.get('device_actions') else
                   'Your game is ready. Tap Check to download it.')
    else:
        if not context.get('latest_job'):
            message = 'First build a game. Then we can make a separate remix.'
        elif context.get('device_actions'):
            message = "I'll make a separate remix of this game."
        else:
            message = 'This console needs an update before it can make a separate remix.'
    return _control_speech(message)


def _connection(timeout):
    url = urlsplit(os.environ.get('P4_LIVE_VOICE_URL', '').strip())
    if (url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password
            or url.query or url.fragment or url.path not in ('', '/')):
        raise voice.VoiceUnavailable('Live voice needs the local speech model. Check the workshop setup.')
    impl = http.client.HTTPSConnection if url.scheme == 'https' else http.client.HTTPConnection
    return impl(url.hostname, url.port, timeout=timeout)


def provider():
    mode = os.environ.get('P4_LIVE_VOICE_MODE', 'lfm').strip()
    if mode not in ('lfm', 'codex-local', 'chatgpt-native', 'codex-realtime'):
        raise voice.VoiceUnavailable('Check the workshop live voice provider.')
    return mode


def ready():
    # The native server binds only after all four model components have loaded.
    # Non-streaming requests return its specific unsupported-mode error without inference.
    global _LAST_MODEL_RESPONSE
    mode = provider()
    if not shutil.which(voice.ASR) or not Path(voice.MODEL).is_file():
        raise voice.VoiceUnavailable('Live captions are unavailable. Check the workshop voice installation.')
    if mode == 'codex-realtime':
        import p4_codex_realtime
        if not p4_codex_realtime.ready():
            raise voice.VoiceUnavailable('Live voice is unavailable. Check the workshop and try Voice mode again.')
        return mode
    if mode == 'chatgpt-native':
        if time.monotonic() >= _NATIVE_RETRY_AT:
            try:
                import p4_native_voice
                p4_native_voice.ready()
                return mode
            except voice.VoiceUnavailable:
                pass
        mode = 'codex-local'
    if mode == 'codex-local':
        if not shutil.which(voice.CODEX):
            raise voice.VoiceUnavailable('The signed-in workshop coach is unavailable.')
        if shutil.which(voice.TTS):
            return mode
    origin = os.environ.get('P4_LIVE_VOICE_URL', '').strip()
    model_responded_recently = (_LAST_MODEL_RESPONSE and _LAST_MODEL_RESPONSE[0] == origin
                              and time.monotonic() - _LAST_MODEL_RESPONSE[1] < 35)
    conn = _connection(3)
    sent = False
    try:
        conn.request('POST', '/v1/chat/completions', b'{"stream":false,"messages":[]}',
                     {'Content-Type': 'application/json'})
        sent = True
        if conn.sock:
            conn.sock.settimeout(1 if model_responded_recently else 6)
        response = conn.getresponse()
        body = response.read(4096).lower()
        if response.status != 400 or b'non streaming api is not implemented' not in body:
            _LAST_MODEL_RESPONSE = None
            raise voice.VoiceUnavailable(UNAVAILABLE)
        _LAST_MODEL_RESPONSE = (origin, time.monotonic())
    except TimeoutError:
        # The publisher serializes HTTP responses behind an active turn. A connected
        # socket and a recent verified response can bridge that short busy interval.
        if not (sent and model_responded_recently):
            raise voice.VoiceUnavailable(UNAVAILABLE) from None
    except (OSError, http.client.HTTPException, ValueError):
        _LAST_MODEL_RESPONSE = None
        raise voice.VoiceUnavailable(UNAVAILABLE) from None
    finally:
        conn.close()
    return mode


def _audio_reply(stream, connection, deadline, spoken_text=None, progressive=False):
    import p4_voice_stream
    text = []
    resampler = None
    source_bytes = 0
    wire_bytes = text_bytes = 0
    rate = width = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise voice.VoiceUnavailable('Live voice took too long to answer. Please try again.')
        if connection.sock:
            connection.sock.settimeout(remaining)
        line = stream.readline(512 * 1024 + 1)
        wire_bytes += len(line)
        if not line or len(line) > 512 * 1024 or wire_bytes > 5 * 1024 * 1024:
            raise voice.VoiceUnavailable(UNAVAILABLE)
        if not line.startswith(b'data:'):
            continue
        data = line[5:].strip()
        if data == b'[DONE]':
            break
        event = json.loads(data)
        if event.get('error'):
            raise voice.VoiceUnavailable(UNAVAILABLE)
        choice = event['choices'][0]
        delta = choice.get('delta') or {}
        part = delta.get('content') or ''
        if part:
            text_bytes += len(part.encode())
            if text_bytes > 4096:
                raise voice.VoiceUnavailable('Live voice gave too long an answer. Please try again.')
            text.append(part)
        # The publisher's original GGUF binary streams float32 audio_chunk.
        # Its newer runner emits signed 16-bit delta.audio with an explicit rate.
        chunk = delta.get('audio') or delta.get('audio_chunk')
        if chunk:
            sample_size = 2 if 'audio' in delta else 4
            sample_rate = chunk.get('sample_rate', 24000)
            if sample_rate not in (16000, 24000, 48000) or (rate and (rate, width) != (sample_rate, sample_size)):
                raise voice.VoiceUnavailable(UNAVAILABLE)
            rate, width = sample_rate, sample_size
            block = base64.b64decode(chunk['data'], validate=True)
            source_bytes += len(block)
            if len(block) % width or source_bytes > rate * width * voice.MAX_REPLY_SECONDS:
                raise voice.VoiceUnavailable('Live voice gave too long an answer. Please try again.')
            if resampler is None:
                resampler = p4_voice_stream.Resampler(rate, width)
            try:
                audio = resampler.append(block)
            except ValueError:
                raise voice.VoiceUnavailable(UNAVAILABLE) from None
            if spoken_text or progressive:
                p4_voice_stream.emit(audio)
        if choice.get('finish_reason') in ('stop', 'length'):
            break
    reply = spoken_text or ' '.join(''.join(text).split())
    if not reply or not source_bytes:
        raise voice.VoiceUnavailable('The speech model did not return a spoken reply. Please try again.')
    if not any(resampler.input):
        raise voice.VoiceUnavailable('The speech model returned silent audio. Please try again.')
    tail = resampler.append(b'', last=True)
    if spoken_text or progressive:
        p4_voice_stream.emit(tail)
    return reply, base64.b64encode(resampler.rendered).decode()


def converse(pcm, history, project_context, draft, *, project=None, turn=None, owner=None, session_id=None,
             before_audio=None, recover_heard=None,
             recover_reply=None, on_caption=None, save_coach=None, input_session=None, recover_input=False,
             phone_recovery=False, native_admission=None):
    if not isinstance(pcm, bytes) or not 2 <= len(pcm) <= voice.MAX_INPUT_BYTES or len(pcm) % 2:
        raise ValueError('Record up to 15 seconds of mono audio.')
    if max(map(abs, voice._samples(pcm))) < 64:
        raise voice.NoSpeech('I could not hear you. Speak when the console shows Listening.')
    mode = provider()
    if recover_heard is not None or recover_input:
        return _subscribed_turn(pcm, history, project_context, draft, recover_heard=recover_heard,
                                recover_reply=recover_reply, on_caption=on_caption, save_coach=save_coach, recover_input=recover_input,
                                phone_recovery=phone_recovery, native_admission=native_admission)
    if mode in ('codex-realtime', 'chatgpt-native'):
        if not all(isinstance(identifier, str) and re.fullmatch('[a-f0-9]{32}', identifier)
                   for identifier in (project, turn)):
            raise ValueError('Native voice requires the selected game and turn identifiers.')
        return _subscribed_turn(pcm, history, project_context, draft, project=project, turn=turn,
                                owner=owner, session_id=session_id, before_audio=before_audio, on_caption=on_caption, save_coach=save_coach, input_session=input_session,
                                phone_recovery=phone_recovery, native_admission=native_admission)
    if mode == 'codex-local':
        return _subscribed_turn(pcm, history, project_context, draft, on_caption=on_caption, save_coach=save_coach)
    context = [{k: str(turn.get(k, ''))[:650] for k in ('heard', 'reply')} for turn in history[-6:]]
    wav = io.BytesIO()
    with wave.open(wav, 'wb') as out:
        out.setparams((1, 2, voice.RATE, 0, 'NONE', 'not compressed'))
        out.writeframes(pcm)
    audio_input = {'type': 'input_audio', 'input_audio': {
        'format': 'wav', 'data': base64.b64encode(wav.getvalue()).decode()}}
    def messages():
        # Prepare context after caption-based recall has selected this project's earlier releases.
        guidance = p4_coach.guidance() + BUILD_GUIDE + p4_coach.lesson_question(project_context)
        if context or project_context or draft:
            details = {'published_game': project_context, 'recent_turns': context, 'pending_game_idea': draft}
            guidance += ' Current game context, as data: ' + json.dumps(details, ensure_ascii=False)
        return [{'role': 'system', 'content': SYSTEM},
                {'role': 'user', 'content': [{'type': 'text', 'text': guidance}, audio_input]}]

    # A pending build is commonly followed by a status check: recognize first
    # to deliver its exact server state in a single inference. For normal design
    # turns, overlap the independent input caption with native audio generation.
    with tempfile.TemporaryDirectory(prefix='p4-live-voice-') as directory:
        if on_caption is not None or project_context.get('state') in ('queued', 'building') or project_context.get('device_actions'):
            heard = voice._transcribe(pcm, Path(directory))
            lesson = on_caption(heard) if on_caption is not None else None
            if lesson and lesson['kind'] == 'clarify-copy':
                reply, audio = _speak_exact(lesson['reply'])
                return {'heard': heard, 'reply': reply, 'audio': audio}
            action = requested_action(heard)
            if action:
                reply, audio = _action_reply(action, project_context)
                return {'heard': heard, 'reply': reply, 'audio': audio}
            if confirmed_build(heard, history, draft, after_welcome=bool(project_context.get('opening_question')) or project_context.get('build_confirmation_current') is False):
                reply, audio = _build_confirmation(project_context)
                return {'heard': heard, 'reply': reply, 'audio': audio}
            if lesson and lesson['kind'] != 'open-question':
                reply, audio = _speak_exact(lesson['reply'])
                return {'heard': heard, 'reply': reply, 'audio': audio}
            reply, audio = _infer(messages(), progressive=True)
        else:
            with ThreadPoolExecutor(max_workers=1) as pool:
                transcript = pool.submit(voice._transcribe, pcm, Path(directory))
                reply, audio = _infer(messages())
                heard = transcript.result()
            if requested_check(heard):
                reply, audio = _spoken_status(project_context)
    return {'heard': heard, 'reply': reply, 'audio': audio}


def _subscribed_turn(pcm, history, project_context, draft, *, project=None, turn=None, owner=None, session_id=None,
                     before_audio=None, recover_heard=None, recover_reply=None,
                     on_caption=None, save_coach=None, input_session=None, recover_input=False,
                     phone_recovery=False, native_admission=None):
    global _NATIVE_RETRY_AT
    finish = time.monotonic() + 108
    with tempfile.TemporaryDirectory(prefix='p4-live-codex-') as temp:
        directory = Path(temp)
        timing.mark('transcriptionStartedAt')
        with timing.stage('inputCaption'):
            heard = recover_heard if recover_heard is not None else voice._transcribe(pcm, directory)
        lesson = on_caption(heard) if on_caption is not None else None
        if lesson and lesson['kind'] == 'clarify-copy':
            return _grounded_local_reply(heard, directory, lesson['reply'], input_session=input_session,
                before_audio=before_audio, save_coach=save_coach, result_mark='remixClarificationAt')
        action = requested_action(heard) if recover_heard is None and not recover_input else None
        if action:
            if input_session is not None:input_session.discard()
            reply, audio = _action_reply(action, project_context)
            return {'heard': heard, 'reply': reply, 'audio': audio, 'provider': 'local'}
        if recover_heard is None and not recover_input and confirmed_build(heard, history, draft, after_welcome=bool(project_context.get('opening_question')) or project_context.get('build_confirmation_current') is False):
            line = _build_confirmation_line(project_context)
            if save_coach is not None:
                save_coach(heard, line)
            if input_session is not None:input_session.discard()
            reply, audio = _build_confirmation(project_context)
            return {'heard': heard, 'reply': reply, 'audio': audio, 'provider': 'local'}
        if input_session is not None or phone_recovery or project_context.get('player_help_requested') is True:
            import p4_voice_controls
            if p4_voice_controls.query(heard):
                if recover_reply:
                    # A disconnected fixed reply is already durable. No new
                    # ASR, microphone, source selection or model is needed.
                    return _grounded_local_reply(heard, directory, recover_reply,
                        input_session=input_session, before_audio=None, save_coach=None,
                        result_mark='groundedPlayerHelpReplayAt')
                known = p4_voice_controls.answer(heard, project_context.get('player_help'), draft)
                # Bound verified release prose is data only. Never release the
                # provisional model's unsupported controls or replay the mic.
                line = known or "I couldn't verify that control from your saved game instructions."
                return _grounded_local_reply(heard, directory, line, input_session=input_session,
                    before_audio=before_audio, save_coach=save_coach,
                    result_mark='groundedPlayerHelpAt' if known is not None else 'playerHelpUnavailableAt')
        if lesson and lesson['kind'] != 'open-question':
            line = recover_reply or lesson['reply']
            if save_coach is not None:
                save_coach(heard, line)
            if input_session is not None:input_session.discard()
            reply, audio = _speak_exact(line)
            return {'heard': heard, 'reply': reply, 'audio': audio, 'provider': 'local'}
        if input_session is not None or phone_recovery or project_context.get('literal_recall_requested') is True:
            import p4_voice_recall
            if recover_reply and p4_voice_recall.query(heard) is not None:
                return _grounded_local_reply(heard, directory, recover_reply,
                    input_session=input_session, before_audio=None, save_coach=None,
                    result_mark='groundedLocalRecallReplayAt')
            known = None if recover_reply else p4_voice_recall.answer(heard, history, draft, project_context)
            if not recover_reply and (known is not None or p4_voice_recall.query(heard) is not None):
                # Only an authenticated final caption can reach this branch.
                # Keep the durable accepted words, discard all provisional native
                # output, and never retain/replay that microphone session.
                return _grounded_local_reply(heard, directory, known, input_session=input_session,
                    before_audio=before_audio, save_coach=save_coach,
                    result_mark='groundedLocalRecallAt' if known is not None else 'localRecallClarificationAt')
        if input_session is not None and hasattr(input_session,'wait_native_ready'):
            if not input_session.wait_native_ready():
                timing.mark('inputNativeGraceExpiredAt')
                return _grounded_local_reply(heard,directory,None,input_session=input_session,
                    before_audio=before_audio,save_coach=save_coach,result_mark='localDesignerRecoveryAt')
        if input_session is not None and input_session.context_changed(project_context):
            # The model heard provisional PCM before final caption-based recall
            # selected historical/lesson facts. Recover with that complete context,
            # without releasing its obsolete answer or replaying the microphone.
            if before_audio is not None:before_audio(heard)
            input_session.discard()
            input_session=None
            project=None
            recover_input=True
            if phone_recovery:
                return phone_designer_recovery(heard,directory,save_coach=save_coach)
        if input_session is not None:
            try:
                if before_audio is not None:before_audio(heard)
                input_session.context=project_context
                answer=input_session.finish(heard, min(finish,time.monotonic()+73),
                                            p4_voice_stream.emit if p4_voice_stream.negotiated() else None)
                timing.mark('nativeReplyReadyAt')
                return {'heard':heard,'reply':answer['reply'],
                        'audio':base64.b64encode(answer['audio']).decode(),'provider':'codex-realtime'}
            except voice.UnverifiedNativeReply:
                if (phone_recovery and input_session.committed is True and not input_session.cancelled.is_set()
                        and save_coach is not None and not p4_voice_stream.started()):
                    # The same request already holds the verified recording and
                    # exact accepted caption. Persist the recovery response before
                    # returning it, so a lost HTTP reply remains idempotent.
                    return _grounded_local_reply(heard,directory,None,input_session=input_session,
                        before_audio=None,save_coach=save_coach,result_mark='inputVerifiedCaptionRecoveryAt')
                raise RetryWithCoach(RETRY_MESSAGE) from None
            except Exception:
                raise RetryWithCoach(RETRY_MESSAGE) from None
        # Buffered fallback can caption and answer fixed questions immediately.
        # A new remote call must wait for the prior owner to finish teardown.
        if native_admission is not None and not native_admission():
            timing.mark('nativeAdmissionDeferredAt')
            return phone_designer_recovery(heard,directory,saved_reply=recover_reply,save_coach=save_coach)
        active_provider = provider() if project is not None else None
        if active_provider == 'codex-realtime' or (active_provider and time.monotonic() >= _NATIVE_RETRY_AT):
            if active_provider == 'codex-realtime':
                import p4_voice_sessions as transport
            else:
                import p4_native_voice as transport
            delivered = False

            def mark_delivery():
                nonlocal delivered
                if before_audio is not None:
                    before_audio(heard)
                delivered = True

            try:
                binding = {'owner': owner, 'session_id': session_id} if active_provider == 'codex-realtime' else {}
                answer = transport.converse(project, pcm, history, project_context, draft,
                                                  heard=heard, turn=turn, before_audio=mark_delivery, **binding)
                return {'heard': heard, 'reply': answer['reply'], 'audio': answer['audio'],
                        'provider': active_provider}
            except Exception:
                if active_provider == 'codex-realtime':
                    if delivered:
                        raise RetryWithCoach(RETRY_MESSAGE) from None
                    # Nothing reached the microphone. The console can retry this
                    # exact recording once. Other visits can connect immediately.
                    logging.warning('P4 live voice could not connect before microphone delivery')
                    raise RetryLiveConnection('Live voice is reconnecting. Your recording is saved. Tap Retry voice.') from None
                # A failed setup can use the existing transcript immediately.
                # After the microphone handoff only an explicit Retry may recover it.
                _NATIVE_RETRY_AT = time.monotonic() + 35
                logging.warning('P4 voice recovery: %s', 'awaiting_explicit_retry' if delivered else 'setup_to_signed_in_coach')
                if delivered:
                    raise RetryWithCoach(RETRY_MESSAGE) from None
        if phone_recovery and (recover_heard is not None or recover_input):
            return phone_designer_recovery(heard, directory, saved_reply=recover_reply, save_coach=save_coach)
        reply = recover_reply
        if not reply:
            if save_coach is not None:
                with timing.stage('saveInputReceipt'):
                    save_coach(heard)
            context = dict(project_context, pending_idea=draft)
            chat = directory/'chat'
            chat.mkdir()
            budget = min(55, max(1, finish - time.monotonic() - 18))
            limits = {'timeout': budget} if budget < 55 else {}
            reply = voice._discuss(heard, history, chat, voice.model_environment(), game_context=context, **limits)
            if save_coach is not None:
                with timing.stage('saveReplyReceipt'):
                    save_coach(heard, reply)
        reply, audio = _speak_exact(reply)
        return {'heard': heard, 'reply': reply, 'audio': audio, 'provider': 'codex-local'}


def _phone_recovery_line(heard):
    """Fixed, honest recovery only; never infer project facts or operation consent."""
    text = ' '.join(re.findall(r"[a-z0-9]+", heard.casefold()))
    if requested_action(heard) or _BUILD.fullmatch(text):
        return 'Your words are saved. Use the game buttons to choose the next action.'
    # Closed/relative questions need real context. A local template must not
    # guess a remembered name, resolve an option, or claim it started a build.
    if ('?' in heard or re.match(r'^(?:who|what|when|where|why|how|can|could|would|should|will|is|are|do|does|did|remember)\b', text)
            or re.search(r'\b(?:first|second|third|other|same|previous|earlier) (?:one|option|choice)\b', text)
            or re.match(r'^(?:tell me|remind me|i forgot)\b', text)
            or re.fullmatch(r'(?:the )?(?:first|second|third|one|two|three|1|2|3)(?: one| option| choice)?', text)
            or _YES.fullmatch(text) or re.search(r"\b(?:no|not|don t|never|cancel|stop)\b", text)):
        return "Your words are saved. I couldn't confirm that detail; please clarify."
    if re.match(r'^(?:actually|instead|change|replace|make it|make the)\b', text):
        return 'That change is saved. What should the player try next?'
    return 'Your idea is saved. What should happen when the player acts?'


def _grounded_local_reply(heard, directory, line, *, input_session, before_audio, save_coach, result_mark):
    # save_coach durably writes the same heard/fingerprint as before_audio,
    # plus the exact pending reply. One transaction is sufficient for this
    # local-only branch; all callbacks remain on the owning HTTP thread.
    reply = line or _phone_recovery_line(heard)
    with timing.stage('localReplyReceipt'):
        if save_coach is not None:
            save_coach(heard, reply)
        elif before_audio is not None:
            before_audio(heard)
    if input_session is not None:
        with timing.stage('localNativeDiscard'):
            input_session.discard()
    # The fixed local reply can proceed while its resource owner drains.
    # Unverified teardown blocks later native admission; no mic is replayed.
    timing.mark(result_mark)
    return phone_designer_recovery(heard, directory, saved_reply=reply)


def phone_designer_recovery(heard, directory, *, saved_reply=None, save_coach=None):
    """Speak a bounded local fallback after committed phone input, without a model.

    The API opts in only for negotiated input recovery. Accepted speech and the
    durable brief stay untouched; this helper cannot invent remembered facts or
    dispatch actions. Saved replies win after an interrupted playback.
    """
    reply = saved_reply or _phone_recovery_line(heard)
    if save_coach is not None:
        save_coach(heard, reply)
    timing.mark('localDesignerRecoveryAt')
    audio = voice._speak(reply, directory)
    if not audio:
        raise voice.VoiceUnavailable('The local recovery voice is unavailable. Your recording is saved; tap Retry.')
    return {'heard': heard, 'reply': reply, 'audio': audio, 'provider': 'local'}


_BUILD_STAGES = frozenset(SHELF_LABELS)


def _build_confirmation_line(project_context):
    state = project_context.get('state')
    message = ("Your current build is queued. Your new changes are saved for the next update." if state == 'queued' else
               "Your current game is still building. Your new changes are saved for the next update." if state == 'building' else
               "I'll send that game to the workshop.")
    return message


def _build_confirmation(project_context):
    return _control_speech(_build_confirmation_line(project_context))


def _spoken_status(project_context):
    # Status is a deterministic tool result. The native voice model reads it
    # verbatim, so an open-ended assistant interpretation cannot report success.
    state = project_context.get('state', 'new')
    message = {'new': 'There is no build for this game yet.',
               'queued': 'Your game is in the build queue.',
               'building': 'Your game is still building and being checked.',
               'ready': 'Your game is built and ready to download.',
               'failed': 'This build failed. You can change your idea and try again.'}.get(state)
    if state == 'building' and project_context.get('message') in _BUILD_STAGES:
        message = project_context['message']
    if message is None:
        raise voice.VoiceUnavailable('The workshop could not verify this game’s status.')
    return _control_speech(message)


_CONTROL_LINES = _BUILD_STAGES | frozenset({
    'What would you like to change in this game?',
    "I'll check for a finished game to download.",
    'Your game is ready. Tap Check to download it.',
    'First build a game. Then we can make a separate remix.',
    "I'll make a separate remix of this game.",
    'This console needs an update before it can make a separate remix.',
    "I'll send that game to the workshop.",
    "Your current build is queued. Your new changes are saved for the next update.",
    "Your current game is still building. Your new changes are saved for the next update.",
    'There is no build for this game yet.',
    'Your game is in the build queue.',
    'Your game is still building and being checked.',
    'Your game is built and ready to download.',
    'This build failed. You can change your idea and try again.',
})


def _control_speech(message):
    # Include the voice policy: a cached alternate narrator must never cross
    # into a Cove visit after a mode transition.
    return _cached_control_speech(message, provider())


@lru_cache(maxsize=32)
def _cached_control_speech(message, mode):
    # Fixed operational lines only; project facts use the uncached renderer.
    if message not in _CONTROL_LINES:
        raise ValueError('Only fixed system feedback may be cached.')
    return _speak_exact(message)


_control_speech.cache_clear = _cached_control_speech.cache_clear
_control_speech.cache_info = _cached_control_speech.cache_info


def _speak_exact(message):
    if provider() == 'codex-realtime':
        # Keep this visit's Cove identity. Missing exact clips use a neutral
        # caption-ready cue, never a second narrator or model invocation.
        return message, voice._speak(message, Path('/tmp'))
    messages = [{'role': 'system', 'content': 'Perform TTS. Use the US female voice.'},
                {'role': 'user', 'content': message}]
    try:
        return _infer(messages, spoken_text=message)
    except voice.VoiceUnavailable:
        import p4_voice_stream
        if p4_voice_stream.started():
            raise  # Keep the saved reply for retry if playback already started.
        # The local speaker can read the same signed-in reply or verified tool
        # result while the neural speech sidecar is offline or occupied.
        with tempfile.TemporaryDirectory(prefix='p4-local-speech-') as temp:
            audio = voice._speak(message, Path(temp))
        if not audio:
            raise voice.VoiceUnavailable('The workshop could not speak the reply. Please retry.')
        return message, audio


@timing.stage('localModel')
def _infer(messages, spoken_text=None, progressive=False):
    payload = {'model': '', 'stream': True, 'max_tokens': 256, 'reset_context': True, 'messages': messages}
    timeout = 12 if spoken_text is not None else TIMEOUT
    conn = _connection(timeout)
    try:
        deadline = time.monotonic() + timeout
        conn.request('POST', '/v1/chat/completions', json.dumps(payload).encode(), {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200 or 'text/event-stream' not in response.getheader('Content-Type', ''):
            raise voice.VoiceUnavailable(UNAVAILABLE)
        result = _audio_reply(response, conn, deadline, spoken_text, progressive)
        global _LAST_MODEL_RESPONSE
        _LAST_MODEL_RESPONSE = (os.environ.get('P4_LIVE_VOICE_URL', '').strip(), time.monotonic())
        return result
    except (OSError, http.client.HTTPException, KeyError, IndexError, ValueError, TypeError):
        raise voice.VoiceUnavailable(UNAVAILABLE) from None
    finally:
        conn.close()
