"""Paths, persistent configuration, and error logging."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import IS_WINDOWS, ROOT_DIR

if IS_WINDOWS:
    _safe_user = re.sub(r"[^a-zA-Z0-9_-]", "_", os.environ.get("USERNAME", "user")).lower()
    SERVER_NAME = f"agy-chan-{_safe_user}"
    CONFIG_DIR = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))) / "agy-chan"
    LOG_FILE = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "agy-chan" / "agy-chan.log"
else:
    SERVER_NAME = f"agy-chan-{os.getuid()}"
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "agy-chan"
    LOG_FILE = Path.home() / ".cache" / "agy-chan.log"

CONFIG_FILE = CONFIG_DIR / "config.json"
SPRITES_DIR = ROOT_DIR / "sprites"
ASSETS_DIR = ROOT_DIR / "assets"

DEFAULT_CONFIG = {
    "model": "gemini-4-hydrogen-medium",
    "mode": "auto",
    "cwd": str(Path.home()),
    "hotkey": "win+shift+a",
}


def log_error(msg: str) -> None:
    """Append a timestamped error message to the log file."""
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg.rstrip()}\n")
    except Exception:
        pass


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
    except FileNotFoundError:
        save_config(cfg)
    except Exception as e:
        log_error(f"config error: {e}")
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    if not IS_WINDOWS:
        CONFIG_FILE.chmod(0o600)
