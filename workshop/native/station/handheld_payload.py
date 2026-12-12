"""Public native SDK and USB files carried by handheld-capable station updates."""
import argparse
from pathlib import Path
import shutil

SHARE = 'usr/share/codex-desktop/'
CORE = SHARE + 'core2-faces/'
SWITCHER = SHARE + 'core2-switcher/'
TOOLS = 'usr/local/lib/codex-tools/'

# Progress and its CourseState base must move together. R45's older course
# snapshot and helper_settings signature predate the bundled missions module.
COURSE_FILES = {TOOLS + name + '.py': 0o644 for name in ('tutorials', 'studio')}

# The pinned M5 driver archive, SDL3 and both ESP-IDF toolchains already ship
# in the R45 installed and live roots. These are the changing runtime pieces.
FILES = {
    'usr/local/bin/workshop-core2': 0o755,
    **{TOOLS + name + '.py': 0o644 for name in (
        'missions', 'device_send', 'core2_board', 'core2_flash', 'core2_flash_worker',
        'core2_mission', 'core2_switcher_usb', 'weekend_native_game')},
    **{CORE + name: 0o644 for name in (
        'support/board.cpp', 'support/core2_game.hpp', 'support/host.cpp',
        'template/CMakeLists.txt', 'template/sdkconfig.defaults',
        'template/main/game.cpp', 'template/main/CMakeLists.txt')},
    CORE + 'support/build-firmware.sh': 0o755,
    **{SWITCHER + name: 0o644 for name in (
        'common/faces_pad.hpp', 'game/CMakeLists.txt', 'game/sdkconfig.defaults',
        'game/main/board.cpp', 'game/main/CMakeLists.txt', 'partitions.csv')},
}


def stage(source, dest):
    for name, mode in (FILES | COURSE_FILES).items():
        path = source / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('Missing handheld runtime source: ' + name)
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        target.chmod(mode)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('dest', type=Path)
    args = parser.parse_args()
    stage(args.source, args.dest)
