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

def _default_lock_file(
    is_windows: bool | None = None,
    server_name: str | None = None,
    config_dir: Path | None = None,
    runtime_dir: str | None = None,
) -> Path:
    """Resolve the single-instance lock file path in a user-private directory on POSIX."""
    win = IS_WINDOWS if is_windows is None else is_windows
    srv = SERVER_NAME if server_name is None else server_name
    cfg_dir = CONFIG_DIR if config_dir is None else config_dir
    if win:
        return Path(tempfile.gettempdir()) / f"{srv}.lock"
    rt = os.environ.get("XDG_RUNTIME_DIR") if runtime_dir is None else runtime_dir
    if rt and os.path.isdir(rt) and os.access(rt, os.W_OK):
        return Path(rt) / f"{srv}.lock"
    return cfg_dir / f"{srv}.lock"


CONFIG_FILE = CONFIG_DIR / "config.json"
LOCK_FILE = _default_lock_file()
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
    "recent_cwds": [],
    "hotkey": "win+shift+a",
    "persona_enabled": True,
    "persona_prompt": DEFAULT_PERSONA,
    "sync_mascot_with_agent": True,
    "provider_prefs": {},
    "custom_agents": [],
    "auto_update": False,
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


def _backup_corrupt_config_unlocked(raw_bytes: bytes) -> None:
    """Preserve corrupt config.json bytes in config.json.bak atomically with owner-only mode."""
    bak_path = CONFIG_FILE.with_name(f"{CONFIG_FILE.name}.bak")
    try:
        if bak_path.is_file() and bak_path.read_bytes() == raw_bytes:
            return
        _ensure_private_dir(CONFIG_DIR)
        fd, tmp_path = tempfile.mkstemp(prefix=".config-bak-", suffix=".tmp", dir=str(CONFIG_DIR))
        try:
            if not IS_WINDOWS:
                try:
                    os.fchmod(fd, 0o600)
                except OSError:
                    pass
            with os.fdopen(fd, "wb") as f:
                f.write(raw_bytes)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
            os.replace(tmp_path, bak_path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
    except OSError as e:
        log_error(f"config backup error: {e}")


def _load_config_with_status_unlocked() -> tuple[dict, bool]:
    cfg = dict(DEFAULT_CONFIG)
    try:
        raw_bytes = CONFIG_FILE.read_bytes()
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
        return cfg, False
    except Exception as e:
        log_error(f"config error: {e}")
        return cfg, True

    try:
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        log_error(f"config error: {e}")
        _backup_corrupt_config_unlocked(raw_bytes)
        return cfg, True
    except Exception as e:
        log_error(f"config error: {e}")
        return cfg, True

    if isinstance(raw, dict):
        cfg.update(raw)
        return cfg, False
    log_error("config error: root JSON value is not an object")
    _backup_corrupt_config_unlocked(raw_bytes)
    return cfg, True


def _load_config_unlocked() -> dict:
    return _load_config_with_status_unlocked()[0]


def load_config() -> dict:
    with _CONFIG_LOCK:
        return _load_config_unlocked()


def save_config(cfg: dict) -> None:
    with _CONFIG_LOCK:
        _write_config_unlocked(cfg)


def update_config(updates: dict) -> dict:
    """Atomically load, merge updates, and persist config.json without clobbering corrupt files."""
    with _CONFIG_LOCK:
        cfg, corrupt = _load_config_with_status_unlocked()
        cfg.update(updates)
        if corrupt:
            log_error("config update skipped: corrupt config.json preserved (backup saved to config.json.bak)")
            return cfg
        _write_config_unlocked(cfg)
        return cfg
