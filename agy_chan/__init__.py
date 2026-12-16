"""Agy-chan — lightweight floating Antigravity (agy acp) client with an animated mascot."""
from __future__ import annotations

import sys
from pathlib import Path

APP_ID = "agy-chan"
__version__ = "0.0.1a"
IS_WINDOWS = sys.platform == "win32"
ROOT_DIR = Path(__file__).resolve().parent.parent


def main() -> int:
    from .app import main as _main

    return _main()


__all__ = ["APP_ID", "IS_WINDOWS", "ROOT_DIR", "__version__", "main"]
