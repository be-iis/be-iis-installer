#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
sudo python3 "$ROOT/scripts/t1s_stack_install.py" stage --all-modules
