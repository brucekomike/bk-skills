#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Probe each candidate: on Windows `python3` is often the Microsoft Store alias
# stub, which exists on PATH but exits non-zero instead of running Python. Only
# exec an interpreter that actually executes `-c 'import sys'`.
for exe in python3 python; do
    if command -v "$exe" >/dev/null 2>&1 && "$exe" -c 'import sys' >/dev/null 2>&1; then
        exec "$exe" "${SCRIPT_DIR}/kore_deck.py" "$@"
    fi
done

if command -v py >/dev/null 2>&1 && py -3 -c 'import sys' >/dev/null 2>&1; then
    exec py -3 "${SCRIPT_DIR}/kore_deck.py" "$@"
fi

echo "error: a working Python 3 (python3, python, or py -3) is required to run kore-deck" >&2
exit 1
