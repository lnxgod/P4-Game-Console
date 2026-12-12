#!/usr/bin/env python3
"""Seal the release-built native Core2 game used by the quick interview."""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'root/usr/local/lib/codex-tools'))
from weekend_core2 import describe_template


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', type=Path, help='core2_switcher_game.bin from weekend-event/core2')
    parser.add_argument('--output', type=Path, default=ROOT / 'root/usr/share/codex-desktop/weekend-event/core2')
    args = parser.parse_args()
    details = describe_template(args.app.read_bytes())
    args.output.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(args.app, args.output / 'base.bin')
    (args.output / 'base.json').write_text(json.dumps(details, indent=2) + '\n')
