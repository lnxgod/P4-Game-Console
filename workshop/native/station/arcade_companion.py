"""Install the signed offline Arcade companion on supported Workshop laptops."""
import fcntl
import hashlib
import os
from pathlib import Path
import re
import subprocess


PACKAGE = 'gamechangers-weekend-arcade'
VERSION = '1.4.17'
ARCH = 'amd64'
COMPANIONS = Path('/usr/local/lib/gamechangers-station/companions')
FRONTEND_LOCK = Path('/var/lib/dpkg/lock-frontend')
WORKSHOP_DESK = Path('/usr/share/codex-desktop/flash/kid/index.html')


def installed_arcade():
    query = subprocess.run(
        ['/usr/bin/dpkg-query', '-W', '-f=${Status}\n${Architecture}\n${Version}', PACKAGE],
        capture_output=True, text=True, env={**os.environ, 'LC_ALL':'C'})
    if query.returncode == 1 and 'no packages found matching' in query.stderr:
        return '', 'absent'
    query.check_returncode()
    status, arch, version = query.stdout.splitlines()
    want, error, state = status.split()
    # Respect package holds, removals, and systems with only residual conffiles.
    if want != 'install' or arch != ARCH or state in ('not-installed', 'config-files'):
        return None
    return version, state


def payload(companions):
    package = companions / (PACKAGE+'_'+VERSION+'_'+ARCH+'.deb')
    expected = (companions/'arcade.sha256').read_text(encoding='ascii').strip()
    if not re.fullmatch(r'[0-9a-f]{64}', expected):
        raise ValueError('Invalid signed Arcade companion manifest')
    checksum = hashlib.sha256()
    with package.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1 << 20), b''):
            checksum.update(chunk)
    if checksum.hexdigest() != expected:
        raise ValueError('Arcade companion failed its signed checksum')
    fields = subprocess.check_output(
        ['/usr/bin/dpkg-deb', '-W', '--showformat=${Package}\n${Version}\n${Architecture}', str(package)],
        text=True).splitlines()
    if fields != [PACKAGE, VERSION, ARCH]:
        raise ValueError('Unexpected package in the signed Arcade companion')
    return package


def upgrade(companions=COMPANIONS, frontend_lock=FRONTEND_LOCK):
    # Take the standard apt/dpkg frontend lock. Keep it until the child dpkg
    # exits, so a competing upgrade or removal cannot change our decision.
    with frontend_lock.open('a+b') as lock:
        fcntl.lockf(lock, fcntl.LOCK_EX)
        current = installed_arcade()
        if current is None:
            return 'No eligible Arcade package on this station.'
        version, state = current
        if version == VERSION and state in ('installed','triggers-awaited','triggers-pending'):
            return 'Arcade is already current.'
        if state == 'absent':
            if not WORKSHOP_DESK.is_file() or subprocess.check_output(
                    ['/usr/bin/dpkg','--print-architecture'], text=True).strip() != ARCH:
                return 'No eligible Arcade package on this station.'
        elif version != VERSION:
            older = subprocess.run(['/usr/bin/dpkg','--compare-versions',version,'lt',VERSION])
            if older.returncode not in (0,1):
                older.check_returncode()
            if older.returncode != 0:
                return 'A newer Arcade is installed.'
        package = payload(companions)
        # Dpkg acquires its own backend lock and installs only this local file.
        # The same-version case repairs a prior interrupted configure/unpack.
        subprocess.run(['/usr/bin/dpkg','--refuse-downgrade','--force-confold','--install',str(package)],
                       env={**os.environ,'DPKG_FRONTEND_LOCKED':'1','DEBIAN_FRONTEND':'noninteractive'},check=True)
        if installed_arcade() != (VERSION,'installed'):
            raise RuntimeError('Arcade companion did not finish configuring.')
        return 'Arcade '+VERSION+' is installed.'


if __name__ == '__main__':
    print(upgrade(), flush=True)
