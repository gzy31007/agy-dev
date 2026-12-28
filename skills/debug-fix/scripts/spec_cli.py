#!/usr/bin/env python3
"""Thin CLI entrypoint forwarding to shared plugin scripts/spec_hub.py."""
from __future__ import annotations

import sys
from pathlib import Path

_SHARED_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_SHARED_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SHARED_SCRIPTS))

import spec_hub  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(spec_hub.main())
