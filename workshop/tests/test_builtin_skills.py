import importlib.machinery
import json
from pathlib import Path
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
installer=importlib.machinery.SourceFileLoader('skills_installer',str(ROOT/'root/usr/local/bin/install-builtin-skills')).load_module()

class SkillSetupTests(unittest.TestCase):
    def test_fresh_core2_skill_includes_both_reviewed_offline_helpers(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            source=ROOT/'root/usr/share/codex-desktop'
            project=root/'project'
            state=root/'state.json'
            installer.install(source,state,root/'profile',project,None)
            target=project/'.agents/skills/core2-faces-game/tools'
            for name in ('new_scroller.py', 'review_motion.py'):
                self.assertEqual((target/name).read_bytes(),
                                 (source/'project-skills/core2-faces-game/tools'/name).read_bytes())
            (target/'review_motion.py').write_text('# local changes')
            installer.install(source,state,root/'profile',project,None)
            self.assertEqual((target/'review_motion.py').read_text(), '# local changes')

    def test_fresh_repeat_upgrade_and_user_edit(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'image';home=root/'profile';project=root/'project';state=home/'state.json'
            skill=source/'project-skills/esp32-webserial/SKILL.md';skill.parent.mkdir(parents=True);skill.write_text('version one')
            (source/'esp-toolchain.json').write_text('{"espIdf":{"version":"5.5.3"}}')
            def install():installer.install(source,state,home,project,None)
            install();target=project/'.agents/skills/esp32-webserial/SKILL.md'
            self.assertEqual(target.read_text(),'version one')
            self.assertEqual(state.stat().st_mode&0o777,0o600)
            first=state.read_bytes();install();self.assertEqual(state.read_bytes(),first)
            skill.write_text('version two');install();self.assertEqual(target.read_text(),'version two')
            target.write_text('user version');skill.write_text('version three');install()
            self.assertEqual(target.read_text(),'user version')
            record=json.loads(state.read_text());self.assertEqual(record['files'][str(target)]['status'],'preserved-user-file')
            self.assertEqual(record['toolchain']['espIdf']['version'],'5.5.3')

    def test_upgrade_exact_previous_image_skill_without_record(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'image';home=root/'home';project=root/'project';state=root/'state.json'
            skill=source/'skills/test/SKILL.md';skill.parent.mkdir(parents=True);skill.write_text('new version')
            target=home/'.codex/skills/test/SKILL.md';target.parent.mkdir(parents=True);target.write_text('old managed version')
            (source/'legacy-skill-hashes.json').write_text(json.dumps({'skills/test/SKILL.md':[installer.digest(target.read_bytes())]}))
            installer.install(source,state,home,project,None)
            self.assertEqual(target.read_text(),'new version')

    def test_preserve_user_symlink_and_invalid_record(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'image';home=root/'home';project=root/'project';state=root/'state.json'
            skill=source/'skills/test/SKILL.md';skill.parent.mkdir(parents=True);skill.write_text('image')
            target=home/'.codex/skills/test/SKILL.md';target.parent.mkdir(parents=True);target.symlink_to(root/'missing')
            installer.install(source,state,home,project,None);self.assertTrue(target.is_symlink())
            state.write_text('bad json')
            with self.assertRaises(json.JSONDecodeError):installer.install(source,state,home,project,None)
            self.assertEqual(state.read_text(),'bad json')

    def test_references_install_upgrade_and_preserve_user_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'image';home=root/'profile';project=root/'project';state=root/'state.json'
            skill=source/'project-skills/tutorial-studio';(skill/'references/nested').mkdir(parents=True)
            (skill/'SKILL.md').write_text('skill')
            reference=skill/'references/nested/workflow.md';reference.write_text('first guide')
            installer.install(source,state,home,project,None)
            target=project/'.agents/skills/tutorial-studio/references/nested/workflow.md'
            self.assertEqual(target.read_text(),'first guide')
            first=state.read_bytes();installer.install(source,state,home,project,None);self.assertEqual(state.read_bytes(),first)
            reference.write_text('updated guide');installer.install(source,state,home,project,None);self.assertEqual(target.read_text(),'updated guide')
            target.write_text('learner changes');reference.write_text('third guide');installer.install(source,state,home,project,None)
            self.assertEqual(target.read_text(),'learner changes')
            record=json.loads(state.read_text())['files'][str(target)]
            self.assertEqual(record['name'],'tutorial-studio');self.assertEqual(record['status'],'preserved-user-file')

    def test_references_preserve_linked_parent_and_do_not_copy_source_links(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'image';home=root/'profile';project=root/'project';state=root/'state.json'
            skill=source/'project-skills/tutorial-studio';(skill/'references').mkdir(parents=True)
            (skill/'SKILL.md').write_text('skill');(skill/'references/workflow.md').write_text('image guide')
            (skill/'references/linked.md').symlink_to(root/'outside.md');(root/'outside.md').write_text('outside')
            target=project/'.agents/skills/tutorial-studio';target.mkdir(parents=True)
            outside=root/'unrelated';outside.mkdir();(outside/'workflow.md').write_text('user guide')
            (target/'references').symlink_to(outside,target_is_directory=True)
            installer.install(source,state,home,project,None)
            self.assertEqual((outside/'workflow.md').read_text(),'user guide');self.assertFalse((outside/'linked.md').exists())
            self.assertTrue((target/'references').is_symlink())
            record=json.loads(state.read_text())['files']
            self.assertEqual(record[str(target/'references/workflow.md')]['status'],'preserved-user-file')
            self.assertNotIn(str(target/'references/linked.md'),record)

if __name__=='__main__':unittest.main()
