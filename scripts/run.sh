#!/usr/bin/env bash
# Star Probe — entry script for cron.
# Idempotent: creates a venv on first run, then reuses it.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/.venv"
PY="$VENV/bin/python3"
PIP="$VENV/bin/pip"

cd "$ROOT"

if [[ ! -x "$PY" ]]; then
  echo "[run] creating venv at $VENV"
  python3 -m venv "$VENV"
  "$PIP" install --upgrade pip >/dev/null
  "$PIP" install -r "$ROOT/scripts/requirements.txt"
fi

# shellcheck disable=SC1091
[[ -f "$ROOT/.env" ]] && set -a && . "$ROOT/.env" && set +a || true

exec "$PY" "$ROOT/scripts/fetch_feed.py" "$@"
