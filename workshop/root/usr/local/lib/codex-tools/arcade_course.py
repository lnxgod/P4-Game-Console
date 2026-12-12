"""Read the shared public arcade curriculum without touching learner state."""
import json
from pathlib import Path

from tutorials import chapter_catalog


CATALOG = Path(__file__).resolve().parents[3] / 'share/codex-desktop/tutorials/arcade-course.json'
LESSONS = CATALOG.with_name('arcade-lessons.json')


def lesson_tracks():
    return json.loads(LESSONS.read_text())['starters']


def common_answers():
    return json.loads(LESSONS.read_text()).get('commonAnswers', [])


def catalog():
    course = json.loads(CATALOG.read_text())
    tracks = lesson_tracks()
    course['starters'] = [
        {**starter, 'title': tracks[starter['id']]['title']}
        for starter in course['starters']
    ]
    course['steps'] = [step for chapter in chapter_catalog() for step in chapter.get('sessionSteps', ())]
    course['lessonTracks'] = tracks
    return course


def voice_choices(starters):
    choices = ' '.join(f"{starter['title']}. {starter['learn']} {starter['voice']}"
                       for starter in starters)
    return ('If the learner is looking for a starter, offer two of these options at a time. '
            'Keep their own idea if they have one. ' + choices)
