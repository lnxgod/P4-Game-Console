#!/bin/bash
set -euo pipefail
if [[ "${CODEX_SINGLE_APP:-true}" != "true" ]]; then
  exec /bin/bash /defaults/startwm-desktop.sh
fi
export XDG_CURRENT_DESKTOP=OPENBOX DESKTOP_SESSION=openbox
exec dbus-run-session -- /usr/local/bin/codex-single-app-session
