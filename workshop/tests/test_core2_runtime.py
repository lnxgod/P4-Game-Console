"""Run the actual slot and factory entrypoints against mocked M5 and RTOS devices."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SDK = ROOT/'root/usr/share/codex-desktop'
SLOT = SDK/'core2-switcher/game/main'
SUPPORT = SDK/'core2-faces/support'


class Core2Runtime(unittest.TestCase):
    def test_native_display_parallelism_controls_and_pressure_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out/'freertos').mkdir()
            for header in ('M5Unified.h', 'esp_heap_caps.h', 'esp_ota_ops.h', 'esp_system.h', 'esp_timer.h',
                           'freertos/FreeRTOS.h', 'freertos/semphr.h', 'freertos/task.h'):
                (out/header).touch()
            for cores in (2, 1):
                exe = out/'test_runtime'
                subprocess.run(['c++','-std=c++17','-pthread','-Wall','-Wextra','-Werror',
                                f'-DconfigNUMBER_OF_CORES={cores}', '-I'+tmp,'-I'+str(SLOT),
                                '-I'+str(SDK/'core2-switcher/common'),'-I'+str(SUPPORT),
                                str(ROOT/'tests/core2_runtime.cpp'), str(SUPPORT/'board.cpp'),
                                '-o',str(exe)],check=True)
                for mode in ('slot','factory','low-memory','task-failure','semaphore-failure','overrun'):
                    with self.subTest(mode=mode, cores=cores):
                        subprocess.run([exe,mode],check=True,timeout=6)
