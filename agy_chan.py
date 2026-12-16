#!/usr/bin/env python3
"""
Agy-chan — lightweight floating Antigravity (agy acp) client with an animated mascot.

  * Collapsed: an anime assistant sits/sleeps/blinks in a corner of the screen;
  * On click: a compact chat opens and she peeks over the top edge;
  * While working: she thinks; when asking a question or waiting for approval: she calls and waves.

Run:          python3 agy_chan.py
Toggle chat:  python3 agy_chan.py --toggle
Quit:         right-click mascot -> "Quit"  or  python3 agy_chan.py --quit
"""
from __future__ import annotations

import sys

from agy_chan.app import main

if __name__ == "__main__":
    sys.exit(main())
