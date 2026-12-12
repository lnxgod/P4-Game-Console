"""Bounded compiler caching; never cache acceptance or human-play results."""
import os
from pathlib import Path
import shutil
import stat


def cache_environment(project, environment):
    """Keep the cache inside the writable project and hash actual compiler bytes.

    ccache still checks preprocessed source/header contents and compiler flags.
    No direct-mode timestamps, sloppy settings, remote storage or inherited
    compiler wrappers may weaken that binding. Missing/unwritable cache support
    falls back to the ordinary compiler; the full validation runs either way.
    """
    env = {key: value for key, value in environment.items() if not key.startswith('CCACHE_')}
    launcher = shutil.which('ccache', path=env.get('PATH'))
    if not launcher:
        return env, None
    folder = Path(project) / '.gamechangers' / 'compiler-cache'
    try:
        for path in (folder.parent, folder):
            path.mkdir(mode=0o700, exist_ok=True)
            info = path.lstat()
            # Older projects can have a readable metadata parent. It must not
            # be writable by other users; the cache itself remains private.
            forbidden_mode = 0o077 if path == folder else 0o022
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_mode & forbidden_mode or not os.access(path, os.W_OK | os.X_OK)):
                return env, None
    except OSError:
        return env, None
    env.update(CCACHE_DIR=str(folder), CCACHE_CONFIGPATH='/dev/null',
               CCACHE_MAXSIZE='512M', CCACHE_COMPILERCHECK='content',
               CCACHE_SLOPPINESS='', CCACHE_NODIRECT='1')
    return env, launcher


def rules_commands(flags, source, libraries, executable, launcher=None):
    """Separate compile/link so ccache can reuse only the checked C object.

    A fresh link and actual test execution remain mandatory on every check;
    changing a library cannot reuse an old linked rules-test executable.
    """
    source = str(source)
    libraries = [str(path) for path in libraries]
    executable = str(executable)
    if not launcher:
        return [[*flags, source, *libraries, '-o', executable]]
    obj = executable + '.o'
    return [[launcher, *flags, '-c', source, '-o', obj],
            [*flags, obj, *libraries, '-o', executable]]
