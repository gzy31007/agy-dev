#!/usr/bin/env python3
"""Thin CLI wrapper delegating to the shared scripts/review_kit.py workbench."""
from __future__ import annotations

import sys
from pathlib import Path

_SHARED_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
if str(_SHARED_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SHARED_SCRIPTS))

import review_kit  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(review_kit.main())
