"""Upgrade the stock arcade skills while preserving learner edits and symlinks."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'native/station'))
import install_build_guidance as guidance


class InstalledArcadeSkills(unittest.TestCase):
    def test_weekend_policy_replaces_legacy_boilerplate_without_duplication(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            paths = [root / base / 'AGENTS.md' for base in (guidance.PROJECT, guidance.WORKSPACE)]
            for path in paths:
                path.parent.mkdir(parents=True)
                path.write_text('# My game\n\n## Workshop game builds\n\n' + guidance.OLD_POLICY + '\n')
            guidance.install(root)
            for path in paths:
                self.assertEqual(path.read_text(), '# My game\n\n## Workshop game builds\n\n' + guidance.POLICY + '\n')
            self.assertIn('codingSettings for the lead, workers and repairs', guidance.POLICY)
            self.assertIn('In the regular Workshop, build, remix, and repair games with gpt-6.2-sol at xhigh', guidance.POLICY)
            self.assertEqual(guidance.install(root), [])

    def test_shipped_skills_keep_their_signed_content_after_reconfiguration(self):
        stock = Path(__file__).resolve().parents[1] / 'root' / guidance.SHARE / 'project-skills'
        for name in guidance.QUALITY_SKILLS:
            with self.subTest(skill=name):
                text = (stock / name).read_text()
                self.assertNotIn(guidance.OLD_POLICY, text)
                self.assertEqual(guidance.upgrade(text), text)
        self.assertIn(guidance.POLICY, (stock / 'tutorial-studio/references/workflow.md').read_text())

    def test_weekend_update_provisions_missing_skills_without_creating_checkouts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            package = root / guidance.PACKAGED_SKILLS
            master = root / guidance.SHARE / 'project-skills'
            master.parent.mkdir(parents=True)
            learner = root / guidance.WORKSPACE
            learner.mkdir(parents=True)
            expected = {'tutorial-studio/SKILL.md', 'tutorial-studio/references/workflow.md',
                        'tutorial-studio/references/production-plan.md', 'core2-faces-game/SKILL.md',
                        'core2-faces-game/tools/new_scroller.py', 'core2-faces-game/tools/review_motion.py',
                        'esp32-make-game/SKILL.md', 'esp32-make-game/references/audio-and-services.md'}
            self.assertTrue(expected.issubset(guidance.QUALITY_SKILLS))
            for name in expected:
                (package / name).parent.mkdir(parents=True, exist_ok=True)
                (package / name).write_text('shipped ' + name)
            guidance.install(root)
            for name in expected:
                for base in (master, learner / '.agents/skills'):
                    self.assertEqual((base / name).read_text(), 'shipped ' + name)
            self.assertFalse((root / guidance.PROJECT).exists())
            self.assertEqual(guidance.install(root), [])

    def test_core2_tools_remain_python_source_and_respect_local_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            package = root / guidance.PACKAGED_SKILLS
            stock = root / guidance.SHARE / 'project-skills'
            built_in = root / guidance.PROJECT / '.agents/skills'
            learner = root / guidance.WORKSPACE / '.agents/skills'
            for base in (stock, built_in, learner):
                base.mkdir(parents=True)
            for name in guidance.CORE2_TOOLS:
                tool = package / name
                tool.parent.mkdir(parents=True, exist_ok=True)
                tool.write_text('# ' + guidance.OLD_POLICY + '\nprint("first")\n')
            guidance.install(root)
            self.assertEqual(guidance.install(root), [])
            for name in guidance.CORE2_TOOLS:
                for base in (stock, built_in, learner):
                    self.assertEqual((base / name).read_bytes(), (package / name).read_bytes())
                (package / name).write_text('print("next")\n')
            edited = learner / guidance.CORE2_TOOLS[0]
            edited.write_text('print("local")\n')
            guidance.install(root)
            self.assertEqual(edited.read_text(), 'print("local")\n')
            for name in guidance.CORE2_TOOLS:
                for base in (stock, built_in, learner):
                    if base / name != edited:
                        self.assertEqual((base / name).read_bytes(), (package / name).read_bytes())

    def test_missing_skills_do_not_follow_linked_or_obstructed_agents_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            candidate = root / guidance.PACKAGED_SKILLS / guidance.WEEKEND_SKILLS[0]
            candidate.parent.mkdir(parents=True)
            candidate.write_text('new guide')
            linked = root / guidance.WORKSPACE / '.agents'
            linked.parent.mkdir(parents=True)
            outside = root / 'private'
            outside.mkdir()
            linked.symlink_to(outside, target_is_directory=True)
            blocked = root / guidance.PROJECT / '.agents'
            blocked.parent.mkdir(parents=True)
            blocked.write_text('keep me')
            guidance.install(root)
            self.assertEqual(list(outside.iterdir()), [])
            self.assertEqual(blocked.read_text(), 'keep me')

    def test_existing_workspace_is_updated_selectively_and_idempotently(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            master = root / guidance.SHARE / 'project-skills'
            package = root / guidance.PACKAGED_SKILLS
            learner = root / guidance.WORKSPACE / '.agents/skills'
            template = root / guidance.PROJECT / '.agents/skills'
            for base in (package, master, learner, template):
                base.mkdir(parents=True)
            for name in guidance.QUALITY_SKILLS:
                for base, text in ((package, 'new stock'), (master, 'old stock'),
                                   (learner, 'old stock'), (template, 'old stock')):
                    (base / name).parent.mkdir(parents=True, exist_ok=True)
                    (base / name).write_text(text)
            changed, customized, missing, link = [learner / name for name in guidance.QUALITY_SKILLS[:4]]
            customized.write_text('learner design')
            note = learner / 'tutorial-studio/SKILL.md'
            note.write_bytes(b'own notes\xff')
            missing.unlink()
            outside = root / 'private.txt'
            outside.write_text('untouched')
            link.unlink()
            link.symlink_to(outside)
            guidance.install(root)
            self.assertEqual(changed.read_text(), 'new stock')
            self.assertEqual(missing.read_text(), 'new stock')
            self.assertEqual(customized.read_text(), 'learner design')
            self.assertEqual(note.read_bytes(), b'own notes\xff')
            self.assertTrue(link.is_symlink())
            self.assertEqual(outside.read_text(), 'untouched')
            for name in guidance.QUALITY_SKILLS:
                self.assertEqual((template / name).read_text(), 'new stock')
                self.assertEqual((master / name).read_text(), 'new stock')
            self.assertEqual(guidance.install(root), [])
