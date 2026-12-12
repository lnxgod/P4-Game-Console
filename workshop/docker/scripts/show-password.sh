#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
# Read as data, never source arbitrary shell from .env.
sed -n 's/^PASSWORD=//p' .env
