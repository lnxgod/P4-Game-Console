"""Saved open-studio projects; the compatible tutorial 5 row stays authoritative."""
import json
import time
import uuid


def creation_uuid(value):
    try:
        if not isinstance(value, str) or len(value) != 36:
            raise ValueError()
        result = str(uuid.UUID(value))
        if result != value:
            raise ValueError()
        return result
    except (ValueError, TypeError, AttributeError):
        raise ValueError('Use the saved creation or a valid new-creation request ID.')


class StudioState:
    def _initialize_studio(self, con):
        con.execute('CREATE TABLE IF NOT EXISTS studio_creations (id TEXT PRIMARY KEY, request_id TEXT UNIQUE, data TEXT NOT NULL)')
        con.execute('CREATE TABLE IF NOT EXISTS studio_selection (id INTEGER PRIMARY KEY CHECK(id=1), active TEXT NOT NULL REFERENCES studio_creations(id))')
        row = con.execute('SELECT data FROM tutorial_progress WHERE id=5').fetchone()
        selected = con.execute('SELECT active FROM studio_selection WHERE id=1').fetchone()
        if row and not selected:
            # Stable additive migration; retain the exact serialized legacy row.
            state = json.loads(row[0])
            identity = str(uuid.uuid5(uuid.NAMESPACE_URL, 'gamechangers-studio:' + state['learnerId']))
            saved = con.execute('SELECT data FROM studio_creations WHERE id=?', (identity,)).fetchone()
            if saved and saved[0] != row[0]:
                raise ValueError('The saved studio selection needs attention. Both versions were preserved.')
            con.execute('INSERT OR IGNORE INTO studio_creations VALUES (?,NULL,?)', (identity, row[0]))
            con.execute('INSERT INTO studio_selection VALUES (1,?)', (identity,))
        elif selected:
            saved = con.execute('SELECT data FROM studio_creations WHERE id=?', (selected[0],)).fetchone()
            if not row or not saved or json.loads(row[0]).get('learnerId') != json.loads(saved[0]).get('learnerId'):
                raise ValueError('Your saved creation needs attention. No saved game was reset.')

    def _studio_active(self, con):
        row = con.execute('SELECT active FROM studio_selection WHERE id=1').fetchone()
        return row[0] if row else None

    def _studio_record(self, con):
        """A pinned reader can inspect its old creation, but cannot mutate the new one."""
        selected = self._studio_active(con)
        if self.studio_creation_id and self.studio_creation_id != selected:
            row = con.execute('SELECT data FROM studio_creations WHERE id=?', (self.studio_creation_id,)).fetchone()
            if not row:
                raise ValueError('That saved creation could not be found.')
            return json.loads(row[0])
        return None  # The active compatibility row remains authoritative.

    def _mirror_studio(self, con, data):
        if self.tutorial_id != 5:
            return
        identity = self._studio_active(con)
        if identity != self.studio_creation_id:
            raise ValueError('The active creation changed. Open its saved game chat before continuing.')
        result = con.execute('UPDATE studio_creations SET data=? WHERE id=?', (data, identity))
        if result.rowcount != 1:
            raise ValueError('Your creation could not be saved. Its earlier version was preserved.')

    def _studio_items(self, con, active_tutorial):
        selected = self._studio_active(con)
        active_row = con.execute('SELECT data FROM tutorial_progress WHERE id=5').fetchone()
        items = []
        for identity, raw in con.execute('SELECT id,data FROM studio_creations ORDER BY rowid'):
            state = json.loads(active_row[0] if identity == selected and active_row else raw)
            items.append({'id': identity, 'title': state.get('choices', {}).get('title') or 'My Creation',
                          'active': active_tutorial == 5 and identity == selected,
                          'hasGame': self.game_dir(state, tutorial_id=5).exists(),
                          'completed': bool(state.get('missionCompletedAt')),
                          'updatedAt': state.get('updatedAt')})
            if state.get('weekendEvent'):
                items[-1]['weekendEvent'] = True
        return selected, items

    def _leave_guided_chapter(self, con):
        if self.tutorial_id == 1:
            from workshop_flow import leave_chapter
            state = self._record(con)
            if leave_chapter({**state, 'tutorialId': 1}): self._write_record(con, state)

    def _require_studio_unlocked(self, con):
        regular = con.execute("SELECT 1 FROM studio_creations WHERE coalesce(json_extract(data,'$.weekendEvent'),0)=0 LIMIT 1").fetchone()
        if regular or self._record(con, 1)['guidedChapters'].get('3', {}).get('completedAt'):
            return
        raise ValueError('Finish and play the three chapters of your first game before creating your own games.')

    def _archive_active_studio(self, con):
        identity = self._studio_active(con)
        if identity:
            row = con.execute('SELECT data FROM tutorial_progress WHERE id=5').fetchone()
            if not row or con.execute('UPDATE studio_creations SET data=? WHERE id=?', (row[0], identity)).rowcount != 1:
                raise ValueError('Your saved creation needs attention. No game was replaced.')

    def create_studio(self, request_id, revision, foundation_id=None, *, weekend=False):
        """One durable creation per request; retries never select a different project."""
        request_id = creation_uuid(request_id)
        if foundation_id is not None:
            from foundations import foundation
            template = foundation(foundation_id)
        receipt = None
        with self.build_lock():
            from workshop_preview import Preview
            if not weekend and Preview(self).status()['open']:
                raise ValueError('Close your game window before making another creation.')
            with Preview(self).locked(), self.connect() as con:
                # Demo launch deliberately works during builds. Serialize this
                # final navigation check with launch rather than relying on HTTP.
                from weekend_preview import check_creation_preview
                check_creation_preview(Preview(self), weekend)
                if weekend or foundation_id is not None:
                    from arcade import Arcade
                    if Arcade(self).current():
                        raise ValueError('Close the arcade game before making your remix.')
                con.execute('BEGIN IMMEDIATE')
                prior = con.execute('SELECT id,data FROM studio_creations WHERE request_id=?', (request_id,)).fetchone()
                if prior:
                    if (json.loads(prior[1]).get('foundationId') != foundation_id
                            or bool(json.loads(prior[1]).get('weekendEvent')) != weekend):
                        raise ValueError('That request already belongs to a different creation.')
                    active_tutorial = con.execute('SELECT active FROM course WHERE id=1').fetchone()[0]
                    receipt = {'creationId': prior[0], 'created': False,
                               'selected': active_tutorial == 5 and prior[0] == self._studio_active(con)}
                else:
                    current = self._active_revision(con, revision)
                    self._switch_guard(self._record(con))
                    if not weekend:
                        self._require_studio_unlocked(con)
                    if foundation_id is not None:
                        from foundations import remix_chapters_complete
                        if not remix_chapters_complete(self._record(con, 1)):
                            raise ValueError('Finish and play all three chapters before remixing an arcade game.')
                    if not weekend:
                        self._leave_guided_chapter(con)
                    self._archive_active_studio(con)
                    identity = str(uuid.uuid4())
                    legacy = self._record(con, 1)
                    now = time.time()
                    state = {'schema': 1, 'mission': 'tutorial-5', 'learnerId': str(uuid.uuid4()),
                             'revision': current+1, 'updatedAt': now,
                             'choices': {'nickname': legacy['choices'].get('nickname', 'skip'), 'title': 'My Creation'},
                             'confirmed': False, 'threadId': None, 'introDone': True, 'build': None,
                             'playedHash': None, 'feedback': None, 'completedAt': None,
                             'deviceTest': 'not-tested', 'missionCompletedAt': None, 'destination': None}
                    if weekend:
                        state['weekendEvent'] = True
                    state['gameDevice'] = legacy.get('gameDevice', 'tab5')
                    prior_mode = self._record(con).get('helperMode', 'smarter')
                    state['helperMode'] = 'smarter' if prior_mode == 'astra' else prior_mode
                    if foundation_id is not None:
                        state['foundationId'] = foundation_id
                        state['choices']['title'] = template['gameTitle']
                    raw = json.dumps(state)
                    con.execute('INSERT INTO studio_creations VALUES (?,?,?)', (identity, request_id, raw))
                    con.execute('INSERT OR REPLACE INTO tutorial_progress VALUES (5,?)', (raw,))
                    con.execute('INSERT OR REPLACE INTO studio_selection VALUES (1,?)', (identity,))
                    con.execute('UPDATE course SET active=5,revision=? WHERE id=1', (current+1,))
                    con.execute('INSERT INTO events(at,action,revision) VALUES (?,?,?)', (now, 'studio-created', current+1))
                    receipt = {'creationId': identity, 'created': True, 'selected': True}
        result = type(self)(self.directory, self.project).status()
        result['studioRequest'] = receipt
        return result

    def select_studio(self, creation_id, revision):
        identity = creation_uuid(creation_id)
        with self.build_lock():
            from workshop_preview import Preview
            if Preview(self).status()['open']:
                raise ValueError('Close your game window before opening another creation.')
            with self.connect() as con:
                con.execute('BEGIN IMMEDIATE')
                current = self._active_revision(con, revision)
                self._switch_guard(self._record(con))
                target = con.execute('SELECT data FROM studio_creations WHERE id=?', (identity,)).fetchone()
                if not target or not json.loads(target[0]).get('weekendEvent'):
                    self._require_studio_unlocked(con)
                if not target:
                    raise ValueError('Choose a creation from your saved games.')
                if self.tutorial_id != 5 or identity != self._studio_active(con):
                    self._leave_guided_chapter(con)
                    self._archive_active_studio(con)
                    # Re-read after archiving when returning to the already selected studio from guided mode.
                    target = con.execute('SELECT data FROM studio_creations WHERE id=?', (identity,)).fetchone()
                    con.execute('INSERT OR REPLACE INTO tutorial_progress VALUES (5,?)', (target[0],))
                    con.execute('UPDATE studio_selection SET active=? WHERE id=1', (identity,))
                    con.execute('UPDATE course SET active=5,revision=? WHERE id=1', (current+1,))
                    con.execute('INSERT INTO events(at,action,revision) VALUES (?,?,?)', (time.time(), 'studio-selected', current+1))
        return type(self)(self.directory, self.project).status()

    def _require_intent_creation(self, intent, state):
        if self.tutorial_id != 5:
            return
        owner = intent.get('studioCreationId')
        belongs = owner == self.studio_creation_id if owner else intent.get('id') in (
            (state.get('intent') or {}).get('id'), state.get('executionIntentId'))
        if not belongs:
            raise ValueError('That idea belongs to another saved creation. Open its game chat first.')
