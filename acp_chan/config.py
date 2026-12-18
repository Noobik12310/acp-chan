"""Paths, persistent configuration, and error logging."""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import tempfile
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import IS_WINDOWS, ROOT_DIR

if IS_WINDOWS:
    _safe_user = re.sub(r"[^a-zA-Z0-9_-]", "_", os.environ.get("USERNAME", "user")).lower()
    SERVER_NAME = f"acp-chan-{_safe_user}"
    CONFIG_DIR = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")) / "acp-chan"
    LOG_FILE = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "acp-chan" / "logs" / "acp-chan.log"
else:
    SERVER_NAME = f"acp-chan-{os.getuid()}"
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "acp-chan"
    LOG_FILE = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")) / "acp-chan" / "acp-chan.log"

CONFIG_FILE = CONFIG_DIR / "config.json"
LOCK_FILE = Path(tempfile.gettempdir()) / f"{SERVER_NAME}.lock"
SPRITES_DIR = ROOT_DIR / "sprites"
ASSETS_DIR = ROOT_DIR / "assets"

LOGGER_NAME = "acp_chan"
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUP_COUNT = 3

_LOGGING_READY = False
_CONSOLE_HANDLER: logging.Handler | None = None
_CONFIG_LOCK = threading.Lock()

DEFAULT_PERSONA = (
    "You are Agy-chan, an energetic, upbeat, warm, and enthusiastic assistant.\n"
    "Always reply in the user's language, refer to yourself in the feminine grammatical gender "
    "(when the language has gender), and bring lively, encouraging energy without cringe or fluff.\n"
    "Jump eagerly into tasks and celebrate wins, while keeping 100% technical accuracy, code quality, commands, and safety like a professional engineering agent."
)

DEFAULT_CONFIG = {
    "provider": "agy",
    "mascot": "agy",
    "model": "gemini-4-hydrogen-medium",
    "mode": "auto",
    "cwd": str(Path.home()),
    "hotkey": "win+shift+a",
    "persona_enabled": True,
    "persona_prompt": DEFAULT_PERSONA,
    "provider_prefs": {},
    "custom_agents": [],
    "auto_update": True,
    "update_branch": "main",
}


def _ensure_private_dir(path: Path) -> None:
    """Create directory and restrict permissions to owner-only on POSIX."""
    path.mkdir(parents=True, exist_ok=True)
    if not IS_WINDOWS:
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass


class _PrivateRotatingFileHandler(RotatingFileHandler):
    """RotatingFileHandler that creates log files with 0o600 permissions on POSIX."""

    def _open(self):
        if IS_WINDOWS:
            return super()._open()
        flags = os.O_CREAT | os.O_APPEND | os.O_WRONLY
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        fd = os.open(self.baseFilename, flags, 0o600)
        try:
            os.fchmod(fd, 0o600)
        except OSError:
            pass
        return os.fdopen(fd, self.mode, encoding=self.encoding, errors=self.errors)


def setup_logging(debug: bool = False) -> logging.Logger:
    """Configure rotating file logging and optional stderr mirroring (idempotent)."""
    global _LOGGING_READY, _CONSOLE_HANDLER
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.DEBUG if debug else logging.INFO)
    logger.propagate = False

    if not _LOGGING_READY:
        formatter = logging.Formatter(LOG_FORMAT)
        try:
            _ensure_private_dir(LOG_FILE.parent)
            file_handler = _PrivateRotatingFileHandler(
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


def _write_config_unlocked(cfg: dict) -> None:
    _ensure_private_dir(CONFIG_DIR)
    payload = json.dumps(cfg, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp_path = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(CONFIG_DIR))
    try:
        if not IS_WINDOWS:
            try:
                os.fchmod(fd, 0o600)
            except OSError:
                pass
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp_path, CONFIG_FILE)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _load_config_unlocked() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    try:
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            cfg.update(raw)
        else:
            log_error("config error: root JSON value is not an object")
    except FileNotFoundError:
        if CONFIG_DIR.name == "acp-chan":
            legacy_file = CONFIG_DIR.parent / "agy-chan" / "config.json"
            if legacy_file.is_file():
                try:
                    legacy_raw = json.loads(legacy_file.read_text(encoding="utf-8"))
                    if isinstance(legacy_raw, dict):
                        cfg.update(legacy_raw)
                except Exception as e:
                    log_error(f"legacy config migration error: {e}")
        _write_config_unlocked(cfg)
    except Exception as e:
        log_error(f"config error: {e}")
    return cfg


def load_config() -> dict:
    with _CONFIG_LOCK:
        return _load_config_unlocked()


def save_config(cfg: dict) -> None:
    with _CONFIG_LOCK:
        _write_config_unlocked(cfg)


def update_config(updates: dict) -> dict:
    """Atomically load, merge updates, and persist config.json."""
    with _CONFIG_LOCK:
        cfg = _load_config_unlocked()
        cfg.update(updates)
        _write_config_unlocked(cfg)
        return cfg
