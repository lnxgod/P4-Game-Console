"""Migrate Workshop-owned routing instructions for both clean installs and existing projects."""
import argparse
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

SHARE = Path('usr/share/codex-desktop')
PROJECT = Path('opt/builtin-projects/P4-Game-Console')
WORKSPACE = Path('workspace/P4-Game-Console')
PACKAGED_SKILLS = Path('usr/share/gamechangers-station/quality-skills')
# These were present on the image but missing from the point-update payload
# before 1.1.33. Keep them separate for verification of signed older archives.
WEEKEND_SKILLS = (
    'tutorial-studio/SKILL.md',
    'tutorial-studio/references/foundations.md',
    'tutorial-studio/references/workflow.md',
    'esp32-add-game/SKILL.md',
    'esp32-game-art/SKILL.md',
    'esp32-make-game/SKILL.md',
    'esp32-make-game/references/audio-and-services.md',
    'esp32-test-game/SKILL.md',
)
# Ship the Core2 tools through the same stock-only update as the skill.
# Keep Python source out of SKILLS, which is patched as coaching prose.
CORE2_TOOLS = (
    'core2-faces-game/tools/new_scroller.py',
    'core2-faces-game/tools/review_motion.py',
)
QUALITY_SKILLS = (
    'esp32-setup/SKILL.md',
    'esp32-setup/references/tab5-storage.md',
    'core2-faces-game/SKILL.md',
    'tab5-arcade-design/SKILL.md',
    'tab5-arcade-design/references/restricted-workshop.md',
    'tab5-arcade-design/references/starter-patterns.md',
    'tab5-cartridge-assets/SKILL.md',
    'tab5-cartridge-assets/references/packing.md',
    'tutorial-studio/references/production-plan.md',
    *WEEKEND_SKILLS,
    *CORE2_TOOLS,
)
OLD_POLICY = ('Build, remix, and repair games with gpt-6.2-sol at xhigh reasoning. '
              'Give each game-building worker the same model and effort. '
              'If Sol is unavailable, keep the project and tell the instructor.')
POLICY = ('For Weekend, use the supplied codingSettings for the lead, workers and repairs. '
          'In the regular Workshop, build, remix, and repair games with gpt-6.2-sol at xhigh reasoning. '
          'Give each game-building worker the same model and effort. '
          'If the selected model is unavailable, keep the project and tell the instructor.')
OLD_BREAK_LINES = (
    'Say a brief transition before handing off: “I have your plan. I’m going to build it now. Let’s take a movement break with your instructor.”',
    'A short transition can be: “I have your plan. I\'ll build it now. Time for a movement break with your instructor.”',
)
BUILD_TRANSITION = ('When the child confirms, hand their plan to the coding worker immediately. '
                    'Wait for a successful workshop-mission begin-build before saying the game is building. '
                    'Workshop ends the call and invites the child to move with their instructor once the build starts.')
SKILLS = (
    'project-skills/core2-faces-game/SKILL.md',
    'project-skills/esp32-add-game/SKILL.md',
    'project-skills/esp32-controllers/SKILL.md',
    'project-skills/esp32-elecrow-screen/SKILL.md',
    'project-skills/esp32-elecrow-sound/SKILL.md',
    'project-skills/esp32-elecrow-test/SKILL.md',
    'project-skills/esp32-fix-console/SKILL.md',
    'project-skills/esp32-fix-console/references/workflow.md',
    'project-skills/esp32-game-art/SKILL.md',
    'project-skills/esp32-make-game/SKILL.md',
    'project-skills/esp32-multiplayer/SKILL.md',
    'project-skills/esp32-preview/SKILL.md',
    'project-skills/esp32-preview/references/visual-review.md',
    'project-skills/esp32-setup/SKILL.md',
    'project-skills/esp32-start/SKILL.md',
    'project-skills/esp32-test-game/SKILL.md',
    'project-skills/esp32-waveshare-screen/SKILL.md',
    'project-skills/esp32-waveshare-sound/SKILL.md',
    'project-skills/esp32-waveshare/SKILL.md',
    'project-skills/esp32-webserial/SKILL.md',
    'project-skills/mission-one/SKILL.md',
    'project-skills/tab5-arcade-design/SKILL.md',
    'project-skills/tab5-arcade-design/references/restricted-workshop.md',
    'project-skills/tab5-cartridge-assets/SKILL.md',
    'project-skills/tutorial-studio/SKILL.md',
    'project-skills/tutorial-studio/references/production-plan.md',
    'project-skills/tutorial-studio/references/workflow.md',
    'skills/webserial-esp32/SKILL.md',
)
COURSES = [f'tutorials/coaching/tutorial-{n}.txt' for n in range(1,6)] + [f'tutorials/coaching/chapter-{n}.txt' for n in range(1,4)]
PROMPTS = ['quick-build-worker.txt','quick-build-prompt.txt','quick-build-remix-prompt.txt']
PROJECT_FILES = [Path('AGENTS.md')] + [Path('.agents/skills')/Path(s).relative_to('project-skills') for s in SKILLS if s.startswith('project-skills/')]
FILES = [SHARE/p for p in (*SKILLS,*COURSES,*PROMPTS)] + [base/p for base in (PROJECT,WORKSPACE) for p in PROJECT_FILES]


def upgrade(text, project_rules=False):
    # Replace known routing guidance only. Leave the project's own device, art, sound and playtest rules intact.
    text = text.replace(OLD_POLICY, POLICY)
    for old in OLD_BREAK_LINES:
        text = text.replace(old, BUILD_TRANSITION)
    result=[]
    for line in text.splitlines(keepends=True):
        if line.startswith(('Honor the saved helper mode for the coordinator', 'Astra is only a temporary repair tool',
                            'Use the saved Workshop coding settings for the coordinator', 'Use the saved Fast or Smarter mode from Workshop status')):
            line = POLICY + '\n'
        else:
            line = line.replace('say “Plug it in and choose Test game on device.”',
                                'say “Plug it in and choose Install game on Tab5” for a big-screen game, or “Plug it in and choose Install game on Core2” for a little gamepad game.')
            line = line.replace('use **Test game on device** for the current checked version.',
                                'use **Install game on Core2** for the current checked version.')
            line = line.replace('show the child **Test game on device** in the Workshop.',
                                'show the child **Install game on Tab5** or **Install game on Core2** beside the Workshop play action, according to their selected handheld.')
            line = line.replace('saved helper settings and the earned Astra unlock','Sol xhigh game-building settings')
            line = line.replace('GPT-6.2 Sol as the default','GPT-6.2 Sol at extra-high reasoning for game builds')
            line = line.replace(', and bounded Astra repair only for a concrete failure', ', and verified repairs')
            line = line.replace('GPT-6.2 Sol defaults, bounded repair','GPT-6.2 Sol at extra-high reasoning, bounded repair')
            line = line.replace('Use the selected GPT-6.2 Sol coding model, with high effort for coordinator design, implementation and integration.',
                                'Use GPT-6.2 Sol at extra-high reasoning for design, implementation, and integration.')
            line = line.replace('fast service tier for both coding presets. Fast uses Terra ultra and Smarter uses Sol xhigh.',
                                'the fast service tier for game builds with GPT-6.2 Sol at extra-high reasoning.')
            line = re.sub(r'Use the saved Fast \(Terra\) or Smarter \(Sol\).*?return to the selected helper mode\.',POLICY,line)
            line = re.sub(r'GPT-6\.2 Sol is the default; Astra .*?task only\.', POLICY,line)
            line = re.sub(r'The saved Fast or Smarter mode sets .*?return to the selected helper mode\.',POLICY,line)
            line = re.sub(r'Use the saved Fast or Smarter mode and .*?unperformed model switch\.',POLICY,line)
            line = re.sub(r'Use verified available GPT-6\.2 Sol by default; .*?verified available\.',POLICY,line)
        result.append(line)
    value = ''.join(result)
    if project_rules and POLICY not in value:
        value = value.rstrip() + '\n\n## Workshop game builds\n\n' + POLICY + '\n'
    return value


def patch(root, paths):
    changed=[]
    for relative in paths:
        target = root / relative
        if not target.is_file() or target.resolve()!=target or target.stat().st_size>1024*1024:
            continue
        # Signed course revisions are a read-only bind mount. Their publisher supplies new coaching.
        if relative.is_relative_to(SHARE/'tutorials') and os.statvfs(target).f_flag & os.ST_RDONLY:
            continue
        original=target.read_bytes()
        try:
            text = original.decode()
        except UnicodeDecodeError:
            if relative.is_relative_to(WORKSPACE):
                continue  # A learner's non-UTF-8 note must not block the station update.
            raise
        new=upgrade(text, relative.name=='AGENTS.md').encode()
        if new==original:
            continue
        meta=target.stat()
        with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as temp:
            try:
                temp.write(new)
                temp.flush()
                if os.geteuid()==0:
                    os.fchown(temp.fileno(),meta.st_uid,meta.st_gid)
                os.fchmod(temp.fileno(),stat.S_IMODE(meta.st_mode))
                os.replace(temp.name,target)
            finally:
                Path(temp.name).unlink(missing_ok=True)
        changed.append(relative)
    return changed


def update_stock_skills(root, destination):
    base = root / destination
    # A project may already exist before the first login provisions its skills.
    # Never create the checkout itself or follow a learner's linked directory.
    project = base.parent if destination == SHARE / 'project-skills' else base.parent.parent
    if not project.is_dir() or project.resolve() != project:
        return []
    changed = []
    for name in QUALITY_SKILLS:
        candidate = root / PACKAGED_SKILLS / name
        if not candidate.is_file():
            continue
        new = candidate.read_bytes()
        target = base / name
        folders = (p for p in target.parents if p.is_relative_to(project))
        if any(p.is_symlink() or (p.exists() and not p.is_dir()) for p in folders):
            continue
        if target.is_symlink() or (target.exists() and not target.is_file()):
            continue
        old_stock = root / SHARE / 'project-skills' / name
        current = target.read_bytes() if target.exists() else None
        if current == new:
            continue
        if current is not None and target != old_stock:
            if not old_stock.is_file() or current != old_stock.read_bytes():
                continue  # Keep a locally edited project skill.
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
            try:
                temp.write(new)
                temp.flush()
                os.fchmod(temp.fileno(), 0o644)
                os.replace(temp.name, target)
            finally:
                Path(temp.name).unlink(missing_ok=True)
        changed.append(target.relative_to(root))
    return changed


def update_workspace(root):
    return (patch(root, [p for p in FILES if p.is_relative_to(WORKSPACE)])
            + update_stock_skills(root, WORKSPACE / '.agents/skills'))


def install(root):
    root=Path(root).resolve()
    # Post-install runs as root. Edit the learner-owned workspace only as its owner.
    trusted=[p for p in FILES if not p.is_relative_to(WORKSPACE)]
    changed=patch(root,trusted)
    # Compare project copies with their previous trusted package before promoting new stock.
    changed.extend(update_stock_skills(root, PROJECT / '.agents/skills'))
    if root==Path('/') and os.geteuid()==0:
        subprocess.run(['/usr/sbin/runuser','-u','abc','--','/usr/bin/python3','-I','-B',
                        str(Path(__file__).resolve()),'--root','/','--workspace-only'],check=True)
    else:
        changed.extend(update_workspace(root))
    changed.extend(update_stock_skills(root, SHARE / 'project-skills'))
    return changed


if __name__=='__main__':
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument('--root',required=True,type=Path)
    arg.add_argument('--manifest',type=Path)
    arg.add_argument('--workspace-only',action='store_true')
    args=arg.parse_args()
    if args.workspace_only:
        if os.geteuid()==0:
            arg.error('Run workspace updates as the learner')
        changes=update_workspace(args.root.resolve())
    else:
        changes=install(args.root)
    if args.manifest:
        args.manifest.write_text(''.join(str(p)+'\n' for p in changes))
