from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'native/station'))
import weekend_audio as audio
import install_microphone_default as installer


class MicrophoneDefaults(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.marker=Path(tmp.name)/'learner'/'state'
        self.device={'name':'alsa_input.internal','mute':True,'state':'SUSPENDED',
                     'properties':{'device.api':'alsa','device.bus':'pci','device.class':'sound'},
                     'active_port':'analog-input-internal-mic','ports':[
                         {'name':'analog-input-internal-mic','availability':'availability unknown'}]}
        self.default=self.device['name']
        self.streams=''
        self.calls=[]
        pulse=patch.object(audio,'_pulse',side_effect=self.pulse)
        pulse.start();self.addCleanup(pulse.stop)

    def pulse(self,*args):
        self.calls.append(args)
        if args==('get-default-source',):
            return self.default
        if args==('-f','json','list','sources'):
            return json.dumps([self.device])
        if args==('list','short','source-outputs'):
            return self.streams
        if args==('set-source-mute',self.device['name'],'0'):
            self.device['mute']=False
            return ''
        if args==('get-source-mute',self.device['name']):
            return 'Mute: yes' if self.device['mute'] else 'Mute: no'
        self.fail('Unrecognized Pulse operation '+str(args))

    def test_first_upgrade_unmutes_only_the_idle_physical_default_then_respects_later_mutes(self):
        self.assertTrue(audio.initialize_microphone(self.marker))
        self.assertFalse(self.device['mute'])
        self.assertIn(('set-source-mute','alsa_input.internal','0'),self.calls)
        self.calls.clear()
        self.device['mute']=True
        self.assertTrue(audio.initialize_microphone(self.marker))
        self.assertEqual(self.calls,[])
        with self.assertRaises(audio.MicrophoneMuted):
            audio.check_call_microphone()
        self.assertTrue(self.device['mute'])
        self.device['mute']=False
        audio.check_call_microphone()
        self.assertFalse(any(cmd[0].startswith('set-') for cmd in self.calls))

    def test_upgrade_defers_while_a_stream_is_open_or_a_port_is_unavailable(self):
        self.streams='1 2 3 protocol-native.c s16le 1ch 48000Hz'
        self.assertFalse(audio.initialize_microphone(self.marker))
        self.streams=''
        self.device['ports'][0]['availability']='not available'
        self.assertFalse(audio.initialize_microphone(self.marker))
        self.assertTrue(self.device['mute'])
        self.device['ports'][0]['availability']='available'
        self.assertTrue(audio.initialize_microphone(self.marker))
        self.assertFalse(self.device['mute'])

    def test_preserves_dell_hardware_privacy_switch(self):
        wmi=self.marker.parent/'wmi'
        state=wmi/'physical'/'dell_privacy_current_state'
        state.parent.mkdir(parents=True)
        state.write_text('[Microphone] [muted]\n[Camera Shutter] [unmuted]\n')
        blocked=audio.input_blocked
        with patch.object(audio,'input_blocked',side_effect=lambda source:blocked(source,wmi)):
            self.assertFalse(audio.initialize_microphone(self.marker))
            with self.assertRaises(audio.MicrophoneMuted):
                audio.check_call_microphone()
            state.write_text('[Microphone] [unmuted]\n[Camera Shutter] [muted]\n')
            self.assertTrue(audio.initialize_microphone(self.marker))
            self.assertFalse(self.device['mute'])

    def test_virtual_and_missing_inputs_are_never_changed(self):
        for target in ('speaker.monitor','auto_null','virtual_microphone'):
            self.default=target
            self.device.update(name=target,properties={'device.class':'filter'})
            self.assertFalse(audio.initialize_microphone(self.marker))
            audio.check_call_microphone()
        with patch.object(audio,'_pulse',side_effect=subprocess.TimeoutExpired('pactl',2)):
            self.assertFalse(audio.initialize_microphone(self.marker))
            audio.check_call_microphone()
        self.assertFalse(any(cmd[0].startswith('set-') for cmd in self.calls))


class InstallMicrophoneDefaults(unittest.TestCase):
    def test_point_upgrade_is_reversible_and_preserves_other_installed_changes(self):
        canonical={installer.LOGIN:(ROOT/'native/workshop-session').read_text(),
                   installer.TOOLS/'native_desktop.py':(ROOT/'native/native_desktop.py').read_text(),
                   installer.TOOLS/'workshop_flow.py':(ROOT/'root'/installer.TOOLS/'workshop_flow.py').read_text()}
        with tempfile.TemporaryDirectory() as workspace:
            root=Path(workspace)
            panel=root/installer.CONTROLS
            panel.parent.mkdir(parents=True)
            latest=(ROOT/'native/native-controls.js').read_text()
            panel.write_text(installer.controls(latest,undo=True))
            for dest,(new,*old) in installer.HOOKS.items():
                text=canonical[dest]
                source=text.replace(new,old[0]) if new in text else text.replace(old[-1],old[0])
                (root/dest).parent.mkdir(parents=True,exist_ok=True)
                (root/dest).write_text(source+'\n# Seat-specific note\n')
            before={dest:(root/dest).read_text() for dest in installer.HOOKS}
            installer.install(root,undo=True)
            self.assertEqual(before,{dest:(root/dest).read_text() for dest in installer.HOOKS})
            installer.install(root)
            installer.install(root)
            self.assertEqual(panel.read_text(),latest)
            for dest,(new,*_) in installer.HOOKS.items():
                changed=(root/dest).read_text()
                self.assertIn(new,changed)
                self.assertIn('# Seat-specific note',changed)
            installer.install(root,undo=True)
            self.assertEqual(panel.read_text(),installer.controls(latest,undo=True))
            self.assertEqual(before,{dest:(root/dest).read_text() for dest in installer.HOOKS})
