"""Paths, persistent configuration, and error logging."""
from __future__ import annotations

import json
import logging
import os
import re
import sys
from pathlib import Path

from . import IS_WINDOWS, ROOT_DIR

if IS_WINDOWS:
    _safe_user = re.sub(r"[^a-zA-Z0-9_-]", "_", os.environ.get("USERNAME", "user")).lower()
    SERVER_NAME = f"agy-chan-{_safe_user}"
    CONFIG_DIR = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")) / "agy-chan"
    LOG_FILE = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "agy-chan" / "logs" / "agy-chan.log"
else:
    SERVER_NAME = f"agy-chan-{os.getuid()}"
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "agy-chan"
    LOG_FILE = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")) / "agy-chan" / "agy-chan.log"

CONFIG_FILE = CONFIG_DIR / "config.json"
SPRITES_DIR = ROOT_DIR / "sprites"
ASSETS_DIR = ROOT_DIR / "assets"

LOGGER_NAME = "agy_chan"
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUP_COUNT = 3

_LOGGING_READY = False
_CONSOLE_HANDLER: logging.Handler | None = None

DEFAULT_CONFIG = {
    "model": "gemini-4-hydrogen-medium",
    "mode": "auto",
    "cwd": str(Path.home()),
    "hotkey": "win+shift+a",
}


def setup_logging(debug: bool = False) -> logging.Logger:
    """Configure rotating file logging and optional stderr mirroring (idempotent)."""
    global _LOGGING_READY, _CONSOLE_HANDLER
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    logger.propagate = False

    if not _LOGGING_READY:
        formatter = logging.Formatter(LOG_FORMAT)
        try:
            from logging.handlers import RotatingFileHandler

            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                LOG_FILE,
                maxBytes=LOG_MAX_BYTES,
                backupCount=LOG_BACKUP_COUNT,
                encoding="utf-8",
            )
            file_handler.setLevel(logging.DEBUG)
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except Exception:
            pass

        if sys.stderr is not None:
            console_handler = logging.StreamHandler(sys.stderr)
            console_handler.setLevel(logging.DEBUG if debug else logging.WARNING)
            console_handler.setFormatter(formatter)
            logger.addHandler(console_handler)
            _CONSOLE_HANDLER = console_handler

        _LOGGING_READY = True
    elif _CONSOLE_HANDLER is not None:
        _CONSOLE_HANDLER.setLevel(logging.DEBUG if debug else logging.WARNING)

    return logger


def ensure_logging() -> logging.Logger:
    """Ensure logging is initialized without downgrading an active debug configuration."""
    if not _LOGGING_READY:
        return setup_logging(debug=False)
    return logging.getLogger(LOGGER_NAME)


def log_error(msg: str) -> None:
    """Log an error message via the application's rotating logger."""
    try:
        ensure_logging().error("%s", str(msg).rstrip())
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
