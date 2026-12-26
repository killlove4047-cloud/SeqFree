#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$APP_DIR/runs"
printf 'en\n' > "$APP_DIR/runs/.ui-language"
exec bash "$APP_DIR/启动_SeqFree.command" ${1+"$@"}
