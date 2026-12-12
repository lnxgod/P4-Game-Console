#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mode="${1:---local}"
case "$mode" in --local|--unraid) ;; *) echo 'Usage: scripts/setup.sh [--unraid|--local]' >&2; exit 1 ;; esac
if [[ -e .env ]]; then
  echo '.env already exists; preserving your configuration.'
  exit 0
fi
command -v openssl >/dev/null || { echo 'openssl is required to generate the desktop password.' >&2; exit 1; }
umask 077
password="$(openssl rand -hex 24)"
if [[ "$mode" == "--local" ]]; then
  uid="$(id -u)"; gid="$(id -g)"
  bind=127.0.0.1; appdata=./data/config; workspace=./data/workspace
else
  uid=99; gid=100
  bind=0.0.0.0; appdata=/mnt/user/appdata/codex-desktop; workspace=/mnt/user/codex-workspace
fi
# noclobber prevents a concurrent setup from overwriting existing credentials.
(set -o noclobber; cat > .env <<EOF
PUID=$uid
PGID=$gid
TZ=America/Los_Angeles
CUSTOM_USER=codex
PASSWORD=$password
BIND_IP=$bind
HTTPS_PORT=3001
APPDATA_PATH=$appdata
WORKSPACE_PATH=$workspace
CODEX_AUTOSTART=true
EOF
)
printf 'Created .env for %s. Review the paths, then run docker compose up -d --build.\n' "$mode"
printf 'Username: codex. View your generated password locally with: ./scripts/show-password.sh\n'
