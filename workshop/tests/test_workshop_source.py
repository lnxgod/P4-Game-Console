"""Check the Docker source layout, local state exclusions and offline SDK."""
import hashlib
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOCKER = ROOT / 'docker'


class WorkshopSource(unittest.TestCase):
    def test_offline_driver_archive(self):
        sdk = runpy.run_path(str(ROOT / 'root/usr/local/bin/workshop-core2'))
        with (sdk['SDK'] / 'm5-drivers.tar.xz').open('rb') as drivers:
            digest = hashlib.sha256()
            for chunk in iter(lambda: drivers.read(1 << 20), b''):
                digest.update(chunk)
        self.assertEqual(digest.hexdigest(), sdk['DRIVER_SHA'])

    def test_local_setup_is_private_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            shutil.copyfile(ROOT / '.gitignore', project / '.gitignore')
            subprocess.run(['git', 'init', '-q'], cwd=project, check=True)
            scripts = project / 'docker/scripts'
            scripts.mkdir(parents=True)
            setup = shutil.copy(DOCKER / 'scripts/setup.sh', scripts)
            subprocess.run([setup], check=True, capture_output=True)
            env = scripts.parent / '.env'
            self.assertEqual(env.stat().st_mode & 0o777, 0o600)
            self.assertIn('BIND_IP=127.0.0.1\n', env.read_text())
            self.assertTrue(any(line.startswith('PASSWORD=') and len(line) > 40
                                for line in env.read_text().splitlines()))
            before = env.read_bytes()
            subprocess.run([setup], check=True, capture_output=True)
            self.assertTrue(before == env.read_bytes())
            for name in ('docker/.env', 'docker/.env.local', 'docker/data/workspace/game.cpp',
                         'docker/data/config/.codex/auth.json', 'artifacts/station.deb'):
                with self.subTest(path=name):
                    subprocess.run(['git', 'check-ignore', '-q', name], cwd=project, check=True)
            self.assertEqual(subprocess.run(['git', 'check-ignore', '-q', 'docker/Dockerfile'],
                                             cwd=project).returncode, 1)
