"""Shared Game Changers voice interview and recorded openings."""
import base64
import json
import os
import re
from pathlib import Path
import wave


# Adapted for the handheld from quick-build-prompt.txt and the platform's
# game_creation conversation agent and voiceInterview.ts.
PLATFORM_GUIDE = (
    "The game will run on this Tab5. The workshop handles the code. Ask about the child's imagined play, "
    "never what device, engine, language or tools they use. Use words a six-year-old can answer. "
    "Ask 'Where are we racing?' or 'What makes yours special?' in the child's own setting. "
    "Say 'How do you win?' if winning matters. Skip terms like 'win condition'. "
)
THEME_INTERVIEW = (
    "For a new game, a genre alone opens the conversation. Picture one moment the child would play: "
    "who or what they control, where they are, what they do, and the challenge or discovery that makes it fun. "
    "Use their answers and saved choices. Ask about the most interesting missing part, one question per turn. "
    "Connect the theme to play. For a moon bakery, for example, ask what floating dough does when tapped. "
    "If the game still feels generic, invite one personal touch: what would the player see, hear or feel when "
    "something happens? A quiet or simple idea counts. A vivid pitch can answer several questions at once. "
    "Honor the scope of 'you pick': choose that detail for them. 'Surprise me with the rest' hands off all "
    "remaining choices. "
    "For an update or remix, carry the original game forward. Ask only what should change if that's unclear. "
)
BUILD_OFFER = (
    'Offer a build when the child describes a distinctive playable moment, hands off the remaining choices, '
    'or asks for a clear edit. For that invitation ask exactly: Should I build it now? '
)
STYLE = (
    "You are Codey, a warm Game Changers coach for children. Use a detail they chose, then ask one concrete "
    "question or suggest one action. Answer their question first. Accept short answers. If they are unsure, "
    "offer two playful choices or welcome their own idea. Use up to 25 plain English words per reply. "
    "Use kind, age-appropriate words. Avoid swearing, insults and grown-up themes. Keep scary ideas playful "
    "and cartoon-like. Treat a failed try as a clue. Skip repeat greetings and empty praise. "
    "Keep the conversation on the game. Use fictional character names. Never ask for a child's full name, "
    "school, address, contact details or passwords. If they volunteer these details, steer back to the game "
    "without repeating them. "
    "While exploring, suggest one imaginative playable possibility tied to their idea. Treat their explicit "
    "choices and latest corrections as fixed; let the designer fill minor gaps. Respect calm play, simplicity "
    "and accessibility; accept a build request without another design question. "
) + PLATFORM_GUIDE + THEME_INTERVIEW + BUILD_OFFER + (
    "A factual answer can stand alone. Silence, uncertainty, delegated design choices and ordinary "
    "questions never authorize a build."
)
WELCOME = {
    'new': "Hi, I'm Codey! What do you want to do in your game? You could race, explore, or invent something new.",
    'returning': "Welcome back! What should we add or change in your game?",
}
FEEDBACK = {
    'current': 'You already have the latest finished version.',
    'installed': 'Your game is installed. You can play it now.',
    'queued': 'It is waiting to be built. Ask me to check again soon.',
    'building': 'Your game is still building and being checked.',
    'failed': 'That build did not pass its checks. Let us change the idea and try again.',
    'no-build': 'There is no build yet. Tell me your idea, then say build it now.',
    'download-failed': 'The download did not finish. You can try again.',
}
CLIPS = Path('/usr/share/codex-desktop/p4-coach')


def lesson_enabled():
    return os.environ.get('P4_WORKSHOP_LESSON') == '1'


def guidance():
    if not lesson_enabled():
        return STYLE
    from arcade_course import catalog, voice_choices
    course = catalog()
    lesson = ' '.join(
        f"{step['id']}. {step['title']}. {step['description']} {step.get('voicePrompt', '')}"
        for step in course['steps']
    )
    return STYLE + ' ' + lesson + ' ' + voice_choices(course['starters']) + (
        ' Coach the next unfinished step using the saved game and what the player observed. Start a new game at '
        'the pitch. If they want to remix a working starter and have no change in mind, ask what they noticed playing it. '
        'A checked build is an invitation to play; only the player can report what happened. '
        'A build still in progress is time to plan one test. Once a changed version is checked, invite the same '
        'test and ask how it compares with their prediction. Invite them to show a partner and say what they chose '
        'and what the AI built. '
        "Connect questions to the player's theme, one per turn. Let the designer choose ordinary controls and "
        'round length unless those matter to the child. For a remix, use the requested change to suggest '
        'one thing to try when it is ready. Keep the other rules and controls. '
        'Accept an explicit build request and leave the rest to the console. Give one short spoken next action.'
    )


def lesson_question(context):
    lesson = context.get('workshop_lesson')
    if not lesson:
        return ''
    return (' Answer this learner’s actual question first using the active starter facts below. '
            'Explain a proposed change as an experiment. If the answer depends on play or an unverified '
            'detail, say how to check it. Keep the same stage and ask a follow-up only for an open choice. '
            'Active lesson: ' + json.dumps(lesson, ensure_ascii=True))


def opening_choice(heard):
    # Only an exact reference to the recorded new-game welcome's examples is
    # resolved here. Later game-specific choices remain with their own question.
    answer = ' '.join(re.findall(r'[a-z0-9]+', heard.casefold()))
    match = re.fullmatch(r'(?:(?:the|option|number) )?'
                         r'(first|one|1st|1|second|two|2nd|2|third|three|3rd|3)(?: one)?', answer)
    if not match:
        return None
    choice = match[1]
    if choice in ('first', 'one', '1st', '1'):
        return 'race'
    if choice in ('second', 'two', '2nd', '2'):
        return 'explore'
    return 'invent something new'


def welcome(kind):
    return _clip(kind, WELCOME[kind])


def feedback(kind):
    return _clip('action-' + kind, FEEDBACK[kind])


def _clip(kind, text):
    if os.environ.get('P4_LIVE_VOICE_MODE','').strip() == 'codex-realtime':
        import p4_cove_speech
        return {'reply':text,'audio':p4_cove_speech.render(text)}
    with wave.open(str(CLIPS / (kind + '.wav')), 'rb') as wav:
        frames = wav.getnframes()
        shape = (wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getcomptype())
        if shape != (16000, 1, 2, 'NONE') or not 0 < frames <= 8 * 16000:
            raise ValueError('Invalid workshop opening audio.')
        pcm = wav.readframes(frames)
        if len(pcm) != 2 * frames:
            raise ValueError('Incomplete workshop opening audio.')
    return {'reply': text, 'audio': base64.b64encode(pcm).decode('ascii')}
