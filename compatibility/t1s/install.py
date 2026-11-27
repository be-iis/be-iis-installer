#!/usr/bin/env python3
"""Compatibility-only unified T1S module staging entry point."""
import os
from pathlib import Path
import sys

script = Path(__file__).resolve().parents[2] / "scripts/t1s_stack_install.py"
os.execv(sys.executable, [sys.executable, str(script), *sys.argv[1:]])
