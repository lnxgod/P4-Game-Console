"""Additive course and intent records; legacy Mission 1 remains in its original row."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import time
import uuid
from foundations import remix_chapters_complete
from studio import StudioState

CATALOG = Path(__file__).resolve().parents[3] / 'share/codex-desktop/tutorials/catalog.json'


@lru_cache(maxsize=4)
def _model_availability(path, signature):
    """Cache the parsed picker by file identity, including atomic replacements."""
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or not isinstance(data.get('models'), list):
        raise ValueError('Invalid Codex model catalog')
    offered, visible = set(), set()
    for row in data['models']:
        if not isinstance(row, dict) or not isinstance(row.get('slug'), str):
            raise ValueError('Invalid Codex model entry')
        offered.add(row['slug'])
        if row.get('visibility') == 'list':
            visible.add(row['slug'])
    return offered, visible


def _read_catalog():
    catalog = json.loads(CATALOG.read_text())
    fallbacks = catalog.get('testingModelFallbacks')
    if not isinstance(fallbacks, dict) or not fallbacks:
        return catalog

    home = Path(os.environ.get('CODEX_HOME') or '/config/.codex')
    path = home / 'models_cache.json'
    try:
        st = path.stat()
        offered, visible = _model_availability(path, (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size))
    except (OSError, ValueError):
        # A missing or unreadable picker cannot establish that the primary is unavailable.
        return catalog

    for group in ('chapters', 'lessons'):
        for entry in catalog.get(group) or []:
            settings = entry.get('model', {})
            primary = settings.get('model')
            alternate = fallbacks.get(primary)
            if isinstance(alternate, str) and alternate in visible and primary not in offered:
                settings['model'] = alternate
    return catalog


HELPER_MODES = {'fast': ('gpt-6.1-terra', 'ultra'), 'smarter': ('gpt-6.2-sol', 'xhigh'),
                'astra': ('gpt-6.2-astra', 'high')}


def helper_settings(mode, *, astra_unlocked=False):
    if not isinstance(mode, str) or mode not in HELPER_MODES:
        raise ValueError('Choose a helper mode from your workshop.')
    if mode == 'astra' and astra_unlocked is not True:
        mode = 'smarter'
    model, effort = HELPER_MODES[mode]
    return {'model': model, 'effort': effort}


def lesson_catalog():
    if CATALOG.exists():
        value = _read_catalog()
        lessons = value['lessons']
        if [x['id'] for x in lessons] != [1, 2, 3, 4, 5]:
            raise ValueError('The tutorial catalogue needs attention.')
        return lessons
    # Allows safe migration before packaged assets are installed; no build bypass.
    return [{'id': i, 'title': title, 'defaultTitle': title[:15], 'description': title,
             'model': {'model': 'gpt-6.2-sol', 'effort': 'medium'},
             'starterMode': 'mission-one' if i == 1 else 'tutorial' if i < 5 else 'open'}
            for i, title in enumerate(('Treasure Catch', 'Power Catch', 'Maze Explorer', 'Wave Surfer', 'Your Own Game'), 1)]

def chapter_catalog():
    if CATALOG.exists():
        chapters=_read_catalog().get('chapters')
        if chapters is not None:
            if [x['id'] for x in chapters] != [1,2,3]:
                raise ValueError('The guided chapter catalogue needs attention.')
            return chapters
    return [{'id':i,'title':title,'description':description,
             'model':{'model':'gpt-6.2-sol','effort':'medium'},'examples':[],'objectives':[]}
            for i,(title,description) in enumerate((
                ('Make it playable','Create and try the first version of your game.'),
                ('Make it yours','Add your graphics and animations to the same game.'),
                ('Grow your game','Add a level or challenge, test it, and polish your game.')),1)]

def chapter_number(value):
    if type(value) is int and 1 <= value <= 3: return value
    if isinstance(value,str) and value in ('1','2','3'): return int(value)
    raise ValueError('Choose a guided chapter from 1 to 3.')

def guided_state(state):
    """Add metadata to a loaded copy, never rewrite a legacy row during migration."""
    chapters=state.setdefault('guidedChapters',{})
    if state.get('curriculumVersion') != 2 and state.get('playedHash') and state.get('missionCompletedAt'):
        chapters.setdefault('1',{'completedAt':state['missionCompletedAt'],
                                'checkedSourceHash':state['playedHash'],
                                'playedSourceHash':state['playedHash'],
                                'playedAt':state.get('playedAt'),'legacyCredit':True})
    state.setdefault('guidedChapter',1)
    state['curriculumVersion']=2
    return state


def tutorial_number(value):
    if type(value) is int and 1 <= value <= 5: return value
    if isinstance(value, str) and value in ('1', '2', '3', '4', '5'): return int(value)
    raise ValueError('Choose a tutorial from 1 to 5.')

class CourseState(StudioState):
    def initialize_course(self, tutorial_id=None):
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            con.execute('CREATE TABLE IF NOT EXISTS course (id INTEGER PRIMARY KEY CHECK(id=1), active INTEGER NOT NULL, revision INTEGER NOT NULL)')
            con.execute('CREATE TABLE IF NOT EXISTS tutorial_progress (id INTEGER PRIMARY KEY, data TEXT NOT NULL)')
            con.execute('CREATE TABLE IF NOT EXISTS wizard_intents (tutorial INTEGER NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(tutorial,id))')
            legacy = json.loads(con.execute('SELECT data FROM progress WHERE id=1').fetchone()[0])
            con.execute('INSERT OR IGNORE INTO course VALUES (1,1,?)', (legacy['revision'],))
            self._initialize_studio(con)
            active = con.execute('SELECT active FROM course WHERE id=1').fetchone()[0]
            self.studio_creation_id = self._studio_active(con)
        self.tutorial_id = active if tutorial_id is None else tutorial_number(tutorial_id)
        with self.connect() as con:
            self.guided_chapter = self._record(con,1)['guidedChapter']

    def _record(self, con, tutorial_id=None):
        number = self.tutorial_id if tutorial_id is None else tutorial_id
        if number == 5 and tutorial_id is None:
            saved = self._studio_record(con)
            if saved is not None: return saved
        table = 'progress' if number == 1 else 'tutorial_progress'
        row = con.execute('SELECT data FROM '+table+' WHERE id=?', (number,)).fetchone()
        if not row: raise ValueError('Open this tutorial from your workshop first.')
        state=json.loads(row[0])
        return guided_state(state) if number == 1 else state

    def _write_record(self, con, state):
        table = 'progress' if self.tutorial_id == 1 else 'tutorial_progress'
        data = json.dumps(state)
        con.execute('UPDATE '+table+' SET data=? WHERE id=?', (data, self.tutorial_id))
        self._mirror_studio(con, data)

    def _active_revision(self, con, revision=None):
        active, current = con.execute('SELECT active,revision FROM course WHERE id=1').fetchone()
        if active != self.tutorial_id:
            raise ValueError('The active tutorial changed. Open its saved game chat before continuing.')
        if self.tutorial_id == 5 and self._studio_active(con) != self.studio_creation_id:
            raise ValueError('The active creation changed. Open its saved game chat before continuing.')
        if self.tutorial_id == 1 and self._record(con,1)['guidedChapter'] != self.guided_chapter:
            raise ValueError('The active chapter changed. Open its current game chat before continuing.')
        if revision is not None and (type(revision) is not int or revision != current):
            raise ValueError('Your progress changed in another window. Refresh and try again.')
        return current

    def assert_current(self):
        with self.connect() as con: self._active_revision(con)

    def _astra_unlocked(self, con):
        return (self.tutorial_id == 5 and self.studio_creation_id is not None
                and self._studio_active(con) == self.studio_creation_id
                and remix_chapters_complete(self._record(con, 1)))

    def read(self):
        with self.connect() as con:
            con.execute('BEGIN')
            state = self._record(con)
            state.setdefault('helperMode', 'smarter')
            active, state['revision'] = con.execute('SELECT active,revision FROM course WHERE id=1').fetchone()
            state['astraUnlocked'] = active == 5 and self._astra_unlocked(con)
            if state['helperMode'] == 'astra' and not state['astraUnlocked']:
                state['helperMode'] = 'smarter'
            state['tutorialId'] = self.tutorial_id
            if self.tutorial_id == 5: state['studioCreationId'] = self.studio_creation_id
            return state

    def _commit_change(self, con, state, action, current):
        state['revision'] = current + 1
        state['updatedAt'] = time.time()
        self._write_record(con, state)
        con.execute('UPDATE course SET revision=? WHERE id=1', (state['revision'],))
        con.execute('INSERT INTO events(at,action,revision) VALUES (?,?,?)', (time.time(), action, state['revision']))
        return state

    def change(self, action, fn, revision=None):
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            current = self._active_revision(con, revision)
            state = self._record(con)
            fn(state)
            return self._commit_change(con, state, action, current)

    def _switch_guard(self, state):
        current_intent=state.get('intent') or {}
        execution=current_intent.get('execution') or {}; delivery=current_intent.get('delivery') or {}
        if (execution.get('status') in ('queued','building') or
                delivery.get('status')=='pending' and delivery.get('id')):
            raise ValueError('Wait for the current game build to finish before changing tutorials or chapters.')

    def _chapter_items(self, state, active):
        result=[]; evidence=state['guidedChapters']
        for chapter in chapter_catalog():
            number=chapter['id']; record=evidence.get(str(number),{})
            model=helper_settings(state.get('helperMode', 'smarter'))
            result.append({**record,'id':number,'title':chapter['title'],'description':chapter['description'],
                           'unlocked':number == 1 or bool(evidence.get(str(number-1),{}).get('completedAt')),
                           'completed':bool(record.get('completedAt')),
                           'active':active == 1 and number == state['guidedChapter'],
                           'hasGame':self.game_dir(state,tutorial_id=1).exists(),
                           'model':model['model'],'effort':model.get('effort','medium'),
                           'sessionSteps':chapter.get('sessionSteps',[]),
                           'examples':chapter.get('examples',[]),'objectives':chapter.get('objectives',[])})
        return result

    def course_status(self):
        with self.connect() as con:
            active=con.execute('SELECT active FROM course WHERE id=1').fetchone()[0]
            records={1:self._record(con,1)}
            records.update({row[0]:json.loads(row[1]) for row in con.execute('SELECT id,data FROM tutorial_progress')})
            active_creation, creations = self._studio_items(con, active)
        chapters=self._chapter_items(records[1],active)
        result=[]; saved=[]
        for lesson in lesson_catalog():
            number=lesson['id']; state=records.get(number,{})
            astra = number == active == 5 and active_creation is not None and remix_chapters_complete(records[1])
            model=helper_settings(state.get('helperMode', 'smarter'), astra_unlocked=astra)
            item={'id':number,'title':lesson['title'],'description':lesson['description'],
                  'kind':'guided' if number == 1 else 'studio' if number == 5 else 'legacy',
                  'unlocked':number == 1 or number in records and (number != 5 or any(
                           not creation.get('weekendEvent') for creation in creations)) or number == 5 and chapters[-1]['completed'],
                  'completed':chapters[-1]['completed'] if number == 1 else bool(state.get('missionCompletedAt')),
                  'active':number == active,'hasGame':bool(state and self.game_dir(state,tutorial_id=number).exists()),
                  'model':model['model'],'effort':model.get('effort','medium'),
                  'examples':lesson.get('examples',[]),'objectives':lesson.get('objectives',[])}
            if number in (1,5): result.append(item)
            elif number in records: saved.append(item)
        return {'schemaVersion':2,'activeTutorial':active,'activeChapter':records[1]['guidedChapter'],
                'completedCount':sum(item['completed'] for item in chapters),'guidedChapters':chapters,
                'tutorials':result,'savedAdventures':saved,
                'activeStudioCreation':active_creation,'studioCreations':creations}

    def select_tutorial(self, tutorial_id, revision):
        number=tutorial_number(tutorial_id)
        with self.build_lock():
            from workshop_preview import Preview
            if Preview(self).status()['open']:
                raise ValueError('Close your game window before opening another tutorial.')
            with self.connect() as con:
                con.execute('BEGIN IMMEDIATE'); current=self._active_revision(con,revision)
                self._switch_guard(self._record(con))
                exists=number == 1 or bool(con.execute('SELECT 1 FROM tutorial_progress WHERE id=?',(number,)).fetchone())
                if number in (2,3,4) and not exists:
                    raise ValueError('That saved adventure does not exist. Continue the chapters in your first game.')
                if number == 5 and not exists and not self._record(con,1)['guidedChapters'].get('3',{}).get('completedAt'):
                    raise ValueError('Finish and play the three chapters of your first game before opening your own studio.')
                if number == self.tutorial_id: return self.status()
                if not exists:
                    lesson=lesson_catalog()[number-1]; legacy=self._record(con,1)
                    title=re.sub(r'[^A-Za-z0-9 ._-]','',lesson.get('defaultTitle',lesson['title']))[:15].strip() or 'My Game'
                    initial={'schema':1,'mission':'tutorial-'+str(number),'learnerId':str(uuid.uuid4()),'revision':current+1,
                             'choices':{'nickname':legacy['choices'].get('nickname','skip'),'title':title},
                             'confirmed':False,'threadId':None,'introDone':True,'build':None,
                             'playedHash':None,'feedback':None,'completedAt':None,'deviceTest':'not-tested',
                             'missionCompletedAt':None,'destination':None}
                    initial['gameDevice'] = legacy.get('gameDevice', 'tab5')
                    initial['helperMode'] = legacy.get('helperMode', 'smarter')
                    con.execute('INSERT INTO tutorial_progress VALUES (?,?)',(number,json.dumps(initial)))
                if number == 5: self._initialize_studio(con)
                self._leave_guided_chapter(con)
                con.execute('UPDATE course SET active=?,revision=? WHERE id=1',(number,current+1))
                con.execute('INSERT INTO events(at,action,revision) VALUES (?,?,?)',(time.time(),'tutorial-selected',current+1))
        return type(self)(self.directory,self.project,tutorial_id=number).status()

    def select_chapter(self, chapter, revision):
        number=chapter_number(chapter)
        if self.tutorial_id != 1:
            raise ValueError('Open your first game before choosing its chapter.')
        with self.build_lock():
            from workshop_preview import Preview
            if Preview(self).status()['open']:
                raise ValueError('Close your game window before opening another chapter.')
            with self.connect() as con:
                con.execute('BEGIN IMMEDIATE'); current=self._active_revision(con,revision)
                state=self._record(con); self._switch_guard(state)
                chapters=state['guidedChapters']
                if number > 1 and not chapters.get(str(number-1),{}).get('completedAt'):
                    raise ValueError('Build and play the previous chapter before opening this one.')
                if number == state['guidedChapter']: return self.status()
                previous=chapters.setdefault(str(state['guidedChapter']),{})
                if state.get('intent'): previous['intentId']=state['intent']['id']
                from workshop_flow import leave_chapter
                leave_chapter({**state,'tutorialId':1})
                state['guidedChapter']=number
                selected=chapters.setdefault(str(number),{})
                selected.setdefault('startedAt',time.time())
                selected.setdefault('baselineSourceHash',self.source_hash(state))
                identity=selected.get('intentId')
                row=con.execute('SELECT data FROM wizard_intents WHERE tutorial=1 AND id=?',(identity,)).fetchone() if identity else None
                state.pop('intent',None); state.pop('executionIntentId',None)
                if row:
                    state['intent']=json.loads(row[0])
                    if state['intent'].get('execution'): state['executionIntentId']=identity
                state['destination']=None
                self._commit_change(con,state,'chapter-selected',current)
        return type(self)(self.directory,self.project,tutorial_id=1).status()

    def chapter_ready(self, state):
        if self.tutorial_id != 1: return True
        chapter=state['guidedChapter']; build=state.get('build') or {}; digest=build.get('sourceHash')
        evidence=state['guidedChapters'].get(str(chapter),{})
        intent=state.get('intent') or {}; execution=intent.get('execution') or {}
        if intent:
            return bool(intent.get('guidedChapter',1) == chapter and intent.get('confirmed') and
                        execution.get('status') == 'passed' and execution.get('sourceHash') == digest and
                        (chapter == 1 or digest != evidence.get('baselineSourceHash')))
        if evidence.get('checkedSourceHash') == digest and digest and (chapter == 1 or digest != evidence.get('baselineSourceHash')):
            return True
        return chapter == 1  # Existing Mission 1 keyboard workflow without wizard intents.

    def record_chapter_played(self, state, checked):
        if self.tutorial_id != 1: return
        if not self.chapter_ready(checked):
            raise ValueError('Build and check this chapter’s changes before marking it played.')
        chapter=state['guidedChapter']; record=state['guidedChapters'].setdefault(str(chapter),{})
        record.update(checkedSourceHash=checked['build']['sourceHash'],playedSourceHash=checked['build']['sourceHash'],
                      checkedAt=checked['build'].get('checkedAt'),playedAt=time.time())
        record.setdefault('completedAt',time.time())
        intent=state.get('intent') or {}
        if intent.get('id'): record['intentId']=intent['id']

    def save_intent(self, description, category, example_id, revision, intent_id=None):
        if not isinstance(description,str) or not 1 <= len(description.strip()) <= 2000 or any(ord(c)<32 and c not in '\n\t' for c in description):
            raise ValueError('Describe your idea in 1–2000 characters.')
        description=description.strip()
        if not isinstance(category,str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,31}',category):
            raise ValueError('Choose an idea category.')
        if example_id is not None and (not isinstance(example_id,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',example_id)):
            raise ValueError('Choose a known example or write your own idea.')
        try: identity=str(uuid.UUID(intent_id)) if intent_id else str(uuid.uuid4())
        except (ValueError,TypeError,AttributeError): raise ValueError('This idea needs a valid request ID.')
        payload={'description':description,'category':category,'exampleId':example_id}
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            current=self._active_revision(con)
            row=con.execute('SELECT data FROM wizard_intents WHERE tutorial=? AND id=?',(self.tutorial_id,identity)).fetchone()
            if row:
                previous=json.loads(row[0])
                self._require_intent_creation(previous,self._record(con))
                if any(previous.get(k)!=v for k,v in payload.items()): raise ValueError('That idea ID is already used. Save this as a new idea.')
                # An acknowledged retry must not reinstate an older superseded idea.
                if self._record(con).get('intent',{}).get('id') != identity:
                    raise ValueError('A newer idea is already saved. Refresh before continuing.')
            else:
                self._active_revision(con,revision)
                state=self._record(con)
                previous=state.get('intent') or {}
                execution=previous.get('execution') or {}; delivery=previous.get('delivery') or {}
                if (execution.get('status') in ('queued','building') or
                        delivery.get('status')=='pending' and delivery.get('id')):
                    raise ValueError('Your current idea is being built. Save the next idea after it finishes.')
                intent={'id':identity,**payload,'tutorialId':self.tutorial_id,'sourceRevision':current,
                        'sourceHash':self.source_hash(state),'createdAt':time.time(),'confirmed':False,
                        'delivery':{'status':'pending'}}
                if self.tutorial_id == 5: intent['studioCreationId'] = self.studio_creation_id
                if self.tutorial_id == 1:
                    intent['guidedChapter']=state['guidedChapter']
                    state['guidedChapters'].setdefault(str(state['guidedChapter']),{})['intentId']=identity
                state['intent']=intent
                con.execute('INSERT INTO wizard_intents VALUES (?,?,?)',(self.tutorial_id,identity,json.dumps(intent)))
                self._commit_change(con,state,'idea-saved',current)
        return self.status()

    def confirm_intent(self, intent_id=None, revision=None):
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            current=self._active_revision(con)
            state=self._record(con); intent=state.get('intent')
            if not intent or (intent_id is not None and intent['id']!=intent_id): raise ValueError('Save your idea before confirming it.')
            if self.tutorial_id == 1 and intent.get('guidedChapter',1) != state['guidedChapter']:
                raise ValueError('Save an idea for the current chapter before confirming it.')
            if not intent['confirmed']:
                self._active_revision(con,revision)
                intent.update(confirmed=True,confirmedAt=time.time())
                state['confirmedAt']=intent['confirmedAt']
                if self.tutorial_id == 1:
                    for key,value in {'nickname':'skip','treasure':'stars','theme':'space','title':'My Game'}.items():
                        state['choices'].setdefault(key,value)
                state['confirmed']=True
                con.execute('UPDATE wizard_intents SET data=? WHERE tutorial=? AND id=?',(json.dumps(intent),self.tutorial_id,intent['id']))
                self._commit_change(con,state,'idea-confirmed',current)
        return self.status()

    def mark_intent_delivery(self, intent_id, status, delivery_id=None):
        if status not in ('pending','delivered','failed'): raise ValueError('Unknown idea delivery state.')
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            current=self._active_revision(con)
            state=self._record(con); intent=state.get('intent')
            if not intent or intent['id'] != intent_id or not intent['confirmed']:
                raise ValueError('The confirmed idea changed. Refresh before continuing.')
            if self.tutorial_id == 1 and intent.get('guidedChapter',1) != state['guidedChapter']:
                raise ValueError('The confirmed idea belongs to another chapter.')
            previous=intent.get('delivery',{})
            if previous.get('status') == 'pending' and previous.get('id') and delivery_id and previous['id'] != delivery_id:
                raise ValueError('This idea already has a pending game-chat request. Check its result before sending again.')
            if previous.get('status') == 'delivered':
                if status != 'delivered' or (delivery_id and previous.get('id') != delivery_id):
                    raise ValueError('This idea has already been delivered to its game chat.')
            elif previous.get('status') != status or previous.get('id') != delivery_id:
                intent['delivery']={'status':status,'id':delivery_id,'updatedAt':time.time()}
                if status == 'pending' and delivery_id:
                    intent['execution']={'status':'queued','queuedAt':time.time()}
                    state['executionIntentId']=intent_id
                con.execute('UPDATE wizard_intents SET data=? WHERE tutorial=? AND id=?',(json.dumps(intent),self.tutorial_id,intent_id))
                self._commit_change(con,state,'idea-delivery-'+status,current)
        return self.read()

    @staticmethod
    def clear_execution_verification(execution):
        # Earlier source timing remains in the append-only events history.
        # These fields describe only the current build attempt/version.
        for key in ('checkedAt', 'sourceHash', 'previewOpenedAt'):
            execution.pop(key, None)

    def mark_intent_execution(self, intent_id, status, source_hash=None):
        if status not in ('queued','building','passed','failed'): raise ValueError('Unknown build execution state.')
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            current=self._active_revision(con)
            state=self._record(con)
            row=con.execute('SELECT data FROM wizard_intents WHERE tutorial=? AND id=?',(self.tutorial_id,intent_id)).fetchone()
            if not row: raise ValueError('The game idea could not be found.')
            intent=json.loads(row[0]); self._require_intent_creation(intent,state); now=time.time()
            execution=intent.setdefault('execution',{})
            if status != 'passed' or execution.get('sourceHash') != source_hash:
                self.clear_execution_verification(execution)
            if status in ('queued','building'): execution.pop('failedAt',None)
            if status == 'queued': execution.pop('startedAt',None)
            execution['status']=status
            execution[{'queued':'queuedAt','building':'startedAt','passed':'checkedAt','failed':'failedAt'}[status]]=now
            if status == 'passed':
                build=state.get('build') or {}
                if (not isinstance(source_hash,str) or not re.fullmatch(r'[0-9a-f]{64}',source_hash) or
                        build.get('status') != 'passed' or build.get('sourceHash') != source_hash):
                    raise ValueError('A checked game needs its actual verified build source hash.')
                execution['sourceHash']=source_hash
                if self.tutorial_id == 1:
                    chapter=intent.get('guidedChapter',1)
                    if chapter == state['guidedChapter'] and (state.get('intent') or {}).get('id') == intent_id:
                        state['guidedChapters'].setdefault(str(chapter),{}).update(
                            checkedSourceHash=source_hash,checkedAt=now,checkedIntentId=intent_id)
            con.execute('UPDATE wizard_intents SET data=? WHERE tutorial=? AND id=?',(json.dumps(intent),self.tutorial_id,intent_id))
            if (state.get('intent') or {}).get('id') == intent_id:
                state['intent']=intent
                self._commit_change(con,state,'idea-execution-'+status,current)
        return self.read()

    def mark_intent_preview(self, intent_id, source_hash):
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            current=self._active_revision(con); state=self._record(con)
            intent=state.get('intent') or {}; execution=intent.get('execution') or {}
            if (intent.get('id') != intent_id or execution.get('status') != 'passed' or
                    execution.get('sourceHash') != source_hash or
                    (state.get('build') or {}).get('sourceHash') != source_hash):
                raise ValueError('The checked game changed before its preview opened.')
            if not execution.get('previewOpenedAt'):
                execution['previewOpenedAt']=time.time()
                con.execute('UPDATE wizard_intents SET data=? WHERE tutorial=? AND id=?',
                            (json.dumps(intent),self.tutorial_id,intent_id))
                self._commit_change(con,state,'checked-preview-opened',current)
        return self.read()

    def execution_intent(self, state=None):
        state=state or self.read()
        identity=state.get('executionIntentId')
        if not identity: return None
        with self.connect() as con:
            row=con.execute('SELECT data FROM wizard_intents WHERE tutorial=? AND id=?',(self.tutorial_id,identity)).fetchone()
        if not row: return None
        intent=json.loads(row[0]); self._require_intent_creation(intent,state)
        return intent

    def acknowledge_execution_intent(self, intent_id):
        """A bound CLI check proves receipt even when its native RPC acknowledgement was lost."""
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            current=self._active_revision(con); state=self._record(con)
            if state.get('executionIntentId') != intent_id:
                return state
            row=con.execute('SELECT data FROM wizard_intents WHERE tutorial=? AND id=?',(self.tutorial_id,intent_id)).fetchone()
            if not row: raise ValueError('The dispatched game idea could not be found.')
            intent=json.loads(row[0]); self._require_intent_creation(intent,state); delivery=intent.get('delivery') or {}
            if delivery.get('status') == 'pending' and delivery.get('id'):
                intent['delivery']={**delivery,'status':'delivered','acknowledgedBy':'bound-check','updatedAt':time.time()}
                con.execute('UPDATE wizard_intents SET data=? WHERE tutorial=? AND id=?',(json.dumps(intent),self.tutorial_id,intent_id))
                if (state.get('intent') or {}).get('id') == intent_id:
                    state['intent']['delivery']=intent['delivery']
                    self._commit_change(con,state,'idea-received-by-check',current)
        return self.read()
