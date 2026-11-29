#!/usr/bin/env bash
# shield-wrapper.sh — symlinked to ~/.local/bin/shield.
# Activates the managed venv and execs the real shield CLI.

SHIELD_HOME="${SHIELD_HOME:-$HOME/.shield}"
VENV="$SHIELD_HOME/.venv"

if [[ ! -d "$VENV" ]]; then
    echo "shield: venv not found at $VENV" >&2
    echo "Re-run the installer: curl -fsSL https://raw.githubusercontent.com/avinash-accenture/SHIELD/main/scripts/install/install.sh | bash" >&2
    exit 1
fi

exec "$VENV/bin/shield" "$@"
