#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if (( $# )); then
    sudo python3 "$ROOT/scripts/t1s_stack_install.py" stage --report "$1"
else
    sudo python3 "$ROOT/scripts/t1s_stack_install.py" stage --all-modules
fi
