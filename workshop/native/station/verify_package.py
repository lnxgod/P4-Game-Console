"""Verify the strictly public payload that will be baked into the installer."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import runpy
import subprocess
import sys
import tarfile
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'point'))
import package_files
from install_build_guidance import CORE2_TOOLS, PACKAGED_SKILLS, QUALITY_SKILLS, WEEKEND_SKILLS
from handheld_payload import COURSE_FILES, FILES as HANDHELD_FILES

PRIVATE_RUNTIME = Path('usr/local/lib/gamechangers-ssh/amd64')
DEBIAN_FILES = {
    'openssh-server': ('usr/sbin/sshd','usr/lib/openssh/sshd-session','usr/lib/openssh/sshd-auth'),
    'openssh-client': ('usr/bin/ssh-keygen',),
    'libwtmpdb0': ('usr/lib/x86_64-linux-gnu/libwtmpdb.so.0',),
    'libwrap0': ('usr/lib/x86_64-linux-gnu/libwrap.so.0',),
}


def public_key(data):
    """Accept one plain OpenSSH Ed25519 public key; discard its optional comment."""
    if len(data) > 1024 or len(data.strip().splitlines()) != 1:
        raise ValueError('Expected one instructor public key')
    fields = data.strip().split(None, 2)
    if len(fields) < 2 or fields[0] != 'ssh-ed25519':
        raise ValueError('Expected an Ed25519 instructor public key')
    blob = base64.b64decode(fields[1], validate=True)
    if len(blob) != 51 or not blob.startswith(b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20') or base64.b64encode(blob).decode() != fields[1]:
        raise ValueError('Invalid instructor public key')
    return ' '.join(fields[:2])


STATION = 'usr/local/lib/gamechangers-station/'
TOOLS = 'usr/local/lib/codex-tools/'
ASSET = 'usr/share/codex-desktop/flash/kid/'
SDK = 'usr/share/codex-desktop/repo-support/'
WEEKEND_HOOK_128 = '763fdc192f411a081728fcfdfe7d6c79c6f485c141c597156c4b7772ec27fc15'
WEEKEND_HOOK_129 = '89eb24e7ae4c1d66d70fc7d07c3fda25c67ce99a99227b3afaa61dc88466d7c1'
WEEKEND_HOOK_130 = '422e72647e7f3287f4df6297219f533256b85a7520db047563777322aa50a0c4'
WEEKEND_HOOK_131 = '4791b72af87af097639c4b29a9e2142bf2847e50c7ab31dc16ccbeb4b7bc9d8f'
WEEKEND_HOOK_133 = 'c46530f6608e0271b9d140124280cf21b4f577984cd516e10f7e292a6b590ad3'
WEEKEND_PROJECTS_134 = '1eef556b9029f97663e14bd1ed4dbf61461f6dd44fde0fc0b5c89b68b432bcd2'
WEEKEND_VOICE_132 = '0fd067b7b9c4ee35b834d35904acc3cd071c7ad16ecb6b0fb1a17de1f469b5a8'
WEEKEND_VOICE_133 = '31cf130b62c9bd900455369d764ac8b31d31777331579ab96e9ec90262b994bc'
WEEKEND_VOICE_135 = 'dc0852eaea364dca6d2c75e1e156b4a163920751e3ff0c01213798dd82da905d'
WEEKEND_QUALITY_135 = {
    STATION+'install_build_guidance.py': '372ad93b3e20758c9fdf5713038f683abeebada97ef68cdc3abb363f07ebb696',
    TOOLS+'weekend_native_game.py': 'ea3ee777209e362dd20492c49e57a321bf3277f276be845bc1ffa82f658acf8d',
    TOOLS+'weekend_original.py': 'e8417a995c754102c9d259898b7eb1b6eb9dc49ecd65cb2e138b34e168ed83be',
    TOOLS+'browser-player/original-check.mjs': '1c40c879c686556cc7cb31d83fbea77bf1ea9ec392d365c90caa70d3e143ffae',
}
WEEKEND_VOICE_138 = '8e789f9de42440d751a154a8160aac2174bbe3014a03ad74deab26eed14ad0a2'
WEEKEND_QUALITY_138 = {
    **WEEKEND_QUALITY_135,
    TOOLS+'weekend_native_game.py': '63240d83c7606c46412ba7f2a89efd372510b39cafe9317f23884930fa7b1de1',
}
WEEKEND_VOICE_140 = '30933718afd094f0173d9a93c0246c6e47fa2ea0f1cc8421a7a77b592c0898de'
WEEKEND_DELIVERY_140 = {
    TOOLS+'core2_flash.py': 'c896719aa5f09cc8dd71de14ef48a4f2de96b3cb1045cf561f3a19cf53f04107',
    TOOLS+'weekend_install.py': '6f24a5e2efed3baa11dea2d59456057b987d8a4509b31850c1c9910e9581a6bd',
    TOOLS+'weekend_install_transfer.py': 'cca00745c037e93285e5754d869e28e94b931c446259aac5f3c7db4734bd921b',
    TOOLS+'weekend_workshop.py': '54a5b5201d8eacaaccb41692a075a4c9337b4bdf63215e24b22a8ba41086a6ef',
    TOOLS+'weekend_revisions.py': '4de6cd6a7f9d18a3626a2d5de751a09ec7ed232e17e6248584eb2fd349eefead',
}
WEEKEND_DELIVERY_142 = {
    **WEEKEND_DELIVERY_140,
    TOOLS+'core2_flash.py': '0e06fa5734d1baad7fa39aa510be411783b4d5770787d6606cf75abf80637a8a',
}
# The NAS release keeps its signed transport and support rules. It must not
# inherit discovery changes from the Mac classroom on a maintenance update.
NAS_TRANSPORT = {
    'usr/lib/python3/dist-packages/gamechangers_broker.py': '5ec6ecf2fb102b45c913e441748389d90cc9a54794964647c3f8d26c20011fde',
    STATION+'support_ssh.py': '49dca2d59966335f71a67bcdcc2d94c568f82e658918fdd616459d0247d7f78e',
}
MAC_TRANSPORT = {
    'usr/lib/python3/dist-packages/gamechangers_broker.py': 'b1941521de979ba806e260b4f850ee90f1c63e4ab5abb2e58d2ea9934d8bc191',
    STATION+'support_ssh.py': '24e256f34234143461aaf7a2d16f9a225c33059bb14d715feb799cc6c15b2626',
}
SDK_FILES = ('docs/WEBSERIAL_TRANSPORT.md','scripts/p4-debug-control.py','scripts/p4-transfer.py',
             'scripts/p4-usb-content.py','scripts/p4_serial.py','scripts/p4_serial_transport/__init__.py',
             'scripts/p4_serial_transport/protocol_webserial.py','scripts/tests/test-p4-webserial.py')
UNIT = 'usr/lib/systemd/system/gamechangers-station.'
TIMER_LINK = 'etc/systemd/system/timers.target.wants/gamechangers-station.timer'
PUBLIC_FILES = {
    'etc/gamechangers/station/origin','etc/gamechangers/station/ca.pem',
    'etc/chromium/policies/managed/gamechangers-workshop-audio.json',
    'usr/local/bin/workshop-station',UNIT+'service',UNIT+'timer',
    *(STATION+module+'.py' for module in ('client','protocol','store_evidence','device_login','install_helper','install_store','names','maintenance','install_names','install_desktop_voice','install_codex_call','install_build_guidance','workshop_opening')),
    STATION+'workshop-opening.wav',ASSET+'workshop-opening.wav',ASSET+'codex-call.js',
    *(TOOLS+module+'.py' for module in ('workshop_store','p4_store_storage','workshop_codex_call','workshop_call_gate',
                                      'device_setup_worker','device_send_worker','p4_repo_support','workshop_game_quality','workshop_launcher')),
    *(str(PACKAGED_SKILLS / name) for name in QUALITY_SKILLS),
    SDK+'manifest.json', *(SDK+'files/'+name for name in SDK_FILES),
    ASSET+'classroom-store.js',ASSET+'classroom-store.css',ASSET+'device-test.js',
    STATION+'install_playback.py', STATION+'install_classroom_flow.py', STATION+'install_classroom_card.py',
    TOOLS+'workshop_classroom.py', ASSET+'classroom-operator.js',
    'usr/share/doc/gamechangers-workshop-station/handouts/arcade-learner-card.md',
    *(f'usr/share/doc/gamechangers-workshop-station/handouts/{name}.pdf'
      for name in ('arcade-learner-card', 'arcade-lesson-prompts')),
    *(f'usr/share/themes/GameChangers/xfwm4/{piece}-{state}.xpm'
      for piece in ('title-1','title-3','title-5','left','right','bottom') for state in ('active','inactive')),
}
PUBLIC_FILES.update(package_files.PUBLIC_FILES)
PUBLIC_FILES.update({
    'usr/local/bin/workshop-voice-diagnostics', STATION+'support_ssh.py',
    TOOLS+'laptop_power.py', TOOLS+'configure_chromebook_audio.py',
    'usr/lib/systemd/system/gamechangers-chromebook-audio.service',
    'usr/share/gamechangers-station/offline/rtkit_0.13-5.1_amd64.deb',
    'etc/gamechangers/station/instructor-ssh.pub', 'etc/gamechangers/station/sshd_config',
    'usr/lib/systemd/system/gamechangers-ssh.service', 'usr/lib/systemd/system/gamechangers-ssh-lease.service',
    'etc/pam.d/gamechangers-ssh',
    'usr/local/lib/gamechangers-ssh/sshd-user.conf',
    *(str(PRIVATE_RUNTIME / Path(f).name) for files in DEBIAN_FILES.values() for f in files),
    *('usr/share/doc/gamechangers-workshop-station/'+n+'.copyright' for n in DEBIAN_FILES)
})
LINKS = {TIMER_LINK:'../../../../'+UNIT+'timer', **package_files.PUBLIC_LINKS}
LINKS['etc/systemd/system/multi-user.target.wants/gamechangers-chromebook-audio.service'] = (
    '../../../../usr/lib/systemd/system/gamechangers-chromebook-audio.service')
PRIVATE = re.compile(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:sk-proj-|sk-live-)[A-Za-z0-9_-]{30,}')
# These public Debian ELF binaries include literal PEM delimiters for their key parsers.
# Verify their entire file against the authenticated amd64 archive members.
SSH_BINARIES = {
    'sshd':'379c5c895b2728e249acd62417cc1388245af3da2ed1cba2e407deae40c32f9d',
    'sshd-session':'22644ab3c1a193b15061851eef5475d02d5ccd492351599bccbf526a55e16a9a',
    'sshd-auth':'2b1ca22b077b106a6fb02ed229c13b9311f392267bea2e4d42933934e3c06afa',
    'ssh-keygen':'4a16f170f7c80d6643d3ffada36d396c9d7b1d63238a218628e37af38d6107c0',
    'libwrap.so.0':'a1679facc8b1b3e16b1d910b7557c1e33461f981add05d3fcb71d2b1aa2df894',
    'libwtmpdb.so.0':'280d7196730c9ea8fcb98ccf90785b55cfdbb0448aede6bc5922ab15a504f0b2',
}
CA_SHA256 = '11baf86c8e986e06ea1ea7b2e7d15a146bb5976d4bea4965e7d4080d1297ae9f'


def verify(package):
    expected_files = set(PUBLIC_FILES)
    links = dict(LINKS)
    companion = STATION+'companions/gamechangers-weekend-arcade_1.3.1_amd64.deb'
    companion_digest = '7564b5f330b8880b617aea35cd58332a98d733ac6a4e10379ff747d2bfd4d8aa'
    package_version = subprocess.check_output(['dpkg-deb', '-f', str(package), 'Version'], text=True).strip()
    # The station-only Core2 update keeps the exact 1.4.17 companion.
    # Earlier stations use the original skill set and installer pins.
    core2_update = package_version in ('1.1.51', '1.1.52')
    if not core2_update:
        expected_files.difference_update(str(PACKAGED_SKILLS / name) for name in CORE2_TOOLS)
    expected_weekend_voice = {
        '1.1.32': WEEKEND_VOICE_132, '1.1.33': WEEKEND_VOICE_133,
        '1.1.34': WEEKEND_VOICE_133, '1.1.35': WEEKEND_VOICE_135,
        '1.1.36': WEEKEND_VOICE_138, '1.1.37': WEEKEND_VOICE_135, '1.1.38': WEEKEND_VOICE_138,
        '1.1.39': WEEKEND_VOICE_140, '1.1.40': WEEKEND_VOICE_140,
        '1.1.41': WEEKEND_VOICE_140, '1.1.42': WEEKEND_VOICE_140,
    }.get(package_version)
    expected_quality = {
        '1.1.35': WEEKEND_QUALITY_135, '1.1.36': WEEKEND_QUALITY_138,
        '1.1.37': WEEKEND_QUALITY_135, '1.1.38': WEEKEND_QUALITY_138,
        '1.1.39': WEEKEND_QUALITY_138, '1.1.40': WEEKEND_QUALITY_138,
        '1.1.41': WEEKEND_QUALITY_138, '1.1.42': WEEKEND_QUALITY_138,
    }.get(package_version, {})
    expected_delivery = {
        '1.1.39': WEEKEND_DELIVERY_140, '1.1.40': WEEKEND_DELIVERY_140,
        '1.1.41': WEEKEND_DELIVERY_142, '1.1.42': WEEKEND_DELIVERY_142,
    }.get(package_version, {})
    expected_transport = {
        '1.1.36': NAS_TRANSPORT, '1.1.37': MAC_TRANSPORT, '1.1.38': MAC_TRANSPORT,
        '1.1.39': NAS_TRANSPORT, '1.1.40': MAC_TRANSPORT,
        '1.1.41': NAS_TRANSPORT, '1.1.42': MAC_TRANSPORT,
        '1.1.43': NAS_TRANSPORT, '1.1.44': MAC_TRANSPORT,
        '1.1.45': NAS_TRANSPORT, '1.1.46': MAC_TRANSPORT,
        '1.1.47': NAS_TRANSPORT, '1.1.48': MAC_TRANSPORT,
        '1.1.49': NAS_TRANSPORT, '1.1.50': MAC_TRANSPORT,
        '1.1.51': NAS_TRANSPORT, '1.1.52': MAC_TRANSPORT,
    }.get(package_version, {})
    expected_weekend_hook = None
    kids_media = subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.23']).returncode == 0
    firmware_prefix = 'usr/share/codex-desktop/device-firmware/tab5-kids/'
    sd_prefix = 'usr/share/codex-desktop/device-firmware/tab5-sd/'
    media_files = {}
    manifest = None
    if kids_media:
        expected_files.update({TOOLS+'device_setup.py', ASSET+'device-setup.js'})
    else:
        for path in ('esp32-setup/SKILL.md', 'esp32-setup/references/tab5-storage.md'):
            expected_files.discard(str(PACKAGED_SKILLS / path))
    if package_version == '1.1.21':
        # Frozen R46 maintenance release. Its immutable parent and each added
        # course module are independently pinned in r46_course_compat.py.
        if hashlib.sha256(Path(package).read_bytes()).hexdigest() != 'fb22857762fcb33922e96f7af8d4917fa329f976870945488883647a19015370':
            raise ValueError('Unexpected R46 dual-handheld station archive')
        return
    if subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.22']).returncode == 0:
        expected_files.update(COURSE_FILES)
    if subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.22']).returncode == 0:
        expected_files.update({STATION+'install_activation.py', TOOLS+'activation_web.py',
                               'usr/local/sbin/workshop-activation', 'etc/sudoers.d/gamechangers-activation'})
    handheld = subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.19']).returncode == 0
    if handheld:
        expected_files.update(HANDHELD_FILES)
        if subprocess.run(['dpkg', '--compare-versions', package_version, 'lt', '1.1.30']).returncode == 0:
            expected_files.discard(TOOLS+'weekend_native_game.py')
        companion = STATION+'companions/gamechangers-weekend-arcade_1.4.0_amd64.deb'
        companion_digest = '13b47116cf6bd8345e46711fbc3fc5bd2f46790ea1ab5eb28b05d2b238085fa2'
        if subprocess.run(['dpkg','--compare-versions',package_version,'ge','1.1.22']).returncode == 0:
            companion = STATION+'companions/gamechangers-weekend-arcade_1.4.1_amd64.deb'
            companion_digest = 'a8506d461fa18dd7a409463c155a5f14bd35b4e764b8979f26f7263370b879ff'
        if kids_media:
            companion = STATION+'companions/gamechangers-weekend-arcade_1.4.2_amd64.deb'
            companion_digest = '911734ee59cd0fd09016c22af1e7c973947a9ef4f0a1fe0405690886555a8aee'
        if subprocess.run(['dpkg','--compare-versions',package_version,'ge','1.1.24']).returncode == 0:
            companion = STATION+'companions/gamechangers-weekend-arcade_1.4.3_amd64.deb'
            companion_digest = '6e0a156f45c2b9ba3ff471ae091737d2f277f786411f13fb04319a2114756959'
        if subprocess.run(['dpkg','--compare-versions',package_version,'ge','1.1.25']).returncode == 0:
            expected_files.add(TOOLS+'weekend_audio.py')
            companion = STATION+'companions/gamechangers-weekend-arcade_1.4.4_amd64.deb'
            companion_digest = '529a06c6dcebaf3c647060cfedb918ef2606793a606449cb5ca7599109639024'
        if subprocess.run(['dpkg','--compare-versions',package_version,'ge','1.1.27']).returncode == 0:
            expected_files.update(TOOLS+name for name in ('weekend_workshop.py','weekend_original.py','weekend_puzzle.py'))
            expected_files.add(TOOLS+'browser-player/original-check.mjs')
            companion = STATION+'companions/gamechangers-weekend-arcade_1.4.5_amd64.deb'
            companion_digest = 'd8a2cd6ce14839cf93091cfcae71f4673bb21ecee4d9c647aec9be911d404f48'
        if subprocess.run(['dpkg','--compare-versions',package_version,'ge','1.1.28']).returncode == 0:
            expected_weekend_hook = WEEKEND_HOOK_128
            companion = STATION+'companions/gamechangers-weekend-arcade_1.4.6_amd64.deb'
            companion_digest = 'dd5a0b460792f9efabe84edfece005a707ee460227c266156621284eea372f8f'
        if subprocess.run(['dpkg','--compare-versions',package_version,'ge','1.1.29']).returncode == 0:
            expected_weekend_hook = WEEKEND_HOOK_129
            expected_files.add(STATION+'install_microphone_default.py')
            companion = STATION+'companions/gamechangers-weekend-arcade_1.4.7_amd64.deb'
            companion_digest = '2000e9bcc1098eb5b038c712db351be5d60d73cd6385826adaed22425ab9d5c9'
        if subprocess.run(['dpkg','--compare-versions',package_version,'ge','1.1.30']).returncode == 0:
            expected_weekend_hook = WEEKEND_HOOK_130
            companion = STATION+'companions/gamechangers-weekend-arcade_1.4.8_amd64.deb'
            companion_digest = 'fbe8b0ad8f5d27070eaf76e1038084af02012a2a06e3a989b4fc5bae0a228f53'
        if subprocess.run(['dpkg','--compare-versions',package_version,'ge','1.1.31']).returncode == 0:
            expected_weekend_hook = WEEKEND_HOOK_131
            expected_files.update(TOOLS+name+'.py' for name in (
                'weekend_projects', 'weekend_install', 'weekend_delivery', 'weekend_revisions', 'weekend_install_transfer'))
            companion = STATION+'companions/gamechangers-weekend-arcade_1.4.9_amd64.deb'
            companion_digest = '819c3e933afae8e7f26ed91e9a997d79454e42320354ee74409bdd1e9b6d94fd'
    else:
        expected_files.discard(str(PACKAGED_SKILLS / 'core2-faces-game/SKILL.md'))
    if subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.33']).returncode == 0:
        expected_weekend_hook = WEEKEND_HOOK_133
        expected_files.add(TOOLS+'weekend_preview.py')
        companion = STATION+'companions/gamechangers-weekend-arcade_1.4.10_amd64.deb'
        companion_digest = '9dd5441ed417ba0e9450e33ab10e60b062284fec16dd18ca9ede49eafd54677a'
    else:
        expected_files.difference_update(str(PACKAGED_SKILLS / name) for name in WEEKEND_SKILLS)
    if subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.34']).returncode == 0:
        companion = STATION+'companions/gamechangers-weekend-arcade_1.4.11_amd64.deb'
        companion_digest = '08d04ec153ed648fe18f4344a074a20b9ba93bc2f5eba159f45be4a3fc7a3012'
    if subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.35']).returncode == 0:
        companion = STATION+'companions/gamechangers-weekend-arcade_1.4.12_amd64.deb'
        companion_digest = '6f82fb6bc90b17a707dfeb024a3b5d60f23e83e8897565143064ae7aa458f623'
    if package_version == '1.1.36' or subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.38']).returncode == 0:
        companion = STATION+'companions/gamechangers-weekend-arcade_1.4.13_amd64.deb'
        companion_digest = 'a3e9f78709db52cb3de7918e896f27a605519ca57cad3962d6f6a6d52b34abea'
    arcade_version = {
        '1.1.43':'1.4.14', '1.1.44':'1.4.14',
        '1.1.45':'1.4.15', '1.1.46':'1.4.15',
        '1.1.47':'1.4.16', '1.1.48':'1.4.16',
        '1.1.49':'1.4.17', '1.1.50':'1.4.17',
        '1.1.51':'1.4.17', '1.1.52':'1.4.17',
    }.get(package_version)
    if arcade_version:
        # Both classrooms must get the identical Arcade and matching helpers.
        # The public source tests compare the reviewed files with these package digests.
        manifest_name = {'1.4.14':'weekend_144.json', '1.4.15':'weekend_145.json',
                         '1.4.16':'weekend_146.json', '1.4.17':'weekend_147.json'}[arcade_version]
        if core2_update:
            manifest_name = 'weekend_147_core2.json'
        pins = json.loads(Path(__file__).with_name(manifest_name).read_text())
        if arcade_version in ('1.4.16', '1.4.17'):
            expected_weekend_hook = pins['install_weekend_call.py']
        companion = STATION+f'companions/gamechangers-weekend-arcade_{arcade_version}_amd64.deb'
        companion_digest = pins[Path(companion).name]
        expected_weekend_voice = pins['weekend_codex_call.py']
        expected_quality = {**WEEKEND_QUALITY_138, TOOLS+'weekend_original.py': pins['weekend_original.py']}
        expected_delivery = {**WEEKEND_DELIVERY_142, STATION+'arcade_companion.py': pins['arcade_companion.py']}
        for module in ('weekend_workshop', 'weekend_projects', 'weekend_revisions',
                       'weekend_game_builder', 'weekend_delivery'):
            expected_delivery[TOOLS+module+'.py'] = pins[module+'.py']
        if arcade_version == '1.4.17':
            expected_files.add(TOOLS+'weekend_model.py')
            expected_quality[TOOLS+'weekend_model.py'] = pins['weekend_model.py']
        if core2_update:
            expected_quality[STATION+'install_build_guidance.py'] = pins['install_build_guidance.py']
            for name in CORE2_TOOLS:
                path = str(PACKAGED_SKILLS / name)
                expected_quality[path] = pins[path]
        if arcade_version in ('1.4.15', '1.4.16', '1.4.17'):
            for module in ('weekend_native_game.py', 'weekend_preview.py', 'workshop_game_quality.py'):
                expected_quality[TOOLS+module] = pins[module]
            for path in ('usr/share/codex-desktop/core2-switcher/game/main/board.cpp',
                         'usr/share/codex-desktop/core2-faces/support/board.cpp',
                         TOOLS+'browser-player/original.js',
                         *(str(PACKAGED_SKILLS/name) for name in (
                             'tutorial-studio/SKILL.md', 'tutorial-studio/references/workflow.md',
                             'tutorial-studio/references/production-plan.md', 'core2-faces-game/SKILL.md',
                             'esp32-make-game/SKILL.md'))):
                expected_quality[path] = pins[path]
    if package_version not in ('1.1.39', '1.1.41', '1.1.43', '1.1.45', '1.1.47', '1.1.49', '1.1.51') and subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.37']).returncode == 0:
        expected_files.add('usr/lib/python3/dist-packages/gamechangers_broker.mac-only')
    if subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.16']).returncode == 0:
        expected_files.add('usr/lib/python3/dist-packages/gamechangers_broker.py')
    audio_origins = ['http://127.0.0.1:3001']
    if subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.17']).returncode == 0:
        audio_origins.append('http://127.0.0.1:3018')
        expected_files.update({STATION+'install_weekend_call.py', TOOLS+'weekend_codex_call.py', TOOLS+'weekend_game_builder.py'})
    if subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.18']).returncode == 0:
        source = Path(__file__).resolve().parents[2] / 'root' / TOOLS / 'workshop_browser_game.py'
        expected_files.add(TOOLS+'workshop_browser_game.py')
        if subprocess.run(['dpkg','--compare-versions',package_version,'ge','1.1.27']).returncode == 0:
            sys.path.insert(0,str(source.parent))
            try:
                assets = runpy.run_path(str(source))['ASSETS']
            finally:
                sys.path.pop(0)
        else:
            # R45 through R50 ship the first two player engines and their bundled artwork.
            assets = {'arcade.js','rally.js','patrol.js','arcade.css'} | {name+'.webp' for name in (
                'rally-space','rally-garden','rally-ocean','patrol-space','patrol-garden','patrol-ocean',
                'fox','hare','raccoon','frog','star','ship0','ship1','scout0','scout1','drone0','drone1')}
        expected_files.update(TOOLS+'browser-player/'+name for name in assets)
        unit = 'usr/lib/systemd/system/gamechangers-arcade-companion'
        expected_files.update({STATION+'arcade_companion.py',companion,STATION+'companions/arcade.sha256',unit+'.timer',unit+'.service'})
        links['etc/systemd/system/timers.target.wants/gamechangers-arcade-companion.timer']='../../../../'+unit+'.timer'
    if subprocess.run(['dpkg', '--compare-versions', package_version, 'ge', '1.1.22']).returncode == 0:
        expected_files.update({STATION+'install_workshop_welcome.py', ASSET+'workshop-welcome.js', ASSET+'workshop-welcome.css'})
    declared_companion = actual_companion = None
    seen=set()
    sdk_manifest = {}
    sdk_members = {}
    proc=subprocess.Popen(['dpkg-deb','--fsys-tarfile',str(package)],stdout=subprocess.PIPE)
    with proc, proc.stdout:
        with tarfile.open(fileobj=proc.stdout,mode='r|') as archive:
            for item in archive:
                path=PurePosixPath(item.name)
                if '..' in path.parts or path.is_absolute() or item.uid or item.gid:
                    raise ValueError('Invalid package path or owner')
                name=str(path)
                if item.isdir():
                    continue
                is_media = kids_media and name.startswith((firmware_prefix, sd_prefix))
                if name in seen or (not is_media and name not in expected_files|links.keys()):
                    raise ValueError('Unexpected payload member: '+name)
                seen.add(name)
                if name in links:
                    if not item.issym() or item.linkname != links[name]:
                        raise ValueError('Unexpected first-boot timer target')
                    continue
                max_size = 8*1024*1024 if name == companion or is_media else 2*1024*1024
                if not item.isfile() or item.mode&0o022 or item.size>max_size:
                    raise ValueError('Unexpected station file type or mode')
                data=archive.extractfile(item).read()
                if name.endswith('.py'):
                    compile(data, name, 'exec', dont_inherit=True)
                if name == 'usr/lib/python3/dist-packages/gamechangers_broker.mac-only' and data != b'gcai-broker.local\n':
                    raise ValueError('Unexpected Mac discovery policy')
                if is_media:
                    if item.mode != 0o644:
                        raise ValueError('Unexpected firmware permissions')
                    media_files[name] = (len(data), hashlib.sha256(data).hexdigest())
                    if name == firmware_prefix + 'manifest.json':
                        if media_files[name][1] != '00eaa7cdab2484cd6dc23e8705793f3970a64f72243958f4e4e8c0fb8a2aa293':
                            raise ValueError('Unexpected Tab5 distribution manifest')
                        manifest = json.loads(data)
                # The previous signed update shipped the new project writer with
                # the older installer, which left the desktop relay unusable.
                if (expected_weekend_hook and name == STATION+'install_weekend_call.py'
                        and hashlib.sha256(data).hexdigest() != expected_weekend_hook):
                    raise ValueError('The Weekend project writer requires the reviewed Studio and desktop relay installer')
                if (expected_weekend_voice and name == TOOLS+'weekend_codex_call.py'
                        and hashlib.sha256(data).hexdigest() != expected_weekend_voice):
                    raise ValueError('Unexpected Weekend voice handoff module for this station release')
                if name in expected_quality and hashlib.sha256(data).hexdigest() != expected_quality[name]:
                    raise ValueError('Unexpected Weekend quality module for this station release: '+name)
                if name in expected_delivery and hashlib.sha256(data).hexdigest() != expected_delivery[name]:
                    raise ValueError('Unexpected Weekend delivery module for this station release: '+name)
                if name in expected_transport and hashlib.sha256(data).hexdigest() != expected_transport[name]:
                    raise ValueError('Unexpected classroom routing or support module: '+name)
                if (package_version in ('1.1.34', '1.1.35', '1.1.36', '1.1.37', '1.1.38', '1.1.39', '1.1.40', '1.1.41', '1.1.42') and name == TOOLS+'weekend_projects.py'
                        and hashlib.sha256(data).hexdigest() != WEEKEND_PROJECTS_134):
                    raise ValueError('Unexpected Weekend writer status module for this station release')
                if name == companion:
                    actual_companion = hashlib.sha256(data).hexdigest()
                if name == STATION+'companions/arcade.sha256':
                    declared_companion = data
                if name in HANDHELD_FILES and handheld and item.mode != HANDHELD_FILES[name]:
                    raise ValueError('Incorrect handheld runtime mode: '+name)
                if name == 'etc/sudoers.d/gamechangers-activation' and (item.mode != 0o440 or
                        data != b'abc ALL=(root) NOPASSWD: /usr/local/sbin/workshop-activation ""\n'):
                    raise ValueError('The station activation helper must only accept its fixed no-argument command')
                if name == SDK+'manifest.json':
                    sdk_manifest = {entry['path']:(entry['sha256'], entry['mode'])
                                    for entry in json.loads(data)['files']}
                if name.startswith(SDK+'files/'):
                    sdk_members[name[len(SDK+'files/'):]] = (hashlib.sha256(data).hexdigest(), item.mode)
                if name == 'usr/share/gamechangers-station/offline/rtkit_0.13-5.1_amd64.deb':
                    if item.mode != 0o644 or hashlib.sha256(data).hexdigest() != '342aff7bfe72878207bbb9e69890168e4768dcc803f05d99816f52f552413fd6':
                        raise ValueError('Offline audio support differs from the reviewed Debian package')
                if name == 'etc/gamechangers/station/instructor-ssh.pub' and public_key(data.decode())+'\n' != data.decode():
                    raise ValueError('Unexpected instructor SSH public-key format')
                if path.parent == PRIVATE_RUNTIME:
                    if hashlib.sha256(data).hexdigest() != SSH_BINARIES.get(path.name):
                        raise ValueError('The packaged SSH runtime differs from the authenticated Debian payload')
                else:
                    # The pinned ESP-IDF TLS library contains standalone PEM parser delimiters.
                    if name in (firmware_prefix + 'firmware/p4_console_os.bin', sd_prefix + 'UPDATE/P4UPDATE.P4U'):
                        data = re.sub(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----\n?\x00', b'', data)
                    if PRIVATE.search(data):
                        raise ValueError('Unexpected private credential in station package member ' + name)
                if name == 'etc/chromium/policies/managed/gamechangers-workshop-audio.json':
                    expected = {key:audio_origins for key in ('AudioCaptureAllowedUrls', 'AutoplayAllowlist')}
                    if item.mode != 0o644 or json.loads(data) != expected:
                        raise ValueError('Workshop audio policies must allow only the local workshop origins for this release')
                if name == ASSET+'codex-call.js':
                    if item.mode != 0o644 or data != Path(__file__).with_name('codex-call.js').read_bytes():
                        raise ValueError('Browser call asset differs from the staged public source')
                if name in (STATION+'workshop-opening.wav', ASSET+'workshop-opening.wav'):
                    if item.mode != 0o444 or hashlib.sha256(data).hexdigest() != '3388f85c7016144739776c69a846b7f5e5847cfd72e4208c15b4a08f693a3327':
                        raise ValueError('Opening audio failed checksum or read-only mode check')
                    with wave.open(io.BytesIO(data)) as cue:
                        if (cue.getnchannels(),cue.getsampwidth(),cue.getframerate(),cue.getnframes()) != (1,2,16000,39804):
                            raise ValueError('Opening cue must be the reviewed mono PCM16 recording')
                if name.endswith('/ca.pem') and hashlib.sha256(data).hexdigest()!=CA_SHA256:
                    raise ValueError('Classroom public CA does not match')
        if kids_media:
            if not manifest or manifest.get('version') != '1.21' or manifest['features'].get('kids_mode') is not True:
                raise ValueError('Missing pinned Tab5 Kids Mode release')
            expected_files.add(firmware_prefix + 'manifest.json')
            for key, row in manifest['files'].items():
                if key == 'firmware/P4UPDATE.P4U':
                    member = sd_prefix + 'UPDATE/P4UPDATE.P4U'
                elif key.startswith('content/GAMES/') and key.endswith('.P4G'):
                    member = sd_prefix + key.removeprefix('content/')
                elif key.startswith('firmware/') and key.endswith('.bin'):
                    member = firmware_prefix + key
                else:
                    raise ValueError('Unrecognized Tab5 release media: ' + key)
                if media_files.get(member) != (row['bytes'], row['sha256']):
                    raise ValueError('Incorrect Tab5 firmware or cartridge: ' + member)
                expected_files.add(member)
        # tarfile stops at the end marker. dpkg-deb may still be writing
        # padding, so drain it before waiting on a bounded pipe.
        while proc.stdout.read(65536):
            pass
        if proc.wait()!=0 or seen!=expected_files|links.keys():
            raise ValueError('Incomplete station payload')
        if companion in expected_files and (not actual_companion or
                declared_companion != (actual_companion+'\n').encode('ascii') or
                (companion_digest and companion_digest != actual_companion)):
            raise ValueError('Arcade companion differs from the release digest')
        if sdk_manifest != sdk_members:
            raise ValueError('Packaged SDK files differ from their managed manifest')
    print('Checked public client files, CA pin, ownership and first-boot timer')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path)
    verify(parser.parse_args().package)
