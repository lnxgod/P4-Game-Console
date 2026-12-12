"""The instructor sets a local Weekend writer for future games only."""
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import test_weekend_projects as fixtures
import missions
import quick_build
import studio_prompts
import voice_handoff
import weekend_author
import weekend_model as writer
import weekend_original
import weekend_preview
import weekend_workshop


STATION = 'a' * 32
ASTRA = 'gpt-6.3-astra'
SOL = 'gpt-6.2-sol'
ASTRA_SETTINGS = {'model':ASTRA, 'effort':'high', 'serviceTier':'fast'}
SOL_SETTINGS = {'model':SOL, 'effort':'xhigh', 'serviceTier':'fast'}


def model_row(name, effort):
    return {'model':name, 'supportedReasoningEfforts':[{'reasoningEffort':effort}],
            'serviceTiers':[{'id':'priority'}]}


class WeekendModel(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name)
        self.replace(writer, 'ENROLLMENT', directory/'station.json')
        self.replace(writer, 'PREFERENCE', directory/'choice')
        self.replace(weekend_workshop, 'WRITER_LOCK', directory/'writer.lock')
        writer.ENROLLMENT.write_text(json.dumps({'state':'approved', 'stationId':STATION}))

    def replace(self, module, name, value):
        change = patch.object(module, name, value)
        self.addCleanup(change.stop)
        return change.start()

    def test_stale_socket_and_damaged_preference_do_not_block_recovery(self):
        writer.PREFERENCE.write_bytes(b'unknown\xff')
        self.assertEqual(writer.settings(), SOL_SETTINGS)
        self.replace(writer, 'catalog', Mock(return_value=('0.177.3',{ASTRA,SOL})))
        self.replace(voice_handoff, 'relay_paths', Mock(return_value=['stale','owner']))
        idle = {'nativeReady':True, 'idleForWeekendStart':True}
        exchange = self.replace(voice_handoff, 'exchange', Mock(side_effect=[ConnectionRefusedError(),idle]))
        self.assertFalse(writer.manage(STATION)['busy'])
        exchange.side_effect = [FileNotFoundError(),ConnectionRefusedError()]
        self.assertEqual(writer.manage(STATION,ASTRA,'default'), {'error':'busy'})
        self.assertEqual(writer.save(STATION,ASTRA,'default'), 'saved')
        self.assertEqual(writer.settings(), ASTRA_SETTINGS)

    def test_only_current_enrolled_station_can_compare_and_swap(self):
        self.assertEqual(writer.settings(), SOL_SETTINGS)
        for station,choice,expected in [('b'*32,ASTRA,'default'), (STATION,ASTRA,'?'),
                                        (STATION,'unlisted','default'), (STATION,[],SOL)]:
            with self.subTest(choice=choice):
                self.assertEqual(writer.save(station,choice,expected), 'invalid')
                self.assertFalse(writer.PREFERENCE.exists())
        self.assertEqual(writer.save(STATION,ASTRA,'default'), 'saved')
        self.assertEqual(writer.PREFERENCE.stat().st_mode & 0o777, 0o644)
        self.assertEqual(writer.save(STATION,SOL,'default'), 'changed')
        self.assertEqual(writer.settings(), ASTRA_SETTINGS)
        writer.ENROLLMENT.write_text(json.dumps({'state':'pending', 'stationId':STATION}))
        self.assertEqual(writer.save(STATION,'default',ASTRA), 'invalid')
        self.assertEqual(writer.manage(STATION), {'error':'identity'})
        self.assertEqual(writer.settings(), ASTRA_SETTINGS)

    def test_inventory_filters_hidden_wrong_effort_slow_and_unknown_models(self):
        astra = model_row(ASTRA,'high')
        sol = model_row(SOL,'xhigh')
        self.assertEqual(writer.eligible([astra, sol]), {ASTRA, SOL})
        self.assertFalse(writer.eligible([
            dict(astra, hidden=True), dict(sol, serviceTiers=[{'id':'standard'}]),
            model_row(SOL,'high'), model_row('unknown','high'), {},
        ]))

    def test_astra_requires_compatible_matching_binaries_and_signed_in_inventory(self):
        rows = [model_row(ASTRA,'high'), model_row(SOL,'xhigh')]
        for bundled,stable,account,expected in (
            ('0.177.3','0.177.3','chatgpt',{ASTRA,SOL}),
            ('0.177.3','0.177.1','chatgpt',{SOL}),
            ('0.176.0','0.176.0','chatgpt',{SOL}),
            ('0.177.3','0.177.3','apiKey',set()),
        ):
            with self.subTest(bundled=bundled, stable=stable, account=account):
                api = Mock()
                api.rpc.side_effect = [{}, {'account':{'type':account}}, {'data':rows}]
                versions = ['codex-cli '+v+'\n' for v in (bundled,stable)]
                with patch.object(quick_build,'AppServer',return_value=api), \
                        patch.object(quick_build,'ROOT', quick_build.ROOT), \
                        patch.object(writer.subprocess,'check_output',side_effect=versions):
                    self.assertEqual(writer.catalog(), (bundled,expected))
                api.close.assert_called_once()
                methods = [call.args[0] for call in api.rpc.call_args_list]
                self.assertEqual(methods, ['initialize','account/read'] + (['model/list'] if expected else []))

    def test_manager_refuses_unavailable_stale_and_busy_writes_then_verifies_reset(self):
        available = {ASTRA,SOL}
        self.replace(writer, 'catalog', Mock(return_value=('0.177.3',available)))
        self.replace(voice_handoff, 'relay_paths', Mock(return_value=['owner']))
        relay = self.replace(voice_handoff, 'exchange', Mock(return_value={
            'nativeReady':True,'idleForWeekendStart':True}))

        def privileged(args, **kwargs):
            self.assertEqual(args[:5], ['/usr/bin/sudo','-n','/usr/bin/python3','-IB',
                                        str(Path(writer.__file__).resolve())])
            self.assertEqual(args[5:7], ['save',STATION])
            return writer.save(*args[6:])+'\n'

        invoke = self.replace(writer.subprocess, 'check_output', Mock(side_effect=privileged))
        self.assertEqual(writer.manage(STATION), {
            'choice':'default', 'busy':False, 'available':sorted(available), 'version':'0.177.3'})
        for choice,expected,error in [('bogus','default','invalid'), (ASTRA,SOL,'changed'),
                                      ('gpt-6.1-sol','default','unavailable')]:
            self.assertEqual(writer.manage(STATION,choice,expected), {'error':error})
        with weekend_workshop.writer_slot():
            self.assertTrue(writer.manage(STATION)['busy'])
            self.assertEqual(writer.manage(STATION,ASTRA,'default'), {'error':'busy'})
        relay.return_value['idleForWeekendStart'] = False
        self.assertEqual(writer.manage(STATION,ASTRA,'default'), {'error':'busy'})
        invoke.assert_not_called()
        relay.return_value['idleForWeekendStart'] = True
        self.assertEqual(writer.manage(STATION,ASTRA,'default')['choice'], ASTRA)
        self.assertEqual(writer.settings(), ASTRA_SETTINGS)
        available.remove(ASTRA)
        self.assertEqual(writer.manage(STATION)['choice'], ASTRA)
        self.assertEqual(writer.manage(STATION,'default',ASTRA)['choice'], 'default')
        self.assertEqual(invoke.call_count, 2)
        self.assertFalse(writer.PREFERENCE.exists())
        self.assertEqual(writer.settings(), SOL_SETTINGS)

    def test_handheld_revisions_pin_a_fresh_model_in_the_real_studio_dispatch(self):
        for target,mode,initial,changed in [('core2','remix',ASTRA_SETTINGS,SOL_SETTINGS),
                                           ('p4','features',SOL_SETTINGS,ASTRA_SETTINGS)]:
            with self.subTest(target=target, mode=mode):
                seat = fixtures.ProjectTests()
                seat.setUp()
                try:
                    if initial == ASTRA_SETTINGS:
                        writer.PREFERENCE.write_text(ASTRA)
                    else:
                        writer.PREFERENCE.unlink(missing_ok=True)
                    parent,game,_,_ = seat.seed(target)
                    state = parent.read()
                    writer.PREFERENCE.write_text(changed['model'])
                    self.assertEqual(studio_prompts.model_settings(state,building=True), initial)
                    with patch.object(missions,'Progress',return_value=parent):
                        resolve = weekend_preview.relay_settings
                        self.assertEqual(resolve(state['threadId'],studio_prompts.model_settings), initial)
                        self.assertNotIn('serviceTier',resolve('other',studio_prompts.model_settings))
                    call,_,_ = seat.follow(game,mode)
                    updated = seat.progress().read()
                    self.assertNotEqual(updated['intent']['id'], state['intent']['id'])
                    self.assertEqual(updated['weekendWriter'],
                                     {'intentId':updated['intent']['id'],'choice':changed['model']})
                    writer.PREFERENCE.write_text(initial['model'])
                    seat.follow(game,mode,call)
                    self.assertEqual(seat.dispatch.call_count, 2)
                    self.assertEqual(studio_prompts.model_settings(updated,building=True), changed)
                    for guide,want in zip(seat.guide,[initial,changed]):
                        settings = json.loads(guide.rsplit('\n',1)[-1])['codingSettings']
                        self.assertEqual(settings,want)
                        self.assertIn(f"Use {want['model']} at {want['effort']} effort",guide)
                        config = studio_prompts.workshop_agent_config(settings)
                        self.assertEqual(config['agents.default_subagent_model'],want['model'])
                        self.assertEqual(config['agents.default_subagent_reasoning_effort'],want['effort'])
                        self.assertTrue(config['features.fast_mode'])
                finally:
                    seat.doCleanups()

    def test_keyboard_design_repair_review_share_one_model_then_next_build_uses_default(self):
        writer.PREFERENCE.write_text(ASTRA)
        design = {'title':'Night Sky', 'goal':'Find the moon', 'controls':'Arrows',
                  'source':'sky()', 'solution':'KeyA'}
        review = {'verdict':'matches','reason':'The moon was found.'}
        responses = iter([design,design,review,design,review])

        @contextmanager
        def fake_cli(args, *, cwd, **kwargs):
            writer.PREFERENCE.unlink(missing_ok=True)
            (cwd/'design.json').write_text(json.dumps(next(responses)))
            child = Mock(returncode=0)
            child.communicate.return_value = (b'',None)
            yield child

        checks = [{'passed':False,'error':'Try another move.'}, {'passed':True}, {'passed':True}]
        with patch.object(weekend_author,'native_cli',return_value='codex'), \
                patch.object(weekend_author,'read_skill',side_effect=lambda name:name), \
                patch.object(weekend_author.subprocess,'Popen',side_effect=fake_cli) as spawn, \
                patch.object(weekend_original,'simulate',side_effect=checks):
            first = weekend_original.author('Night sky','Find the moon')['author']
            second = weekend_original.author('Night sky','Find the moon')['author']
        self.assertEqual(spawn.call_count,5)
        for call,want in zip(spawn.call_args_list,[ASTRA_SETTINGS]*3+[SOL_SETTINGS]*2):
            args = call.args[0]
            self.assertEqual(args[args.index('--model')+1],want['model'])
            self.assertIn('model_reasoning_effort='+json.dumps(want['effort']),args)
            self.assertIn('service_tier="priority"',args)
            self.assertIn('features.fast_mode=true',args)
        for result,want in [(first,ASTRA_SETTINGS),(second,SOL_SETTINGS)]:
            self.assertEqual(result['model'],want['model'])
            self.assertEqual(result['reasoningEffort'],want['effort'])
            self.assertEqual(result['workerEfforts'],{
                weekend_original.SKILL:want['effort'],weekend_original.REVIEW_SKILL:want['effort']})
