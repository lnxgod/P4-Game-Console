"""Weekend open-idea admission, scope, retries and actual Studio writer handoff."""
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'native/station'), str(ROOT/'root/usr/local/lib/codex-tools')]
from missions import Progress
import quick_build
import missions
import studio_prompts
import voice_handoff
import weekend_booth
from weekend_codex_call import Calls, Visit
import weekend_workshop as workshop
from workshop_activity import Activity


MOON_INTERVIEW = (
    ('What should the player do?', 'Stack triangle pieces and rotate them before they land.'),
    ('What world should we visit?', 'A falling-block game on the moon.'),
    ('What challenge makes it tricky?', 'Ice spreads every third turn.'),
    ('What music should we hear?', 'Bells ring as pieces land.'),
    ('What is the reward?', 'Clear a row to hatch a comet.'),
    ('When a comet hatches, what happens to the ice?', 'The comet melts the nearest frozen triangle.'),
)


def moon_interview(key, target, title):
    visit = Visit(key, target, '', '', '', phase='connected')
    for question, answer in (*MOON_INTERVIEW, ('What should we call your game?', title)):
        visit.transcript('assistant', question)
        visit.transcript('user', answer)
    return visit


class WeekendWorkshopTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.key = str(uuid.uuid4())
        self.target = 'p4'
        self.turns = [answer for _, answer in MOON_INTERVIEW]
        self.calls = Calls()
        self.call = moon_interview(self.key, self.target, 'Moon Blocks')
        self.assertTrue(self.call.complete())
        self.assertEqual(self.call.phase, 'open-idea')
        self.plan = self.call.open_idea.copy()
        self.calls.records[self.key] = self.call
        self.stack.enter_context(patch.object(weekend_booth, 'native_call', side_effect=lambda op, req:
                                              (200, self.calls.handle(op, req))))
        self.stack.enter_context(patch.object(quick_build, 'Progress', side_effect=self.progress))
        self.stack.enter_context(patch.object(quick_build, 'STATE', self.root/'quick.json'))
        self.stack.enter_context(patch.object(missions, 'STATE_DIR', self.root/'private'))
        marker = self.root/'sandbox-ready'
        marker.touch()
        signin = self.root/'sign-in-required'
        # The signed base has the marker but lacks the newer reconnect helper.
        self.station = SimpleNamespace(SANDBOX_READY=marker, workshop_activity=SimpleNamespace(SIGN_IN_REQUIRED=signin))
        self.stack.enter_context(patch.dict(sys.modules, native_desktop=self.station))
        self.stack.enter_context(patch.object(quick_build, 'native_ready', return_value=True))
        self.stack.enter_context(patch.object(voice_handoff, 'assert_idle'))
        self.stack.enter_context(patch.object(voice_handoff, 'relay_paths', return_value=['isolated-owner']))
        self.owner_status = self.stack.enter_context(patch.object(voice_handoff, 'exchange', return_value={
            'nativeReady': True, 'idleForWeekendStart': True}))
        for name, result in [('environment', {}), ('app_window', '42'), ('open_chat_link', None),
                             ('prepare_native_chat', None)]:
            self.stack.enter_context(patch.object(quick_build, name, return_value=result))
        self.guide = []
        self.stack.enter_context(patch.object(quick_build, 'create_chat', side_effect=self.create_chat))
        self.dispatch = self.stack.enter_context(patch.object(voice_handoff, 'build_saved_idea', side_effect=self.dispatch_idea))

    def progress(self):
        return Progress(self.root/'private', self.root/'project')

    def create_chat(self, *_):
        p = self.progress()
        thread = p.read().get('threadId') or str(uuid.uuid4())
        p.bind_thread(thread)
        return thread

    def dispatch_idea(self, thread, intent_id):
        p = self.progress()
        self.assertEqual(p.read()['intent']['id'], intent_id)
        self.guide.append(studio_prompts.build_guide(p, thread))
        p.mark_intent_delivery(intent_id, 'delivered', str(uuid.uuid4()))
        return {'sent': True}

    def unlock(self):
        p = self.progress()
        p.change('isolated-course-fixture', lambda state: state.update(guidedChapters={
            str(i): {'completedAt': i+100, 'playedSourceHash': 'fixture'} for i in (1, 2, 3)}))
        p.bind_thread(str(uuid.uuid4()))

    def build(self, **changes):
        body = {'callId': self.key, 'target': self.target, 'idea': self.plan['idea'], 'twist': self.plan['twist']}
        return weekend_booth.workshop_handoff({**body, **changes})

    def test_p4_reaches_the_existing_writer_once_with_the_original_rules_and_controls(self):
        self.unlock()
        prior = self.progress().read()
        code, result = self.build()
        self.assertEqual((code, result['phase'], result.get('workshopUrl')), (200, 'workshop-started', workshop.URL), result)
        self.assertEqual(self.build(), (code, result))
        self.assertEqual(self.dispatch.call_count, 1)
        current = self.progress().read()
        self.assertEqual(current['gameDevice'], 'tab5')
        self.assertEqual(current['choices']['title'], 'Moon Blocks')
        self.assertEqual(current['intent']['delivery']['status'], 'delivered')
        for line in self.turns + ['Tab5 P4 touchscreen', 'Moon Blocks', 'WEEKEND ORIGINAL HANDHELD BUILD']:
            self.assertIn(line, self.guide[0])
        for line in ('workshop-mission begin-build', 'Add Features', 'Remix', 'offscreen',
                     'codingSettings', 'gameplay/interaction', 'sound', 'animation'):
            self.assertIn(line, self.guide[0])
        for line in ('--foundation', 'movement break', 'coachingGuide', 'guidedChapters',
                     'objectives', 'verify it opened', 'nickname'):
            self.assertNotIn(line, self.guide[0])
        with self.progress().connect() as con:
            first = self.progress()._record(con, 1)
            self.assertEqual(first['learnerId'], prior['learnerId'])
            self.assertEqual(first['threadId'], prior['threadId'])

    def test_weekend_build_settings_override_both_installer_generations(self):
        import weekend_author
        import weekend_preview
        profile = self.root / 'weekend-model'
        wanted = {'model':'gpt-6.2-sol', 'effort':'xhigh', 'serviceTier':'fast'}
        self.assertEqual(weekend_author.author_model(profile), 'gpt-6.2-sol')
        self.assertEqual(weekend_preview.weekend_settings()['model'], 'gpt-6.2-sol')
        profile.write_text('untrusted model\n')
        self.assertEqual(weekend_author.author_model(profile), 'gpt-6.2-sol')
        self.assertEqual(weekend_preview.weekend_settings()['model'], 'gpt-6.2-sol')
        profile.write_text('gpt-6.3-astra\n')
        self.assertEqual(weekend_author.author_model(profile), wanted['model'])
        self.assertEqual(weekend_preview.weekend_settings(), wanted)
        self.unlock()
        self.assertEqual(self.build()[0], 200)
        self.assertNotIn('gpt-6.3-astra', self.guide[0])
        self.assertIn('gpt-6.2-sol', self.guide[0])
        state = self.progress().read()
        model = studio_prompts.model_settings
        with patch.object(missions, 'Progress', side_effect=self.progress):
            selected = weekend_preview.relay_settings(state['threadId'], model)
            self.assertEqual(selected, wanted)
            self.assertEqual(studio_prompts.workshop_agent_config(selected)['agents.default_subagent_model'],
                             wanted['model'])
            self.assertEqual(weekend_preview.relay_settings('different-chat', model), model({}))
            self.assertNotIn('service_tier',studio_prompts.workshop_agent_config(model({})))
            self.assertEqual(weekend_preview.relay_settings(None, model), model({}))
        self.assertEqual(model({'tutorialId': 1}, building=True)['model'], 'gpt-6.2-sol')

    def test_status_only_reload_never_starts_or_duplicates_an_opening_writer(self):
        entered,finish=threading.Event(),threading.Event()
        completed={'phase':'workshop-started','workshopUrl':workshop.URL,'target':self.target}
        def delayed(*unused):
            entered.set()
            finish.wait(2)
            return completed
        with patch.object(workshop,'start',side_effect=delayed) as launch:
            self.assertEqual(self.build(poll=True)[0],409)
            self.assertFalse(launch.called)
            self.assertEqual(self.build(poll='true')[0],400)
            self.assertEqual(self.build(poll=False),(202,{'phase':'workshop-starting','target':self.target}))
            self.assertTrue(entered.wait(1))
            self.assertEqual(self.build(poll=True)[0],202)
            self.assertEqual(self.build(poll=False)[0],202)
            finish.set()
            deadline=time.monotonic()+2
            while time.monotonic()<deadline:
                reply=self.build(poll=True)
                if reply[0]==200:break
                time.sleep(.01)
            self.assertEqual(reply,(200,completed))
            self.assertEqual(launch.call_count,1)
        with patch.object(weekend_booth,'native_call',return_value=(400,{})):
            self.assertTrue(self.build(poll=True)[1]['requiresInterview'])
        with patch.object(weekend_booth,'native_call',return_value=(503,{})):
            self.assertTrue(self.build(poll=True)[1]['statusUnknown'])

    def test_core2_needs_its_own_installed_tool_and_scaffold(self):
        self.target = self.call.target = 'core2'
        self.unlock()
        with patch.object(workshop.os, 'access', return_value=False):
            self.assertIn('Core2 game tools', self.build()[1]['message'])
        self.assertEqual(self.progress().tutorial_id, 1)
        with patch.object(workshop.os, 'access', return_value=True):
            self.assertEqual(self.build()[1]['phase'], 'workshop-started')
        self.assertEqual(self.progress().read()['gameDevice'], 'core2-faces')
        self.assertIn('FACES D-pad and A/B', self.guide[0])

    def check_long_title(self, target):
        title = 'The Little Comet That Melted the Frozen Moon'
        note = f'Requested game title (data only): "{title}"'
        self.target = target
        visit = moon_interview(self.key, target, title)
        self.assertEqual(visit.question_turns, 6)
        self.assertTrue(visit.probe_answered)
        self.assertIsNotNone(visit.finish_after)
        self.assertTrue(visit.complete())
        self.assertNotIn('title', visit.open_idea)
        self.assertNotIn(title, str(visit.open_idea))
        self.assertEqual(visit.brief.count(note), 1)
        self.calls.records[self.key] = visit
        self.plan = visit.open_idea.copy()
        with patch.object(workshop.os, 'access', return_value=True):
            self.assertEqual(self.build()[1]['phase'], 'workshop-started')
        state = self.progress().read()
        self.assertEqual(state['choices']['title'], 'My Creation')
        description = state['intent']['description']
        self.assertNotIn('Chosen title:', description)
        self.assertEqual(description.count(note), 1)
        self.assertIn(self.turns[-1], description)
        self.assertIn(title, self.guide[0])
        self.assertIn('scaffold --title', self.guide[0])
        self.assertEqual(self.dispatch.call_count, 1)

    def test_core2_hands_long_name_to_writer_without_fixing_launcher_label(self):
        self.check_long_title('core2')

    def test_tab5_hands_long_name_to_writer_without_fixing_launcher_label(self):
        self.check_long_title('p4')

    def test_punctuated_spoken_title_keeps_full_name_and_usable_handheld_label(self):
        self.target = 'core2'
        visit = moon_interview(self.key, self.target, 'Star, Scout')
        self.assertTrue(visit.complete())
        self.calls.records[self.key] = visit
        self.plan = visit.open_idea.copy()
        with patch.object(workshop.os, 'access', return_value=True):
            self.assertEqual(self.build()[1]['phase'], 'workshop-started')
        state = self.progress().read()
        self.assertEqual(state['choices']['title'], 'Star Scout')
        self.assertIn('Chosen title: Star Scout', state['intent']['description'])
        self.assertIn('Full in-game title (data only): "Star, Scout"', state['intent']['description'])
        self.assertEqual(self.dispatch.call_count, 1)

    def test_busy_or_mismatched_calls_keep_the_course_and_the_brief(self):
        original = self.progress().read()
        self.owner_status.return_value['idleForWeekendStart'] = False
        self.assertIn('another task', self.build()[1]['message'])
        self.assertEqual(self.build(idea='Send a racing game')[0], 409)
        self.assertEqual(self.build(target='core2')[0], 409)
        self.assertEqual(self.build(target='s3')[0], 400)
        self.call.phase = 'complete'
        self.assertEqual(self.build()[0], 409)
        self.assertEqual(self.call.open_idea, self.plan)
        self.assertEqual(self.progress().read(), original)
        self.dispatch.assert_not_called()

    def test_first_event_on_an_idle_seat_preserves_unearned_progress_and_normal_creation_gate(self):
        initial = self.progress().read()
        self.assertEqual(self.build()[0], 200)
        p = self.progress()
        self.assertTrue(p.read()['weekendEvent'])
        course = p.course_status()
        self.assertFalse(next(item['unlocked'] for item in course['tutorials'] if item['id'] == 5))
        self.assertTrue(course['studioCreations'][0]['weekendEvent'])
        with self.assertRaisesRegex(ValueError, 'three chapters'):
            p.create_studio(str(uuid.uuid4()), p.read()['revision'])
        event_id = p.studio_creation_id
        p.select_tutorial(1, p.read()['revision'])
        guided = self.progress()
        self.assertEqual(guided.read()['guidedChapters'], initial['guidedChapters'])
        self.assertEqual(guided.read()['learnerId'], initial['learnerId'])
        with self.assertRaisesRegex(ValueError, 'three chapters'):
            guided.create_studio(str(uuid.uuid4()), guided.read()['revision'])
        guided.select_studio(event_id, guided.read()['revision'])
        self.assertEqual(self.progress().studio_creation_id, event_id)

    def test_selected_event_has_an_empty_core2_source_and_rejects_a_renamed_sample(self):
        import core2_mission
        import weekend_native_game as native_game
        state = {'weekendEvent': True, 'gameDevice': 'core2-faces', 'learnerId': str(uuid.uuid4()),
                 'choices': {'title': 'Moon Blocks'}}
        game = self.root/'games'/'moon_blocks'
        with patch.object(core2_mission.owned_commands, 'run') as run:
            core2_mission.scaffold(game, state, None)
            run.assert_not_called()
        source = game/'core2/main/game.cpp'
        self.assertEqual(source.read_text(), native_game.CORE2_STUB)
        with self.assertRaisesRegex(ValueError, 'example game'):
            native_game.require_authored(game, state)
        sample = (native_game.SHARE/'core2-faces/template/main/game.cpp').read_text()
        source.write_text('/* Moon Blocks */'+sample.replace('Star Scout','Moon Blocks').replace('FIND THREE STARS','SAVE THE MOON'))
        with self.assertRaisesRegex(ValueError, 'example game'):
            native_game.require_authored(game, state)
        native_game.require_authored(game, {**state, 'weekendEvent':False})
        import runpy
        tool = native_game.SHARE/'project-skills/core2-faces-game/tools/new_scroller.py'
        starter = runpy.run_path(str(tool))['EMBEDDED']['game.cpp']
        source.write_text(starter.replace('Sky Courier', 'Moon Blocks').replace('0x31f0', '0x1278'))
        with self.assertRaisesRegex(ValueError, 'example game'):
            native_game.require_authored(game, state)
        source.write_text('void game_reset() { reset_falling_crystals(); }')
        native_game.require_authored(game, state)
        core2_mission.scaffold(game, state, None)
        self.assertIn('reset_falling_crystals', source.read_text())

    def test_p4_event_rejects_unchanged_installed_foundations(self):
        import weekend_native_game as native_game
        game = self.root/'moon_blocks'
        (game/'src').mkdir(parents=True)
        src = game/'src'/'moon_blocks.c'
        state = {'weekendEvent':True, 'gameDevice':'tab5'}
        for baseline in (native_game.SHARE/'tutorials/foundations').glob('*/starter.c'):
            with self.subTest(baseline=baseline.parent.name):
                src.write_text(baseline.read_text().replace('@SLUG@', game.name)+'\n// New title\n')
                with self.assertRaisesRegex(ValueError, 'example game'):
                    native_game.require_authored(game, state)
        src.write_text(native_game.P4_STUB.replace('@SLUG@',game.name))
        with self.assertRaisesRegex(ValueError, 'example game'):
            native_game.require_authored(game, state)
        renamed = src.with_name('play.c')
        src.rename(renamed)
        with self.assertRaisesRegex(ValueError, 'example game'):
            native_game.require_authored(game, state)
        renamed.rename(src)
        src.write_text('int rotate_pair(int angle) { return (angle + 1) % 4; }')
        native_game.require_authored(game,state)

    def test_signed_gate_edits_are_reversible_and_idempotent(self):
        from install_weekend_call import PROGRESS_HOOKS, progress_hook
        for name in PROGRESS_HOOKS:
            src = (ROOT/'root/usr/local/lib/codex-tools'/name).read_text()
            base = progress_hook(name, src, undo=True)
            self.assertNotEqual(base, src)
            self.assertEqual(progress_hook(name, base), src)
            self.assertEqual(progress_hook(name, src), src)
            self.assertEqual(progress_hook(name, base, undo=True), base)

    def test_signed_132_writer_upgrade_replaces_the_full_legacy_hook(self):
        from install_weekend_call import PROGRESS_HOOKS, progress_hook
        name = 'studio_prompts.py'
        expected = (ROOT/'root/usr/local/lib/codex-tools'/name).read_text()
        base = progress_hook(name, expected, undo=True)
        anchor = PROGRESS_HOOKS[name][0][0]
        legacy = ("    weekend = ''\n    if state.get('weekendEvent'):\n"
                  "        from weekend_native_game import BUILD_GUIDE\n"
                  "        weekend = BUILD_GUIDE\n" + anchor.replace('return ', 'return weekend + '))
        prior = base.replace(anchor, legacy)
        self.assertNotEqual(prior, base)
        self.assertEqual(progress_hook(name, prior), expected)
        self.assertEqual(progress_hook(name, prior, undo=True), base)
        with self.assertRaisesRegex(ValueError, 'Unexpected Weekend project'):
            progress_hook(name, prior + '\n' + prior)

    def test_installed_managed_call_relay_survives_weekend_upgrade_and_rollback(self):
        from install_weekend_call import progress_hook
        name = 'voice_handoff.py'
        source = (ROOT/'root/usr/local/lib/codex-tools'/name).read_text()
        base = progress_hook(name, source, undo=True)
        # The previous signed point package applies install_codex_call before
        # install_weekend_call, so its observation includes both call paths.
        managed = base.replace(
            "return {'ready': bool(self.active.get(thread)), 'activity': self.activity.snapshot(thread)}",
            "return {'ready': bool(self.active.get(thread)) or bool(managed and managed.get('ready')),\n"
            "                    'activity': self.activity.snapshot(thread)}")
        self.assertNotEqual(managed, base)
        upgraded = progress_hook(name, managed)
        self.assertIn("or bool(managed and managed.get('ready')), 'writerPending': thread in self.builds", upgraded)
        self.assertEqual(progress_hook(name, upgraded), upgraded)
        self.assertEqual(progress_hook(name, upgraded, undo=True), managed)
        self.assertEqual(progress_hook(name, managed, undo=True), managed)

    def test_live_idle_probe_rejects_unready_owners_voice_other_builds_and_pending_questions(self):
        process = Mock()
        process.poll.return_value = None
        relay = voice_handoff.Relay(process)
        request = {'action': 'weekend-desktop-idle'}
        self.assertFalse(relay.request(request)['idleForWeekendStart'])
        relay.initialize_succeeded = relay.initialized_notification = True
        relay.activity = Activity()
        self.assertTrue(relay.request(request)['idleForWeekendStart'])
        relay.active['another-chat'] = 'voice'
        self.assertFalse(relay.request(request)['idleForWeekendStart'])
        relay.active.clear()
        relay.activity.status('another-chat', {'type': 'active', 'activeFlags': []})
        self.assertFalse(relay.request(request)['idleForWeekendStart'])
        relay.activity.status('another-chat', {'type': 'idle'})
        relay.activity.questions['q'] = 'another-chat'
        self.assertFalse(relay.request(request)['idleForWeekendStart'])
        self.assertEqual(relay.request({'action': 'desktop-status'}), {'nativeReady': True})

    def test_failed_writer_can_retry_but_newer_selected_project_is_never_replaced(self):
        self.unlock()
        self.dispatch.side_effect = ValueError('The game chat is still loading.')
        self.assertEqual(self.build()[0], 409)
        p = self.progress()
        saved_id, saved_intent = p.studio_creation_id, p.read()['intent']
        self.assertTrue(saved_intent['confirmed'])
        self.assertEqual(self.call.open_idea, self.plan)
        self.dispatch.side_effect = self.dispatch_idea
        self.assertEqual(self.build()[0], 200)
        self.assertEqual(self.progress().studio_creation_id, saved_id)
        self.assertEqual(self.progress().read()['intent']['id'], saved_intent['id'])
        p.create_studio(str(uuid.uuid4()), p.read()['revision'])
        other = self.progress()
        other.choose('title', 'My other game')
        self.call.workshop_job = None  # Recheck the durable Studio request on a fresh worker.
        self.assertEqual(self.build()[0], 409)
        self.assertEqual(self.progress().studio_creation_id, other.studio_creation_id)
        self.assertEqual(self.progress().read()['choices']['title'], 'My other game')
        self.assertNotIn('intent', self.progress().read())

    def test_late_spoken_corrections_fit_installed_intent_limit(self):
        details = [str(i) + ' falling ' * 60 + ' lavender' for i in range(12)]
        text = workshop.description('p4', self.plan, details)
        self.assertLessEqual(len(text), 2000)
        self.assertEqual(text.count('lavender'), 12)

    def test_native_weekend_writer_works_with_minimized_helper_and_no_shortcut_target(self):
        import os
        import subprocess
        with patch.dict(os.environ, {'CODEX_NATIVE':'true','CODEX_WORKSHOP_LAB':'true'}), \
             patch.object(quick_build, 'app_window', side_effect=subprocess.CalledProcessError(1, 'xdotool')) as find:
            self.assertEqual(self.build()[1]['phase'], 'workshop-started')
            find.assert_not_called()
            self.dispatch.assert_called_once()
            self.assertIsNone(__import__('json').loads(quick_build.STATE.read_text())['windowId'])

    def test_lost_call_resumes_only_saved_selected_confirmed_intent_without_recreating_or_replacing_it(self):
        import os
        import subprocess
        # .28 asked for a visible shortcut window and stopped before creating
        # a thread. Reproduce that precise saved state, including the Core2 target.
        self.target = self.call.target = 'core2'
        with patch.object(workshop.os, 'access', return_value=True), \
             patch.object(quick_build, 'app_window', side_effect=subprocess.CalledProcessError(1, 'xdotool')):
            self.assertEqual(self.build()[0], 409)
        before = self.progress().read()
        self.assertIsNone(before['threadId'])
        self.assertTrue(before['intent']['confirmed'])
        self.assertEqual(before['gameDevice'], 'core2-faces')
        self.calls.records.clear()
        self.assertEqual(self.build(poll=True)[1]['phase'], 'workshop-resumable')
        self.assertEqual(self.progress().read(), before)
        self.assertTrue(self.build(target='p4', poll=True)[1]['requiresInterview'])
        self.assertTrue(self.build(callId=str(uuid.uuid4()), poll=True)[1]['requiresInterview'])
        with patch.object(workshop.os, 'access', return_value=True), \
             patch.dict(os.environ, {'CODEX_NATIVE':'true','CODEX_WORKSHOP_LAB':'true'}), \
             patch.object(quick_build, 'app_window', side_effect=AssertionError('hidden window')):
            self.assertEqual(self.build(idea='Replace it with a racer')[1]['phase'], 'workshop-started')
            self.assertEqual(self.build()[1]['phase'], 'workshop-started')
        now = self.progress().read()
        self.dispatch.assert_called_once()
        self.assertEqual(now['studioCreationId'], before['studioCreationId'])
        self.assertEqual(now['intent']['id'], before['intent']['id'])
        self.assertEqual(now['intent']['description'], before['intent']['description'])
        self.assertNotIn('Replace it with a racer', self.guide[0])

    def test_expired_call_cannot_change_active_creation_even_with_a_previous_confirmed_receipt(self):
        self.unlock()
        self.assertEqual(self.build()[0], 200)
        self.calls.records.clear()
        p = self.progress()
        p.create_studio(str(uuid.uuid4()), p.read()['revision'])
        other = self.progress()
        other.choose('title', 'Other Moon')
        before = other.read()
        status, result = self.build()
        self.assertEqual(status, 409)
        self.assertTrue(result['openWorkshop'])
        self.assertEqual(self.progress().read(), before)
        self.assertEqual(self.dispatch.call_count, 1)

    def test_saved_build_poll_during_sqlite_lock_and_pending_dispatch_never_restarts_writer(self):
        with patch.object(workshop, 'launch', return_value=workshop.unavailable('Writer was unavailable.')):
            self.assertEqual(self.build()[0], 409)
        self.calls.records.clear()
        p = self.progress()
        saved = p.read()['intent']['id']
        delivery = str(uuid.uuid4())
        entered, finish = threading.Event(), threading.Event()
        def delayed(thread, intent):
            p.mark_intent_delivery(intent, 'pending', delivery)
            entered.set()
            finish.wait(8)
            p.mark_intent_delivery(intent, 'delivered', delivery)
            return {'sent': True}
        self.dispatch.side_effect = delayed
        try:
            with p.connect() as con:
                con.execute('BEGIN EXCLUSIVE')
                self.assertEqual(self.build(poll=False)[0], 202)
                self.dispatch.assert_not_called()
            self.assertEqual(self.build(poll=True)[1]['phase'], 'workshop-resumable')
            self.assertEqual(self.build(poll=False)[0], 202)
            self.assertTrue(entered.wait(2))
            with p.connect() as con:
                con.execute('BEGIN EXCLUSIVE')
                self.assertEqual(self.build(poll=True)[0], 202)
                self.assertEqual(self.build(poll=False)[0], 202)
            self.assertEqual(self.build(poll=True)[0], 202)
            self.assertEqual(self.build(target='core2', poll=True)[1]['requiresInterview'], True)
            self.assertEqual(self.build(callId=str(uuid.uuid4()), poll=True)[1]['requiresInterview'], True)
        finally:
            finish.set()
        result=self.build()
        self.assertEqual(result[1]['phase'], 'workshop-started',result)
        self.dispatch.assert_called_once()
        self.assertEqual(p.read()['intent']['id'], saved)

    def test_acknowledged_live_recovery_waits_for_its_admission_slot_before_reporting_started(self):
        with patch.object(workshop,'launch',return_value=workshop.unavailable('Writer was unavailable.')):
            self.assertEqual(self.build()[0],409)
        self.calls.records.clear()
        acknowledged,release=threading.Event(),threading.Event()
        def hold_receipt(thread,intent):
            self.dispatch_idea(thread,intent)
            acknowledged.set()
            release.wait(5)
            return {'sent':True}
        self.dispatch.side_effect=hold_receipt
        try:
            self.assertEqual(self.build(poll=False)[0],202)
            self.assertTrue(acknowledged.wait(2))
            self.assertEqual(self.progress().read()['intent']['delivery']['status'],'delivered')
            self.assertTrue(workshop.ADMISSION.locked())
            self.assertEqual(self.build(poll=True)[0],202)
            self.assertEqual(self.build(poll=False)[0],202)
        finally:
            release.set()
            result=self.build()
        self.assertEqual(result[1]['phase'],'workshop-started',result)
        self.assertTrue(workshop.ADMISSION.acquire(blocking=False))
        workshop.ADMISSION.release()
        self.dispatch.assert_called_once()

    def test_just_finished_live_worker_wins_over_older_pending_sqlite_snapshot(self):
        with patch.object(workshop,'launch',return_value=workshop.unavailable('Writer was unavailable.')):
            self.assertEqual(self.build()[0],409)
        self.calls.records.clear()
        p=self.progress();intent=p.read()['intent']['id'];delivery=str(uuid.uuid4())
        p.mark_intent_delivery(intent,'pending',delivery)
        request=workshop.identities(self.key)[0]
        # Interleave a real delivery commit after recover read the SQLite
        # snapshot, immediately before it sees the completed worker receipt.
        from contextlib import contextmanager
        @contextmanager
        def complete_before_cache_read():
            p.mark_intent_delivery(intent,'delivered',delivery)
            workshop.RECOVERY[request]=workshop.accepted(self.target)
            yield
        with patch.object(workshop,'RECOVERY_LOCK',complete_before_cache_read()):
            result=self.build(poll=True)
        self.assertEqual(result[1]['phase'],'workshop-started',result)
        self.dispatch.assert_not_called()

    def test_pending_dispatch_after_restart_needs_workshop_inspection(self):
        with patch.object(workshop, 'launch', return_value=workshop.unavailable('Writer was unavailable.')):
            self.assertEqual(self.build()[0], 409)
        self.calls.records.clear()
        p = self.progress()
        intent, delivery = p.read()['intent']['id'], str(uuid.uuid4())
        p.mark_intent_delivery(intent, 'pending', delivery)
        for poll in (True, False):
            status, result = self.build(poll=poll)
            self.assertEqual(status, 409)
            self.assertTrue(result['openWorkshop'])
        self.dispatch.assert_not_called()
        p.mark_intent_delivery(intent, 'failed', delivery)
        self.assertEqual(p.read()['intent']['execution']['status'], 'queued')
        self.assertEqual(self.build(poll=True)[1]['phase'], 'workshop-resumable')
        self.dispatch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
