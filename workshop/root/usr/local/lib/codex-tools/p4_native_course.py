"""Earn and select a remix helper on the paired Tab5 through ordinary workshop turns."""
import os
import re

import p4_coach
from p4_maker_profile import ASTRA


def initialize(db):
    db.execute('CREATE TABLE IF NOT EXISTS course_project_owners(project TEXT PRIMARY KEY, owner TEXT NOT NULL)')
    db.execute('''CREATE TABLE IF NOT EXISTS native_course_steps(
        project TEXT NOT NULL, stage INTEGER NOT NULL, starter TEXT NOT NULL, job TEXT NOT NULL,
        digest TEXT NOT NULL, turn TEXT NOT NULL, PRIMARY KEY(project,stage))''')
    db.execute('CREATE TABLE IF NOT EXISTS native_course_helpers(owner TEXT PRIMARY KEY, mode TEXT NOT NULL)')


def bind_project(db, project, owner, *, create=False):
    """Only the authenticated creator can change a new project or earn credit in it."""
    if owner is None:
        return False
    bound = db.execute('SELECT owner FROM course_project_owners WHERE project=?', (project,)).fetchone()
    if bound:
        if bound[0] != owner:
            from p4_maker_jobs import Conflict
            raise Conflict('Open your own game to continue this workshop.')
        return True
    if not create:
        return False
    if db.execute('SELECT 1 FROM projects WHERE project=?', (project,)).fetchone():
        # Preserve existing libraries and paired aliases. Choose a new workshop project for native credit.
        return False
    db.execute('INSERT INTO course_project_owners VALUES (?,?)', (project, owner))
    return True


def remix_profile(db, project):
    """Called after the author has independently verified this project's remix lineage."""
    row = db.execute('SELECT owner FROM course_project_owners WHERE project=?', (project,)).fetchone()
    if row:
        owner = row[0]
        picked = db.execute('SELECT mode FROM native_course_helpers WHERE owner=?', (owner,)).fetchone()
        if picked is not None:
            return dict(ASTRA) if picked[0] == 'astra' and earned(db, owner) else None
        if owner != os.environ.get('P4_MAKER_TOKEN_SHA256') or os.environ.get('P4_MAKER_ADDITIONAL_TOKENS_FILE'):
            return None
    elif p4_coach.lesson_enabled() and os.environ.get('P4_MAKER_ADDITIONAL_TOKENS_FILE'):
        return None
    # A dedicated primary station may also use its already-earned laptop Studio choice.
    import p4_maker_profile
    return p4_maker_profile.tab5_astra_settings()


def earned(db, owner):
    return db.execute('''SELECT 1 FROM course_project_owners JOIN native_course_steps USING(project)
                         WHERE owner=? AND stage=5 LIMIT 1''', (owner,)).fetchone() is not None


def command(heard):
    words = ' '.join(re.findall('[a-z0-9]+', heard.casefold()))
    if re.fullmatch(r'(?:please )?(?:use|choose|pick|switch to) (astra|(?:my |the )?(?:usual|regular) helper)(?: for (?:my |this )?remix(?:es)?)?(?: please)?', words):
        return 'astra' if 'astra' in words else 'usual'
    if 'astra' in words.split() and re.match(r'(?:how|why|when|can i|could i|may i|is|what|did i|have i)\b', words):
        return 'status'
    return None


def play_report(text):
    """A student describes an outcome; a prediction or merely saying 'I played' is not one."""
    words = ' '.join(re.findall(r'[a-z0-9]+', text.casefold().replace("'", '').replace('’', '')))
    if ('?' in text or re.search(r'\b(?:will|would|should|could|might|maybe|going to|want to|didnt play|did not play|havent played|have not played|never played|never tried)\b', words)
            or re.match(r'(?:can|did|does|is|why|when|what|how|make|please|lets|i (?:want|hope|plan|wish))\b', words)):
        return False
    event = re.search(r'\b(?:missed|landed|lit|flashed|bounced|sped|slowed|blinked|hit|raced|glowed|jumped|caught|turned|moved|fell|sank|grew|rang|opened|closed|stopped|changed|scored|cleared|faded|faster|slower|easier|harder|brighter|quieter|louder|higher|lower|longer|shorter)\b', words)
    negative = re.search(r'\b(?:did not|didnt|never) (?:light|flash|move|jump|turn|work|hit|open|change|glow)\b', words)
    count = re.search(r'\b(?:[0-9]+|one|two|three|four|five|six|seven) (?:stamps?|points?|stars?|laps?|hearts?|rows?|bricks?)\b', words)
    described = re.search(r'\b(?:i|we|my partner) (?:saw|heard|noticed|got|won|lost) (?:a |the )?\w+', words)
    return len(words.split()) >= 2 and bool(event or negative or count or described)


def observe(previous, following, lesson, heard, job):
    """Turn navigation and build requests provide no evidence of playing a version."""
    if not lesson or not job or following.get('starter') != previous.get('starter'):
        return None
    built = lesson.get('completedBuildStage')
    if built in (1, 3, 4):
        return (built, following['starter'], job)
    if (previous.get('stage') in (2, 5) and previous.get('awaiting', {}).get('kind') == 'observation'
            and lesson['kind'] == 'observation' and lesson.get('accepted')):
        if play_report(heard):
            return (previous['stage'], following['starter'], job)
    return None


def course_turn(db, owner, project, turn, mode, event, *, save=False):
    """Evaluate before speaking, then idempotently save once the voice turn succeeds."""
    if not owner:
        return None
    if not bind_project(db, project, owner):
        if mode:
            return 'Start a new game in your own paired workshop to earn Astra for your remixes.'
        return None
    unlocked = earned(db, owner)
    if event:
        stage, starter, job = event
        done = db.execute('SELECT stage,starter,job,digest,turn FROM native_course_steps WHERE project=? ORDER BY stage',
                          (project,)).fetchall()
        receipt = db.execute('''SELECT source_snapshots.digest FROM jobs JOIN source_snapshots USING(job)
            WHERE job=? AND project=? AND state='ready' AND length(sha256)=64 AND bytes>256 AND length(cartridge)=bytes''',
            (job, project)).fetchone()
        checked = receipt and isinstance(receipt[0], str) and re.fullmatch(r'[0-9a-f]{64}', receipt[0])
        if stage == 1 and done and len(done) < 5 and checked and receipt[0] != done[0][3] and done[0][4] != turn:
            # A learner may intentionally revisit step one and rebuild to start a new run.
            if save:
                db.execute('DELETE FROM native_course_steps WHERE project=?', (project,))
            done = []
        if len(done) >= stage and done[stage-1][4] == turn:
            return ('You earned Astra! Say “Use Astra for my remixes” to choose your new helper.'
                    if stage == 5 else None)
        if len(done) == 5:
            return None
        expected = len(done) + 1
        if stage != expected or (done and done[-1][1] != starter):
            return f'For your Astra workshop, go to step {expected} of your game to keep your progress.'
        if checked:
            digest = receipt[0]
            builds = [row for row in done if row[0] in (1, 3, 4)]
            distinct = all(row[2] != job and row[3] != digest for row in builds)
            valid = distinct if stage in (1, 3, 4) else (done[-1][2], done[-1][3]) == (job, digest)
            if valid:
                if save:
                    db.execute('INSERT INTO native_course_steps VALUES (?,?,?,?,?,?)',
                               (project, stage, starter, job, digest, turn))
                if stage == 5 and not unlocked:
                    return 'You earned Astra! Say “Use Astra for my remixes” to choose your new helper.'
                return None
        if stage in (1, 3, 4):
            return f'Go to step {stage}. Choose a change and build a fresh version before we count that step.'
        return f'Go to step {stage-1} and build your change, then play that version and tell me what happened.'
    if not mode:
        return None
    if mode == 'usual' or (mode == 'astra' and unlocked):
        if save:
            db.execute('INSERT INTO native_course_helpers VALUES (?,?) ON CONFLICT(owner) DO UPDATE SET mode=excluded.mode',
                       (owner, mode))
        return ('Astra is selected for your remixes. Choose Remix on a game to try it.' if mode == 'astra' else
                'Your usual helper is selected for your remixes.')
    if unlocked:
        return 'You earned Astra. Say “Use Astra for my remixes” to choose it, or keep your usual helper.'
    completed = db.execute('SELECT count(*) FROM native_course_steps WHERE project=?', (project,)).fetchone()[0]
    if completed:
        step = completed + 1
        return (f'You finished {completed} of the five steps. Go to step {step}. '
                + ('Play your checked game and tell me what happened.' if step in (2, 5)
                   else 'Choose a change and build a new version.'))
    return ('Make and play your first game. Tell me what happened, build your two changes, then play and '
            'tell me what changed. I will let you know when you earn Astra.')
