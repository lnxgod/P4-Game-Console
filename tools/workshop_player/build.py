#!/usr/bin/env python3
"""Build the player from exactly four API headers and the small runner allowlist."""
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def build():
    include = HERE.parents[1]/'components/p4_game_api/include/p4'
    if not include.exists():
        include = HERE/'include/p4'  # Workshop distribution with a frozen SDK
    with tempfile.TemporaryDirectory(prefix='workshop-player-') as directory:
        context = Path(directory)
        (context/'include/p4').mkdir(parents=True)
        for name in ('Dockerfile','.dockerignore','tab5.c','core2.cpp','core2_game.hpp','run.py'):
            shutil.copyfile(HERE/name,context/name)
        for name in ('game.h','motion.h','dice.h','cartridge.h'):
            shutil.copyfile(include/name,context/'include/p4'/name)
        subprocess.run(['docker','build','-t','gamechangers-workshop-player:v1',str(context)],check=True)


if __name__=='__main__':
    build()
