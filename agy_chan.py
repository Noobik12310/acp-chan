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

import base64
import json
import math
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    import ctypes
    import ctypes.wintypes
    import winreg

from PyQt6.QtCore import (
    QAbstractNativeEventFilter, QBuffer, QIODevice, QObject, QPoint, QRect,
    QRectF, Qt, QTimer, pyqtSignal,
)
from PyQt6.QtGui import (
    QAction, QBrush, QColor, QFont, QIcon, QImage, QPainter, QPainterPath,
    QPen, QPixmap, QRegion, QTextOption,
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QPlainTextEdit,
    QPushButton, QScrollArea, QSizeGrip, QSizePolicy, QSystemTrayIcon,
    QTextBrowser, QTextEdit, QVBoxLayout, QWidget,
)

# ─────────────────────────── settings ───────────────────────────

APP_ID = "agy-chan"
__version__ = "0.0.1a"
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
SPRITES_DIR = Path(__file__).parent / "sprites"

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


# ─────────────────────────── sprites & platform ───────────────────────────

def set_input_mask(widget: QWidget, region: QRegion) -> None:
    """Set click mask on Wayland (wl_surface input region); Windows layered windows pass through alpha=0 automatically."""
    if IS_WINDOWS:
        return
    wh = widget.windowHandle()
    if wh is not None:
        wh.setMask(region)


def _win_workarea(point: QPoint | None = None) -> tuple[int, int, int, int]:
    """Return the Windows screen work area excluding the taskbar."""
    screen = (QApplication.screenAt(point) if point is not None else None) or QApplication.primaryScreen()
    if screen is None:
        return (0, 0, 1920, 1080)
    g = screen.availableGeometry()
    return (g.x(), g.y(), g.width(), g.height())


def _build_app_icon(sprites: SpriteSet) -> QIcon:
    """Build a square app/tray icon from the mascot sprite."""
    pm = sprites.get("sit_idle")
    if pm is not None and not pm.isNull():
        side = max(pm.width(), pm.height())
        sq = QPixmap(side, side)
        sq.fill(Qt.GlobalColor.transparent)
        p = QPainter(sq)
        p.drawPixmap((side - pm.width()) // 2, (side - pm.height()) // 2, pm)
        p.end()
        return QIcon(sq)
    icon_png = Path(__file__).parent / "assets" / "icon.png"
    if icon_png.exists():
        return QIcon(str(icon_png))
    return QIcon()


_WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_WIN_RUN_NAME = "Agy-chan"


def _win_autostart_enabled() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, _WIN_RUN_NAME)
            return bool(val)
    except FileNotFoundError:
        return False
    except Exception:
        return False


def _set_win_autostart(enabled: bool) -> None:
    if not IS_WINDOWS:
        return
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY) as k:
            if enabled:
                exe = Path(sys.executable)
                pythonw = exe.with_name("pythonw.exe")
                launcher = str(pythonw if pythonw.exists() else exe)
                winreg.SetValueEx(k, _WIN_RUN_NAME, 0, winreg.REG_SZ, f'"{launcher}" "{Path(__file__).resolve()}"')
            else:
                try:
                    winreg.DeleteValue(k, _WIN_RUN_NAME)
                except FileNotFoundError:
                    pass
    except Exception as e:
        log_error(f"autostart error: {e}")


class WinHotkeyManager(QAbstractNativeEventFilter):
    """Global Windows hotkey (RegisterHotKey) to show/hide the chat."""

    _MOD_ALT = 0x0001
    _MOD_CONTROL = 0x0002
    _MOD_SHIFT = 0x0004
    _MOD_WIN = 0x0008
    _MOD_NOREPEAT = 0x4000
    _WM_HOTKEY = 0x0312

    def __init__(self, qapp: QApplication, hotkey: str, callback):
        super().__init__()
        self._qapp = qapp
        self._callback = callback
        self._hotkey_id = 1
        self._registered = False
        self.active_label = ""
        self._sink = QWidget()
        self._sink.setFixedSize(1, 1)
        self._hwnd = int(self._sink.winId())

        candidates = [hotkey or "win+shift+a"]
        if candidates[0].lower().replace(" ", "") != "ctrl+alt+a":
            candidates.append("ctrl+alt+a")

        for spec in candidates:
            parsed = self._parse_hotkey(spec)
            if parsed is None:
                continue
            mods, vk, label = parsed
            try:
                if ctypes.windll.user32.RegisterHotKey(self._hwnd, self._hotkey_id, mods, vk):
                    self._registered = True
                    self.active_label = label
                    self._qapp.installNativeEventFilter(self)
                    break
            except Exception as e:
                log_error(f"RegisterHotKey({spec}) error: {e}")

    @classmethod
    def _parse_hotkey(cls, spec: str) -> tuple[int, int, str] | None:
        parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
        if not parts:
            return None
        mods = cls._MOD_NOREPEAT
        labels: list[str] = []
        vk: int | None = None
        for p in parts[:-1]:
            if p in ("win", "super", "meta"):
                mods |= cls._MOD_WIN
                labels.append("Win")
            elif p in ("ctrl", "control"):
                mods |= cls._MOD_CONTROL
                labels.append("Ctrl")
            elif p == "shift":
                mods |= cls._MOD_SHIFT
                labels.append("Shift")
            elif p == "alt":
                mods |= cls._MOD_ALT
                labels.append("Alt")
            else:
                return None
        key = parts[-1]
        if len(key) == 1 and ("a" <= key <= "z" or "0" <= key <= "9"):
            vk = ord(key.upper())
            labels.append(key.upper())
        elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 12:
            vk = 0x6F + int(key[1:])
            labels.append(key.upper())
        elif key == "space":
            vk = 0x20
            labels.append("Space")
        else:
            return None
        return mods, vk, "+".join(labels)

    def nativeEventFilter(self, eventType, message):
        try:
            if bytes(eventType) == b"windows_generic_MSG" and message is not None:
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == self._WM_HOTKEY and msg.wParam == self._hotkey_id:
                    QTimer.singleShot(0, self._callback)
                    return True, 0
        except Exception:
            pass
        return False, 0

    def unregister(self) -> None:
        if self._registered:
            self._registered = False
            try:
                self._qapp.removeNativeEventFilter(self)
            except Exception:
                pass
            try:
                ctypes.windll.user32.UnregisterHotKey(self._hwnd, self._hotkey_id)
            except Exception:
                pass


def _hypr_socket_cmd(cmd: str) -> str:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    rt = os.environ.get("XDG_RUNTIME_DIR")
    if not sig or not rt:
        return ""
    sock_path = os.path.join(rt, "hypr", sig, ".socket.sock")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            s.connect(sock_path)
            s.sendall(cmd.encode())
            chunks = []
            while True:
                b = s.recv(4096)
                if not b:
                    break
                chunks.append(b)
            return b"".join(chunks).decode(errors="ignore")
    except Exception:
        return ""


def _hypr_cursorpos() -> tuple[int, int] | None:
    raw = _hypr_socket_cmd("cursorpos").strip()
    if "," not in raw:
        return None
    try:
        x_s, y_s = raw.split(",", 1)
        return int(float(x_s.strip())), int(float(y_s.strip()))
    except ValueError:
        return None


def _hypr_window_pos(title: str) -> tuple[int, int] | None:
    raw = _hypr_socket_cmd("j/clients")
    if not raw:
        return None
    try:
        for c in json.loads(raw):
            if c.get("class") == APP_ID and c.get("title") == title:
                at = c.get("at") or []
                if len(at) == 2:
                    return int(at[0]), int(at[1])
    except Exception:
        pass
    return None


def _hypr_move_window(title: str, x: int, y: int) -> None:
    _hypr_socket_cmd(f'eval hl.dispatch(hl.dsp.window.move({{x={x}, y={y}, window="title:^{title}$"}}))')


def _hypr_monitor_bounds() -> tuple[int, int, int, int] | None:
    raw = _hypr_socket_cmd("j/monitors")
    if not raw:
        return None
    try:
        mons = json.loads(raw)
        mon = next((m for m in mons if m.get("focused")), mons[0] if mons else None)
        if not mon:
            return None
        return (int(mon.get("x", 0)), int(mon.get("y", 0)), int(mon.get("width", 1920)), int(mon.get("height", 1080)))
    except Exception:
        return None


def _hypr_workarea() -> tuple[int, int, int, int] | None:
    raw = _hypr_socket_cmd("j/monitors")
    if not raw:
        return None
    try:
        mons = json.loads(raw)
        mon = next((m for m in mons if m.get("focused")), mons[0] if mons else None)
        if not mon:
            return None
        mx, my = int(mon.get("x", 0)), int(mon.get("y", 0))
        mw, mh = int(mon.get("width", 1920)), int(mon.get("height", 1080))
        res = mon.get("reserved") or [0, 0, 0, 0]
        return (mx + int(res[0]), my + int(res[1]), mw - int(res[0]) - int(res[2]), mh - int(res[1]) - int(res[3]))
    except Exception:
        return None


class _PopupWindowDrag:
    """Drag the parent window via Hyprland IPC (for xdg_popup where startSystemMove is unavailable)."""

    def __init__(self, owner: QWidget):
        self._owner = owner
        self._press: QPoint | None = None
        self._origin: tuple[int, int, int, int] | None = None

    def start(self, pos: QPoint) -> None:
        self._press = pos
        self._origin = None

    def move(self, pos: QPoint) -> None:
        if self._origin is not None:
            cur = _hypr_cursorpos()
            if cur is not None:
                wx, wy, cx0, cy0 = self._origin
                _hypr_move_window(self._owner.windowTitle(), wx + cur[0] - cx0, wy + cur[1] - cy0)
            return
        if self._press is not None and (pos - self._press).manhattanLength() > 6:
            self._press = None
            title = self._owner.windowTitle()
            win_xy = _hypr_window_pos(title)
            cur_xy = _hypr_cursorpos()
            if win_xy is not None and cur_xy is not None:
                self._origin = (win_xy[0], win_xy[1], cur_xy[0], cur_xy[1])
            else:
                wh = self._owner.windowHandle()
                if wh is not None:
                    wh.startSystemMove()

    def end(self) -> bool:
        """Return True if it was a click without dragging."""
        was_click = self._press is not None and self._origin is None
        self._press = None
        self._origin = None
        return was_click


def build_sprite_region(
    pm: QPixmap, scale: float = 1.0,
    pad_x: int = 5, pad_top: int = 10, pad_bot: int = 4, step: int = 2,
) -> QRegion:
    """Build a compact QRegion hit mask from the opaque sprite silhouette."""
    im = pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    if abs(scale - 1.0) > 1e-3:
        im = im.scaled(
            max(1, round(im.width() * scale)),
            max(1, round(im.height() * scale)),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
    w, h = im.width(), im.height()
    ptr = im.constBits()
    ptr.setsize(im.sizeInBytes())
    buf = memoryview(ptr)
    region = QRegion()
    for y in range(0, h, step):
        row = y * w * 4
        x = 0
        while x < w:
            if buf[row + x * 4 + 3] > 20:
                x0 = x
                while x < w and buf[row + x * 4 + 3] > 20:
                    x += 1
                rx = max(0, x0 - pad_x)
                ry = max(0, y - pad_top)
                rw = min(w, x + pad_x) - rx
                rh = min(h + pad_bot, y + step + pad_bot) - ry
                if rw > 0 and rh > 0:
                    region = region.united(QRect(rx, ry, rw, rh))
            else:
                x += 1
    return region


class SpriteSet:
    NAMES = (
        "sit_idle", "sit_blink", "sit_sleep", "rest_phone", "rest_phone_blink",
        "peek_down", "peek_down_left", "peek_down_right", "peek_blink",
        "peek_think", "peek_call", "peek_happy_wave",
    )

    def __init__(self, directory: Path = SPRITES_DIR):
        self.pix: dict[str, QPixmap] = {}
        self._regions: dict[tuple[str, float], QRegion] = {}
        for name in self.NAMES:
            p = directory / f"{name}.png"
            if p.exists():
                pm = QPixmap(str(p))
                if not pm.isNull():
                    self.pix[name] = pm

    def get(self, name: str) -> QPixmap | None:
        return self.pix.get(name) or self.pix.get("peek_down") or self.pix.get("sit_idle")

    def get_region(self, name: str, scale: float = 1.0) -> QRegion:
        key = (name, round(scale, 3))
        if key not in self._regions:
            pm = self.get(name)
            self._regions[key] = build_sprite_region(pm, scale=scale) if pm is not None else QRegion()
        return self._regions[key]


# ─────────────────────────── Antigravity ACP ───────────────────────────

def find_agy_binary() -> str | None:
    """Locate the `agy` binary in PATH and standard install directories."""
    found = shutil.which("agy")
    if found:
        return found
    if IS_WINDOWS:
        candidates = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe",
            Path.home() / ".local" / "bin" / "agy.exe",
        ]
        for p in candidates:
            if p.is_file():
                return str(p)
        for name in ("agy.exe", "agy.cmd", "agy.bat"):
            w = shutil.which(name)
            if w:
                return w
    elif Path("/usr/bin/agy").exists():
        return "/usr/bin/agy"
    return None


class AcpClient(QObject):
    """Client for `agy acp` (Agent Client Protocol over JSON-RPC stdio)."""

    ready = pyqtSignal(list, str, list, str)              # models, cur_model, modes, cur_mode
    stream_delta = pyqtSignal(str)
    stream_end = pyqtSignal()
    turn_finished = pyqtSignal(str)                       # accumulated response text for the turn
    user_replay = pyqtSignal(str)
    tool_event = pyqtSignal(str, str, str, str, str)      # id, name, title, status, output
    permission_request = pyqtSignal(object, str, str, str, list)  # rpc_id, name, title, input, options
    info_message = pyqtSignal(str)
    error_message = pyqtSignal(str)
    busy = pyqtSignal(bool)
    status_hint = pyqtSignal(str)
    sessions_loaded = pyqtSignal(list)

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self.session_id: str | None = None
        self.available_models: list[dict] = []
        self.current_model_id: str = cfg.get("model", "")
        self.available_modes: list[dict] = []
        self.current_mode_id: str = cfg.get("mode", "auto")
        self.running = False

        self._write_lock = threading.Lock()
        self._rpc_lock = threading.Lock()
        self._connect_lock = threading.Lock()
        self._next_id = 1
        self._pending_rpc: dict[int, tuple[threading.Event, dict]] = {}
        self._open_permissions: set = set()
        self._turn_text_chunks: list[str] = []
        self._stopping = False

    # --- startup & transport ---
    def connect_async(self) -> None:
        threading.Thread(target=self._connect_thread, daemon=True).start()

    def _connect_thread(self) -> None:
        try:
            self._ensure_connected()
        except Exception as e:
            log_error(f"ACP connect error: {e}")
            self.error_message.emit(f"{e}\nHint: run `agy` (or `agy login`) in a terminal if the CLI is not signed in.")

    def _ensure_connected(self) -> None:
        with self._connect_lock:
            if self.proc is not None and self.proc.poll() is None and self.session_id:
                return
            self._terminate_proc()
            agy_bin = find_agy_binary()
            if not agy_bin or not Path(agy_bin).exists():
                if IS_WINDOWS:
                    raise RuntimeError("`agy.exe` not found. Install the CLI in PowerShell:\nirm https://antigravity.google/cli/install.ps1 | iex")
                raise RuntimeError("`agy` binary not found.")
            cwd = self.cfg.get("cwd") or str(Path.home())
            if not Path(cwd).is_dir():
                cwd = str(Path.home())

            self._stopping = False
            self.session_id = None
            self._open_permissions.clear()
            popen_kwargs: dict = {
                "stdin": subprocess.PIPE,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "bufsize": 1,
                "cwd": cwd,
            }
            if IS_WINDOWS:
                popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            self.proc = subprocess.Popen([agy_bin, "acp"], **popen_kwargs)
            threading.Thread(target=self._reader_loop, args=(self.proc,), daemon=True).start()
            threading.Thread(target=self._stderr_loop, args=(self.proc,), daemon=True).start()

            init = self._rpc(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientCapabilities": {},
                    "clientInfo": {"name": APP_ID, "version": __version__},
                },
                timeout=20.0,
            )
            if "error" in init:
                raise RuntimeError(init["error"].get("message", "Initialize failed"))

            sess = self._rpc("session/new", {"cwd": cwd, "mcpServers": []}, timeout=25.0)
            if "error" in sess:
                raise RuntimeError(sess["error"].get("message", "session/new failed"))
            res = sess.get("result") or {}
            self._apply_session_meta(res)
            self._apply_saved_prefs()
            self.ready.emit(
                self.available_models,
                self.current_model_id,
                self.available_modes,
                self.current_mode_id,
            )

    def _apply_session_meta(self, res: dict) -> None:
        self.session_id = res.get("sessionId")
        models_info = res.get("models") or {}
        if models_info.get("availableModels"):
            self.available_models = models_info["availableModels"]
        if models_info.get("currentModelId"):
            self.current_model_id = models_info["currentModelId"]
        modes_info = res.get("modes") or {}
        if modes_info.get("availableModes"):
            self.available_modes = modes_info["availableModes"]
        if modes_info.get("currentModeId"):
            self.current_mode_id = modes_info["currentModeId"]

    def _apply_saved_prefs(self) -> None:
        if not self.session_id:
            return
        wanted_model = self.cfg.get("model")
        model_ids = {m.get("modelId") for m in self.available_models}
        if wanted_model and wanted_model in model_ids and wanted_model != self.current_model_id:
            r = self._rpc("session/set_model", {"sessionId": self.session_id, "modelId": wanted_model}, timeout=15.0)
            if "error" not in r:
                self.current_model_id = wanted_model

        wanted_mode = self.cfg.get("mode")
        mode_ids = {m.get("id") for m in self.available_modes}
        if wanted_mode and wanted_mode in mode_ids and wanted_mode != self.current_mode_id:
            r = self._rpc("session/set_mode", {"sessionId": self.session_id, "modeId": wanted_mode}, timeout=15.0)
            if "error" not in r:
                self.current_mode_id = wanted_mode

    def _send_json(self, obj: dict) -> None:
        proc = self.proc
        if proc is None or proc.stdin is None:
            raise RuntimeError("ACP process is not running.")
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        with self._write_lock:
            proc.stdin.write(line)
            proc.stdin.flush()

    def _rpc(self, method: str, params: dict, timeout: float | None = 25.0) -> dict:
        ev = threading.Event()
        box: dict = {}
        with self._rpc_lock:
            req_id = self._next_id
            self._next_id += 1
            self._pending_rpc[req_id] = (ev, box)
        try:
            self._send_json({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
            if not ev.wait(timeout):
                raise TimeoutError(f"Timed out waiting for agy ({method})")
            return box.get("msg") or {"error": {"message": "Empty response from agy"}}
        finally:
            with self._rpc_lock:
                self._pending_rpc.pop(req_id, None)

    def _wake_all_pending(self, reason: str) -> None:
        with self._rpc_lock:
            items = list(self._pending_rpc.values())
            self._pending_rpc.clear()
        for ev, box in items:
            box["msg"] = {"error": {"message": reason}}
            ev.set()

    def _reader_loop(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except Exception as e:
                    log_error(f"ACP invalid JSON: {e}: {line[:200]}")
                    continue
                if "id" in msg and "method" not in msg:
                    with self._rpc_lock:
                        waiter = self._pending_rpc.get(msg["id"])
                    if waiter:
                        waiter[1]["msg"] = msg
                        waiter[0].set()
                elif "method" in msg:
                    self._handle_incoming(msg)
        except Exception as e:
            log_error(f"ACP reader error: {e}")
        finally:
            self._wake_all_pending("Connection to agy acp closed.")
            if not self._stopping:
                self.session_id = None

    def _stderr_loop(self, proc: subprocess.Popen) -> None:
        assert proc.stderr is not None
        try:
            for raw in proc.stderr:
                line = raw.strip()
                if line:
                    log_error(f"agy stderr: {line}")
        except Exception:
            pass

    def _handle_incoming(self, msg: dict) -> None:
        method = msg.get("method")
        params = msg.get("params") or {}

        if method == "session/request_permission":
            raw_id = msg["id"]
            tc = params.get("toolCall") or {}
            name = tc.get("name") or "tool"
            title = tc.get("title") or ""
            raw_in = tc.get("rawInput") or tc.get("args") or {}
            options = params.get("options") or []
            if name == "run_command" and isinstance(raw_in, dict) and raw_in.get("CommandLine"):
                preview = str(raw_in["CommandLine"])
            elif raw_in:
                preview = json.dumps(raw_in, ensure_ascii=False)
                if len(preview) > 400:
                    preview = preview[:400] + "…"
            else:
                preview = ""
            self._open_permissions.add(raw_id)
            self.stream_end.emit()
            self.permission_request.emit(raw_id, name, title, preview, options)
            return

        if method != "session/update":
            return

        upd = params.get("update") or {}
        kind = upd.get("sessionUpdate", "")

        if kind == "agent_message_chunk":
            text = (upd.get("content") or {}).get("text", "")
            if text:
                if self.running:
                    self._turn_text_chunks.append(text)
                self.stream_delta.emit(text)
        elif kind == "agent_thought_chunk":
            self.status_hint.emit("thinking…")
        elif kind == "user_message_chunk":
            text = (upd.get("content") or {}).get("text", "")
            if text:
                self.user_replay.emit(text)
        elif kind in ("tool_call", "tool_call_update"):
            status = upd.get("status") or ""
            if status in ("pending", "in_progress"):
                self.stream_end.emit()
            tid = upd.get("toolCallId") or ""
            name = upd.get("name") or "tool"
            title = upd.get("title") or ""
            raw_out = upd.get("rawOutput")
            if isinstance(raw_out, (dict, list)):
                out_str = json.dumps(raw_out, ensure_ascii=False)
            elif raw_out is None:
                out_str = ""
            else:
                out_str = str(raw_out)
            if len(out_str) > 600:
                out_str = out_str[:600] + "…"
            self.tool_event.emit(tid, name, title, status, out_str)
        elif kind == "current_mode_update":
            mode_id = upd.get("currentModeId")
            if mode_id:
                self.current_mode_id = mode_id
                self.ready.emit(
                    self.available_models,
                    self.current_model_id,
                    self.available_modes,
                    self.current_mode_id,
                )

    # --- user actions ---
    def send_prompt(self, text: str, image_b64: str | None = None) -> None:
        if self.running:
            return
        self.running = True
        self._turn_text_chunks = []
        self.busy.emit(True)
        threading.Thread(target=self._prompt_thread, args=(text, image_b64), daemon=True).start()

    def _prompt_thread(self, text: str, image_b64: str | None) -> None:
        try:
            self._ensure_connected()
            prompt: list[dict] = []
            if image_b64:
                prompt.append({"type": "image", "mimeType": "image/jpeg", "data": image_b64})
            prompt.append({"type": "text", "text": text})
            resp = self._rpc("session/prompt", {"sessionId": self.session_id, "prompt": prompt}, timeout=None)
            self.stream_end.emit()
            if "error" in resp:
                msg = resp["error"].get("message", "Prompt execution failed")
                log_error(f"ACP prompt error: {msg}")
                self.error_message.emit(msg)
            else:
                self.turn_finished.emit("".join(self._turn_text_chunks))
        except Exception as e:
            self.stream_end.emit()
            log_error(f"ACP prompt exception: {e}")
            self.error_message.emit(str(e))
        finally:
            self.running = False
            self.busy.emit(False)

    def reply_permission(self, raw_id, option_id: str | None) -> None:
        if raw_id not in self._open_permissions:
            return
        self._open_permissions.discard(raw_id)
        outcome = {"outcome": "cancelled"} if option_id is None else {"outcome": "selected", "optionId": option_id}
        try:
            self._send_json({"jsonrpc": "2.0", "id": raw_id, "result": {"outcome": outcome}})
        except Exception as e:
            log_error(f"reply_permission error: {e}")

    def cancel(self) -> None:
        for pid in list(self._open_permissions):
            self.reply_permission(pid, None)
        if self.session_id and self.proc and self.proc.poll() is None:
            try:
                self._send_json({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": self.session_id}})
            except Exception as e:
                log_error(f"cancel error: {e}")

    def set_model(self, model_id: str, label: str = "") -> None:
        def work():
            try:
                self._ensure_connected()
                r = self._rpc("session/set_model", {"sessionId": self.session_id, "modelId": model_id}, timeout=15.0)
                if "error" in r:
                    self.error_message.emit(r["error"].get("message", "Failed to switch model"))
                    return
                self.current_model_id = model_id
                self.cfg["model"] = model_id
                stored = load_config()
                stored["model"] = model_id
                save_config(stored)
                self.ready.emit(self.available_models, self.current_model_id, self.available_modes, self.current_mode_id)
                self.info_message.emit(f"Model: {label or model_id}")
            except Exception as e:
                self.error_message.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def set_mode(self, mode_id: str, label: str = "") -> None:
        def work():
            try:
                self._ensure_connected()
                r = self._rpc("session/set_mode", {"sessionId": self.session_id, "modeId": mode_id}, timeout=15.0)
                if "error" in r:
                    self.error_message.emit(r["error"].get("message", "Failed to switch mode"))
                    return
                self.current_mode_id = mode_id
                self.cfg["mode"] = mode_id
                stored = load_config()
                stored["mode"] = mode_id
                save_config(stored)
                self.ready.emit(self.available_models, self.current_model_id, self.available_modes, self.current_mode_id)
                self.info_message.emit(f"Mode: {label or mode_id}")
            except Exception as e:
                self.error_message.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def new_session(self) -> None:
        if self.running:
            return
        self._open_permissions.clear()

        def work():
            try:
                self._ensure_connected()
                cwd = self.cfg.get("cwd") or str(Path.home())
                r = self._rpc("session/new", {"cwd": cwd, "mcpServers": []}, timeout=25.0)
                if "error" in r:
                    self.error_message.emit(r["error"].get("message", "Failed to create chat"))
                    return
                self._apply_session_meta(r.get("result") or {})
                self._apply_saved_prefs()
                self.ready.emit(self.available_models, self.current_model_id, self.available_modes, self.current_mode_id)
                self.info_message.emit("New chat.")
            except Exception as e:
                self.error_message.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def list_sessions(self) -> None:
        def work():
            try:
                self._ensure_connected()
                r = self._rpc("session/list", {}, timeout=15.0)
                if "error" in r:
                    self.error_message.emit(r["error"].get("message", "Failed to load history"))
                    return
                sessions = (r.get("result") or {}).get("sessions") or []
                self.sessions_loaded.emit(sessions[:15])
            except Exception as e:
                self.error_message.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def load_session(self, session_id: str, cwd: str) -> None:
        if self.running:
            return
        self._open_permissions.clear()

        def work():
            try:
                self._ensure_connected()
                target_cwd = cwd if cwd and Path(cwd).is_dir() else (self.cfg.get("cwd") or str(Path.home()))
                r = self._rpc(
                    "session/load",
                    {"sessionId": session_id, "cwd": target_cwd, "mcpServers": []},
                    timeout=25.0,
                )
                self.stream_end.emit()
                if "error" in r:
                    self.error_message.emit(r["error"].get("message", "Failed to open chat"))
                    return
                self._apply_session_meta(r.get("result") or {})
                self.ready.emit(self.available_models, self.current_model_id, self.available_modes, self.current_mode_id)
            except Exception as e:
                self.stream_end.emit()
                self.error_message.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def _terminate_proc(self) -> None:
        proc = self.proc
        self.proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def shutdown(self) -> None:
        self._stopping = True
        self.cancel()
        self._terminate_proc()


# ─────────────────────────── mascot effects ───────────────────────────

def draw_pixmap_tilted(p: QPainter, pm: QPixmap, x: float, y: float, deg: float) -> None:
    if abs(deg) < 0.05:
        p.drawPixmap(QPoint(round(x), round(y)), pm)
        return
    p.save()
    px = x + pm.width() / 2.0
    py = y + pm.height()
    p.translate(px, py)
    p.rotate(deg)
    p.drawPixmap(QPoint(round(-pm.width() / 2.0), round(-pm.height())), pm)
    p.restore()


def draw_sparkles(p: QPainter, cx: float, cy: float, phase: float, radius: float = 34.0) -> None:
    colors = (QColor("#56ccf2"), QColor("#9a8cff"), QColor("#f29bd4"))
    p.save()
    for i in range(3):
        ang = phase * 1.9 + i * (2.0 * math.pi / 3.0)
        sx = cx + math.cos(ang) * radius
        sy = cy + math.sin(ang * 1.3) * 14.0
        alpha = int(155 + 90 * math.sin(phase * 3.2 + i * 1.7))
        c = QColor(colors[i])
        c.setAlpha(max(40, min(255, alpha)))
        sz = 5.0 + 1.8 * math.sin(phase * 2.5 + i)
        star = QPainterPath()
        star.moveTo(sx, sy - sz)
        star.quadTo(sx, sy, sx + sz, sy)
        star.quadTo(sx, sy, sx, sy + sz)
        star.quadTo(sx, sy, sx - sz, sy)
        star.quadTo(sx, sy, sx, sy - sz)
        p.fillPath(star, c)
    p.restore()


def draw_thought_cloud(p: QPainter, cx: float, cy: float, phase: float, max_w: float | None = None) -> None:
    if max_w is not None:
        cx = min(cx, max_w - 42.0)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    bg = QColor("#202436")
    bg.setAlpha(235)
    p.setBrush(QBrush(bg))
    p.setPen(QPen(QColor("#69c7ff"), 1.3))
    p.drawEllipse(QRectF(cx - 26, cy + 16, 6, 6))
    p.drawEllipse(QRectF(cx - 18, cy + 7, 9, 9))
    cloud = QRectF(cx - 10, cy - 16, 46, 24)
    p.drawRoundedRect(cloud, 12, 12)
    for i in range(3):
        b = 0.5 + 0.5 * math.sin(phase * 4.5 - i * 1.0)
        dc = QColor("#9cd4ff")
        dc.setAlpha(int(100 + 155 * b))
        p.setBrush(dc)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(cx + i * 11, cy - 6 - b * 2.5, 5, 5))
    p.restore()


def draw_dream_bubble(p: QPainter, cx: float, cy: float, phase: float) -> None:
    icons = ("✦", "♡", "☁", "⚡")
    idx = int(phase / 2.2) % len(icons)
    bob = math.sin(phase * 1.8) * 2.5
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    bg = QColor("#24223a")
    bg.setAlpha(230)
    p.setBrush(QBrush(bg))
    p.setPen(QPen(QColor("#a89cff"), 1.3))
    p.drawEllipse(QRectF(cx - 18, cy + 14 + bob * 0.4, 5, 5))
    p.drawEllipse(QRectF(cx - 11, cy + 6 + bob * 0.7, 8, 8))
    rect = QRectF(cx - 3, cy - 18 + bob, 32, 24)
    p.drawRoundedRect(rect, 12, 12)
    p.setPen(QColor("#f29bd4" if idx % 2 else "#7fd8ff"))
    font = QFont()
    font.setPixelSize(13)
    p.setFont(font)
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, icons[idx])
    p.restore()


def draw_phone_glow(p: QPainter, cx: float, cy: float, phase: float) -> None:
    p.save()
    pulse = 0.5 + 0.5 * math.sin(phase * 3.5)
    c = QColor("#69d2ff")
    c.setAlpha(int(30 + 45 * pulse))
    p.setBrush(c)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QRectF(cx - 16, cy - 11, 32, 22))
    p.restore()


def draw_done_sparkles(p: QPainter, cx: float, cy: float, phase: float) -> None:
    palette = (QColor("#ffd166"), QColor("#f29bd4"), QColor("#56ccf2"))
    p.save()
    for i in range(5):
        prog = (phase * 0.75 + i * 0.2) % 1.0
        ang = -math.pi * 0.85 + i * 0.42
        dist = 32.0 + prog * 34.0
        sx = cx + math.cos(ang) * dist * 1.15
        sy = cy + math.sin(ang) * dist * 0.65 - prog * 14.0
        alpha = int(240 * math.sin(prog * math.pi))
        c = QColor(palette[i % len(palette)])
        c.setAlpha(max(0, min(255, alpha)))
        sz = 4.5 + 2.5 * math.sin(prog * math.pi)
        star = QPainterPath()
        star.moveTo(sx, sy - sz)
        star.quadTo(sx, sy, sx + sz, sy)
        star.quadTo(sx, sy, sx, sy + sz)
        star.quadTo(sx, sy, sx - sz, sy)
        star.quadTo(sx, sy, sx, sy - sz)
        p.fillPath(star, c)
    p.restore()


def draw_call_burst(p: QPainter, cx: float, cy: float, phase: float) -> None:
    p.save()
    pulse = 0.5 + 0.5 * math.sin(phase * 7.5)
    c = QColor("#ffd166" if pulse > 0.5 else "#f29bd4")
    c.setAlpha(int(150 + 100 * pulse))
    p.setPen(QPen(c, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for ang_deg in (-55, -25, 5):
        ang = math.radians(ang_deg)
        r0 = 8.0 + pulse * 3.0
        r1 = 16.0 + pulse * 4.0
        p.drawLine(
            QPoint(round(cx + math.cos(ang) * r0), round(cy + math.sin(ang) * r0)),
            QPoint(round(cx + math.cos(ang) * r1), round(cy + math.sin(ang) * r1)),
        )
    p.restore()


def draw_sleep_zs(p: QPainter, ox: float, oy: float, phase: float, count: int = 3) -> None:
    p.save()
    font = QFont()
    font.setBold(True)
    items = (("z", 11), ("Z", 14), ("Z", 17))[:count]
    for i, (ch, sz) in enumerate(items):
        prog = (phase * 0.38 + i * 0.33) % 1.0
        alpha = int(255 * math.sin(prog * math.pi))
        x = ox + math.sin(prog * 4.5 + i) * 6.0 + prog * 14.0
        y = oy - prog * 34.0
        font.setPixelSize(sz)
        p.setFont(font)
        p.setPen(QColor(150, 220, 255, max(0, min(255, alpha))))
        p.drawText(QPoint(int(x), int(y)), ch)
    p.restore()


def draw_call_pill(
    p: QPainter, text: str, x: float, y: float, pulse: float,
    accent: str = "#f29bd4", max_w: float | None = None,
) -> None:
    p.save()
    font = QFont()
    font.setPixelSize(11)
    font.setBold(True)
    p.setFont(font)
    fm = p.fontMetrics()
    tw = fm.horizontalAdvance(text) + 16
    th = 22
    if max_w is not None:
        x = max(6.0, min(x, max_w - tw - 6.0))
    rect = QRectF(x, y, tw, th)
    bg = QColor("#2a2240")
    border = QColor(accent if pulse > 0.5 else "#69c7ff")
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QBrush(bg))
    p.setPen(QPen(border, 1.5))
    p.drawRoundedRect(rect, 11, 11)
    p.setPen(QColor("#ffffff"))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    p.restore()


# ─────────────────────────── mascot (collapsed) ───────────────────────────

class MascotCanvas(QWidget):
    """Mascot popup window (xdg_popup): receives clicks outside the 10x10 anchor and stays hidden from screenshotters."""

    def __init__(self, owner: MascotWindow):
        super().__init__(owner, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self._owner = owner
        self._drag = _PopupWindowDrag(owner)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setFixedSize(owner.CANVAS_W, owner.CANVAS_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Agy-chan — click to open chat")

    def paintEvent(self, _):
        p = QPainter(self)
        self._owner._paint_mascot(p, self.width(), self.height())

    def enterEvent(self, e) -> None:
        self._owner._hover = True
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self._owner._hover = False
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag.start(e.position().toPoint())
            self._owner.wake()

    def mouseMoveEvent(self, e):
        self._drag.move(e.position().toPoint())

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._drag.end():
            self._owner.clicked.emit()

    def contextMenuEvent(self, e):
        self._owner._open_context_menu(e.globalPos(), parent=self)


class MascotWindow(QWidget):
    """Mascot window (10x10 anchor + canvas on Wayland; single translucent window on Windows)."""
    clicked = pyqtSignal()
    quit_requested = pyqtSignal()
    reset_position_requested = pyqtSignal()

    ANCHOR_SIZE = 10
    CANVAS_W = 188
    CANVAS_H = 184
    CANVAS_OX = -178
    CANVAS_OY = -174

    SLEEP_IDLE_SECS = 35.0
    REST_MODES = ("sit", "phone", "nod")
    SLEEP_MODES = ("sleep_zzz", "sleep_dream")

    def __init__(self, sprites: SpriteSet):
        super().__init__()
        self.sprites = sprites
        self.setWindowTitle("Agy-chan")
        if IS_WINDOWS:
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setFixedSize(self.CANVAS_W, self.CANVAS_H)
            self.setMouseTracking(True)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setFixedSize(self.ANCHOR_SIZE, self.ANCHOR_SIZE)
        self.setToolTip("Agy-chan — click to open chat")

        self._allow_close = False
        self._busy = False
        self._call_reason = ""
        self._done_until = 0.0
        self._done_variant = 0
        self._manual_sleep = False
        self._sleeping_now = False
        self._sleep_mode = "sleep_zzz"
        self._rest_mode = "sit"
        self._next_rest_switch = time.monotonic() + random.uniform(22.0, 38.0)

        self._hover = False
        self._hover_lift = 0.0
        self._last_wake = time.monotonic()

        self._t = 0.0
        self._blink_until = 0.0
        self._next_blink = time.monotonic() + random.uniform(2.6, 5.0)
        self._double_blink = False
        self._last_mask_key: tuple | None = None

        self._win_press_pos: QPoint | None = None
        self._win_origin: QPoint | None = None
        self._win_dragging = False

        self.canvas: MascotCanvas | None = None if IS_WINDOWS else MascotCanvas(self)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def _attach_canvas(self, force_reposition: bool = False) -> None:
        if self.canvas is None or not self.isVisible():
            return
        target = self.mapToGlobal(QPoint(self.CANVAS_OX, self.CANVAS_OY))
        if self.canvas.isVisible() and (force_reposition or self.canvas.pos() != target):
            self.canvas.hide()
        self.canvas.move(target)
        if not self.canvas.isVisible():
            self.canvas.show()
        self._update_mask()
        self.canvas.update()

    def _recenter_canvas_if_slid(self) -> None:
        if self.canvas is None or not self.isVisible():
            return
        target = self.mapToGlobal(QPoint(self.CANVAS_OX, self.CANVAS_OY))
        if not self.canvas.isVisible() or self.canvas.pos() != target:
            self._attach_canvas(force_reposition=True)

    def _repaint(self) -> None:
        if self.canvas is None:
            if self.isVisible():
                self.update()
        elif self.canvas.isVisible():
            self.canvas.update()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if busy:
            self._done_until = 0.0
            self._manual_sleep = False
            self._sleeping_now = False
            self._last_wake = time.monotonic()
        self._sync_mask()
        self._repaint()

    def set_call_reason(self, reason: str) -> None:
        self._call_reason = reason
        if reason:
            self._done_until = 0.0
            self._manual_sleep = False
            self._sleeping_now = False
            self._last_wake = time.monotonic()
        self._sync_mask()
        self._repaint()

    def trigger_done(self) -> None:
        self._done_variant = random.randint(0, 1)
        self._done_until = time.monotonic() + 6.0
        self._manual_sleep = False
        self._sleeping_now = False
        self._last_wake = time.monotonic()
        self._sync_mask()
        self._repaint()

    def clear_done(self) -> None:
        if self._done_until:
            self._done_until = 0.0
            self._sync_mask()
            self._repaint()

    def wake(self) -> None:
        self._manual_sleep = False
        self._sleeping_now = False
        self._last_wake = time.monotonic()
        self._sync_mask()
        self._repaint()

    def _enter_sleep(self, manual: bool = False) -> None:
        if not self._sleeping_now:
            self._sleep_mode = random.choice(self.SLEEP_MODES)
        self._sleeping_now = True
        if manual:
            self._manual_sleep = True

    def _is_sleeping(self) -> bool:
        if self._call_reason or self._busy or time.monotonic() < self._done_until:
            return False
        if self._manual_sleep:
            return True
        return (time.monotonic() - self._last_wake) >= self.SLEEP_IDLE_SECS

    def _mask_state_key(self) -> tuple:
        now = time.monotonic()
        sleeping = self._is_sleeping()
        done_active = now < self._done_until and not self._busy and not self._call_reason
        if self._call_reason:
            return ("call", int(self._t / 3.5) % 2, self._call_reason)
        if done_active:
            return ("done", self._done_variant)
        if self._busy:
            return ("busy", int(self._t / 5.0) % 2)
        if sleeping:
            return ("sleep", self._sleep_mode)
        return ("rest", self._rest_mode)

    def _update_mask(self) -> None:
        key = self._mask_state_key()
        self._last_mask_key = key
        if self.canvas is None:
            return
        kind = key[0]
        if kind == "call":
            sp_name = "peek_call" if key[1] == 0 else "peek_happy_wave"
        elif kind == "done":
            sp_name = "peek_happy_wave" if key[1] == 0 else "peek_call"
        elif kind == "busy":
            sp_name = "peek_think"
        elif kind == "sleep":
            sp_name = "sit_sleep"
        else:
            sp_name = "rest_phone" if key[1] == "phone" else "sit_idle"

        set_input_mask(self, QRegion())
        pm = self.sprites.get(sp_name)
        if pm is None:
            set_input_mask(self.canvas, QRegion())
            return
        ox = round((self.CANVAS_W - pm.width()) / 2.0)
        oy = round(self.CANVAS_H - pm.height() - 4.0)
        region = QRegion(self.sprites.get_region(sp_name, scale=1.0))
        region.translate(ox, oy)
        set_input_mask(self.canvas, region)

    def _sync_mask(self) -> None:
        if self._mask_state_key() != self._last_mask_key:
            self._update_mask()

    def _cycle_pose(self) -> None:
        if self._is_sleeping():
            self._sleep_mode = self.SLEEP_MODES[(self.SLEEP_MODES.index(self._sleep_mode) + 1) % len(self.SLEEP_MODES)]
        else:
            choices = [m for m in self.REST_MODES if m != self._rest_mode]
            self._rest_mode = random.choice(choices)
            self._next_rest_switch = time.monotonic() + random.uniform(24.0, 42.0)
        self._sync_mask()
        self._repaint()

    def _tick(self) -> None:
        now = time.monotonic()
        self._t += 0.033
        sleeping = self._is_sleeping()
        target_lift = 5.0 if (self._hover and not sleeping) else 0.0
        self._hover_lift += (target_lift - self._hover_lift) * 0.28

        if sleeping and not self._sleeping_now:
            self._enter_sleep(manual=False)
        elif not sleeping:
            self._sleeping_now = False

        if not sleeping and not self._busy and not self._call_reason and now >= self._next_rest_switch:
            choices = [m for m in self.REST_MODES if m != self._rest_mode]
            self._rest_mode = random.choice(choices)
            self._next_rest_switch = now + random.uniform(22.0, 42.0)

        if now >= self._next_blink and not sleeping and self._rest_mode != "nod":
            self._blink_until = now + 0.14
            if not self._double_blink and random.random() < 0.22:
                self._double_blink = True
                self._next_blink = now + 0.24
            else:
                self._double_blink = False
                self._next_blink = now + random.uniform(2.6, 5.2)

        self._sync_mask()
        self._repaint()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        if IS_WINDOWS:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            self._paint_mascot(p, self.width(), self.height())

    def _paint_mascot(self, p: QPainter, cw: int, ch: int) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        now = time.monotonic()
        blinking = now < self._blink_until
        sleeping = self._is_sleeping()
        done_active = now < self._done_until and not self._busy and not self._call_reason
        deg = 0.0
        dx = 0.0

        if self._call_reason:
            alt = int(self._t / 3.5) % 2
            key = "peek_call" if alt == 0 else "peek_happy_wave"
            dy = (-abs(math.sin(self._t * 5.2)) * 6.0 if alt == 0 else -abs(math.sin(self._t * 4.2)) * 3.5) - self._hover_lift
            deg = 0.0 if alt == 0 else math.sin(self._t * 5.5) * 3.0
        elif done_active:
            key = "peek_happy_wave" if self._done_variant == 0 else "peek_call"
            dy = -abs(math.sin(self._t * 5.0)) * 5.0 - self._hover_lift
            deg = math.sin(self._t * 4.0) * 2.5
        elif self._busy:
            alt = int(self._t / 5.0) % 2
            key = "peek_think"
            dy = math.sin(self._t * 2.4) * 1.8 - self._hover_lift
            dx = math.sin(self._t * 1.5) * 1.5
            deg = math.sin(self._t * 1.6) * 2.2 if alt == 0 else 0.0
        elif sleeping:
            key = "sit_sleep"
            dy = math.sin(self._t * 1.4) * 1.5 - self._hover_lift
            deg = -3.0 if self._sleep_mode == "sleep_dream" else 0.0
        elif self._rest_mode == "phone":
            key = "rest_phone_blink" if blinking else "rest_phone"
            dy = math.sin(self._t * 2.2) * 1.6 + abs(math.sin(self._t * 7.0)) * 0.5 - self._hover_lift
        elif self._rest_mode == "nod":
            # nodding off: smooth downward droop followed by a quick startle
            cycle = self._t % 4.5
            if cycle < 3.4:
                droop = math.sin((cycle / 3.4) * (math.pi * 0.5))
                deg = droop * 4.2
                dy = droop * 2.5 - self._hover_lift
                key = "sit_blink"
            elif cycle < 3.7:
                deg = -1.2
                dy = -2.0 - self._hover_lift
                key = "sit_idle"
            else:
                deg = 0.0
                dy = math.sin(self._t * 2.2) * 1.5 - self._hover_lift
                key = "sit_idle"
        else:
            key = "sit_blink" if blinking else "sit_idle"
            dy = math.sin(self._t * 2.3) * 2.0 - self._hover_lift
            deg = math.sin(self._t * 1.2) * 2.0

        pm = self.sprites.get(key)
        if pm is not None:
            x = (cw - pm.width()) / 2.0 + dx
            y = ch - pm.height() - 4.0 + dy
            if self._rest_mode == "phone" and not sleeping and not self._busy and not self._call_reason and not done_active:
                draw_phone_glow(p, cw * 0.57, ch * 0.49 + dy, self._t)
            draw_pixmap_tilted(p, pm, x, y, deg)
        else:
            r = QRect(0, 0, cw, ch).adjusted(58, 58, -58, -58)
            p.setBrush(QColor("#7c6cff"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(r)

        if self._call_reason:
            pulse = 0.5 + 0.5 * math.sin(self._t * 6.0)
            if int(self._t / 3.5) % 2 == 1:
                draw_call_burst(p, cw * 0.72, 34.0 + dy, self._t)
            draw_call_pill(p, self._call_reason, 22.0, 6.0 + dy * 0.5, pulse)
        elif done_active:
            pulse = 0.5 + 0.5 * math.sin(self._t * 6.0)
            draw_done_sparkles(p, cw / 2.0, 62.0 + dy, self._t)
            draw_call_pill(p, "Done!", 58.0, 6.0 + dy * 0.5, pulse, accent="#ffd166")
        elif self._busy:
            if int(self._t / 5.0) % 2 == 0:
                draw_sparkles(p, cw / 2.0, 58.0 + dy, self._t, radius=54.0)
            else:
                draw_thought_cloud(p, cw * 0.72, 24.0 + dy, self._t)
        elif sleeping:
            if self._sleep_mode == "sleep_dream":
                draw_dream_bubble(p, cw * 0.74, 28.0 + dy, self._t)
                draw_sleep_zs(p, cw * 0.25, 48.0 + dy, self._t, count=1)
            else:
                draw_sleep_zs(p, cw * 0.70, 42.0 + dy, self._t, count=3)

    def enterEvent(self, e) -> None:
        if IS_WINDOWS:
            self._hover = True
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        if IS_WINDOWS:
            self._hover = False
        super().leaveEvent(e)

    def mousePressEvent(self, e) -> None:
        if IS_WINDOWS and e.button() == Qt.MouseButton.LeftButton:
            self._win_press_pos = e.globalPosition().toPoint()
            self._win_origin = self.pos()
            self._win_dragging = False
            self.wake()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if IS_WINDOWS and self._win_press_pos is not None and self._win_origin is not None:
            gp = e.globalPosition().toPoint()
            delta = gp - self._win_press_pos
            if not self._win_dragging and delta.manhattanLength() > 6:
                self._win_dragging = True
            if self._win_dragging:
                self.move(self._win_origin + delta)
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        if IS_WINDOWS and e.button() == Qt.MouseButton.LeftButton and self._win_press_pos is not None:
            was_click = not self._win_dragging
            self._win_press_pos = None
            self._win_origin = None
            self._win_dragging = False
            if was_click:
                self.clicked.emit()
            return
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e) -> None:
        if IS_WINDOWS:
            self._open_context_menu(e.globalPos(), parent=self)
            return
        super().contextMenuEvent(e)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self._timer.isActive():
            self._timer.start(33)
        if self.canvas is not None:
            self._attach_canvas()
            QTimer.singleShot(50, self._attach_canvas)
            QTimer.singleShot(260, self._recenter_canvas_if_slid)

    def hideEvent(self, e) -> None:
        self._timer.stop()
        if self.canvas is not None:
            self.canvas.hide()
        super().hideEvent(e)

    def closeEvent(self, e) -> None:
        if not self._allow_close:
            e.ignore()

    def _open_context_menu(self, global_pos: QPoint, parent: QWidget | None = None) -> None:
        m = QMenu(parent or self)
        open_act = QAction("Open chat", m)
        open_act.triggered.connect(self.clicked.emit)
        m.addAction(open_act)

        pose_act = QAction("Switch pose", m)
        pose_act.triggered.connect(self._cycle_pose)
        m.addAction(pose_act)

        sleep_lbl = "Wake up" if self._is_sleeping() else "Sleep"
        sleep_act = QAction(sleep_lbl, m)
        sleep_act.triggered.connect(self._toggle_sleep)
        m.addAction(sleep_act)

        if IS_WINDOWS:
            reset_act = QAction("Reset position", m)
            reset_act.triggered.connect(self.reset_position_requested.emit)
            m.addAction(reset_act)

        m.addSeparator()
        quit_act = QAction("Quit", m)
        quit_act.triggered.connect(self.quit_requested.emit)
        m.addAction(quit_act)
        m.exec(global_pos)

    def _toggle_sleep(self) -> None:
        if self._is_sleeping():
            self.wake()
        else:
            self._enter_sleep(manual=True)
            self._repaint()


# ─────────────────────────── peeking mascot stage ───────────────────────────

class PeekStage(QWidget):
    """Peeking mascot stage above the chat window: clickable and draggable."""
    poked = pyqtSignal()

    GAZE_POSES = ("peek_down", "peek_down_left", "peek_down_right")
    SCALE = 0.85

    def __init__(self, sprites: SpriteSet, owner: QWidget):
        if IS_WINDOWS:
            super().__init__(owner)
        else:
            super().__init__(owner, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.sprites = sprites
        self._owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        if IS_WINDOWS:
            self.setFixedHeight(108)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Drag to move · Right-click to minimize")

        self._busy = False
        self._busy_style = 0
        self._call_reason = ""
        self._done_until = 0.0
        self._done_style = 0
        self._gaze = "peek_down"
        self._next_gaze = time.monotonic() + random.uniform(2.5, 5.0)
        self._typing_until = 0.0
        self._drag = None if IS_WINDOWS else _PopupWindowDrag(owner)
        self._win_press_pos: QPoint | None = None
        self._win_origin: QPoint | None = None
        self._win_dragging = False
        self._poke_t = 0.0

        self._t = 0.0
        self._blink_until = 0.0
        self._next_blink = time.monotonic() + random.uniform(2.6, 5.0)
        self._double_blink = False
        self._last_mask_key: tuple | None = None

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def _repaint(self) -> None:
        if self.isVisible():
            self.update()

    def _update_mask(self) -> None:
        if IS_WINDOWS:
            return
        set_input_mask(self, self.current_mask_region())

    def _desired_width(self) -> int:
        now = time.monotonic()
        done_active = now < self._done_until and not self._busy and not self._call_reason
        if self._call_reason or done_active or (self._busy and (self._busy_style + int(self._t / 5.0)) % 3 == 1):
            return min(self._owner.width(), 240)
        if self._busy:
            return min(self._owner.width(), 150)
        return min(self._owner.width(), 124)

    def attach_to_owner(self, force_reposition: bool = False) -> None:
        if IS_WINDOWS or not self._owner.isVisible():
            return
        w = max(110, self._desired_width())
        ox = (self._owner.width() - w) // 2
        target = self._owner.mapToGlobal(QPoint(ox, -107))
        if self.isVisible() and (force_reposition or self.width() != w or self.pos() != target):
            self.hide()
        if self.width() != w or self.height() != 108:
            self.resize(w, 108)
        self.move(target)
        if not self.isVisible():
            self.show()
        self._update_mask()
        self._repaint()

    def recenter_if_slid(self) -> None:
        if IS_WINDOWS or not self._owner.isVisible():
            return
        w = max(110, self._desired_width())
        ox = (self._owner.width() - w) // 2
        target = self._owner.mapToGlobal(QPoint(ox, -107))
        if not self.isVisible() or self.width() != w or self.pos() != target:
            self.attach_to_owner(force_reposition=True)

    def _mask_state_key(self) -> tuple:
        now = time.monotonic()
        done_active = now < self._done_until and not self._busy and not self._call_reason
        if self._call_reason:
            return ("call", int(self._t / 3.5) % 2, self._call_reason)
        if done_active:
            return ("done", self._done_style)
        if self._busy:
            return ("busy", (self._busy_style + int(self._t / 5.0)) % 3)
        return ("idle",)

    def _sync_mask(self) -> None:
        key = self._mask_state_key()
        if key != self._last_mask_key:
            self._last_mask_key = key
            if IS_WINDOWS:
                return
            if self.isVisible() and self._desired_width() != self.width():
                self.attach_to_owner(force_reposition=True)
            else:
                self._update_mask()

    def current_mask_region(self) -> QRegion:
        key = self._mask_state_key()
        self._last_mask_key = key
        kind = key[0]
        if kind == "call":
            sp_name = "peek_call"
        elif kind == "done":
            sp_name = "peek_happy_wave" if key[1] == 0 else "peek_call"
        elif kind == "busy":
            sp_name = "peek_down" if key[1] == 2 else "peek_think"
        else:
            sp_name = "peek_down"

        pm = self.sprites.get(sp_name)
        if pm is None:
            return QRegion()
        sw = pm.width() * self.SCALE
        sh = pm.height() * self.SCALE
        ox = round((self.width() - sw) / 2.0)
        oy = round(self.height() - sh)
        region = QRegion(self.sprites.get_region(sp_name, scale=self.SCALE))
        region.translate(ox, oy)
        return region

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if busy:
            self._done_until = 0.0
            self._busy_style = random.randint(0, 2)
        self._sync_mask()
        self._repaint()

    def set_call_reason(self, reason: str) -> None:
        self._call_reason = reason
        if reason:
            self._done_until = 0.0
        self._sync_mask()
        self._repaint()

    def trigger_done(self) -> None:
        self._done_style = random.randint(0, 1)
        self._done_until = time.monotonic() + 4.5
        self._sync_mask()
        self._repaint()

    def clear_done(self) -> None:
        if self._done_until:
            self._done_until = 0.0
            self._sync_mask()
            self._repaint()

    def on_user_typing(self) -> None:
        self._done_until = 0.0
        self._gaze = "peek_down"
        self._typing_until = time.monotonic() + 1.4
        self._next_gaze = time.monotonic() + random.uniform(3.0, 5.5)
        self._sync_mask()

    def _tick(self) -> None:
        now = time.monotonic()
        self._t += 0.033
        if self._poke_t > 0.0:
            self._poke_t = max(0.0, self._poke_t - 0.08)

        done_active = now < self._done_until
        if not self._busy and not self._call_reason and not done_active:
            if now >= self._next_gaze and now >= self._typing_until:
                choices = [g for g in self.GAZE_POSES if g != self._gaze]
                self._gaze = random.choice(choices)
                self._next_gaze = now + random.uniform(2.5, 6.0)

            if now >= self._next_blink:
                self._blink_until = now + 0.14
                if not self._double_blink and random.random() < 0.22:
                    self._double_blink = True
                    self._next_blink = now + 0.24
                else:
                    self._double_blink = False
                    self._next_blink = now + random.uniform(2.5, 5.0)

        self._sync_mask()
        self._repaint()

    def paintEvent(self, _):
        p = QPainter(self)
        if IS_WINDOWS:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.fillRect(self.rect(), Qt.GlobalColor.transparent)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        now = time.monotonic()
        poke_dy = -math.sin(self._poke_t * math.pi) * 8.0 if self._poke_t > 0.0 else 0.0
        blinking = now < self._blink_until
        done_active = now < self._done_until and not self._busy and not self._call_reason
        deg = 0.0
        dx = 0.0

        if self._call_reason:
            alt = int(self._t / 3.5) % 2
            if alt == 0:
                key = "peek_call"
                dy = -abs(math.sin(self._t * 5.2)) * 5.0 + poke_dy
            else:
                key = "peek_call" if int(self._t * 3.0) % 2 == 0 else "peek_happy_wave"
                dy = -abs(math.sin(self._t * 4.0)) * 3.0 + poke_dy
                deg = math.sin(self._t * 5.5) * 3.0
        elif done_active:
            if self._done_style == 0:
                key = "peek_happy_wave"
                dy = -abs(math.sin(self._t * 5.0)) * 4.5 + poke_dy
            else:
                key = "peek_call"
                dy = -abs(math.sin(self._t * 4.2)) * 3.0 + poke_dy
                deg = math.sin(self._t * 4.2) * 2.5
        elif self._busy:
            style = (self._busy_style + int(self._t / 5.0)) % 3
            if style == 0:
                key = "peek_think"
                dy = math.sin(self._t * 2.2) * 1.5 + poke_dy
                deg = math.sin(self._t * 1.6) * 2.5
            elif style == 1:
                key = "peek_think"
                dy = math.sin(self._t * 2.4) * 1.6 + poke_dy
                dx = math.sin(self._t * 1.5) * 2.2
            else:
                key = "peek_down_left" if int(self._t / 1.1) % 2 == 0 else "peek_down_right"
                dy = (0.5 - 0.5 * math.cos(self._t * 2.4)) * 1.5 + poke_dy
        else:
            key = "peek_blink" if blinking else self._gaze
            typing_bob = math.sin(self._t * 9.0) * 0.8 if now < self._typing_until else 0.0
            dy = (0.5 - 0.5 * math.cos(self._t * 2.2)) * 1.5 + typing_bob + poke_dy

        pm = self.sprites.get(key)
        if pm is not None:
            scale = 0.85
            sw = pm.width() * scale
            sh = pm.height() * scale
            x = (self.width() - sw) / 2.0 + dx
            y = self.height() - sh + dy + (1.0 if IS_WINDOWS else 0.0)
            if abs(deg) < 0.05:
                p.drawPixmap(QRectF(x, y, sw, sh), pm, QRectF(pm.rect()))
            else:
                p.save()
                p.translate(x + sw / 2.0, y + sh)
                p.rotate(deg)
                p.drawPixmap(QRectF(-sw / 2.0, -sh, sw, sh), pm, QRectF(pm.rect()))
                p.restore()

        w = float(self.width())
        if self._call_reason:
            pulse = 0.5 + 0.5 * math.sin(self._t * 6.0)
            if int(self._t / 3.5) % 2 == 1:
                draw_call_burst(p, min(w - 22.0, w / 2.0 + 46.0), 24.0 + dy, self._t)
            draw_call_pill(p, self._call_reason, w / 2.0 + 52.0, 14.0 + dy * 0.5, pulse, max_w=w)
        elif done_active:
            pulse = 0.5 + 0.5 * math.sin(self._t * 6.0)
            draw_done_sparkles(p, w / 2.0, 42.0 + dy, self._t)
            label = "Done!" if self._done_style == 0 else "All set!"
            draw_call_pill(p, label, w / 2.0 + 52.0, 14.0 + dy * 0.5, pulse, accent="#ffd166", max_w=w)
        elif self._busy:
            style = (self._busy_style + int(self._t / 5.0)) % 3
            if style == 1:
                draw_thought_cloud(p, w / 2.0 + 56.0, 22.0 + dy, self._t, max_w=w)
            else:
                draw_sparkles(p, w / 2.0, 44.0 + dy, self._t, radius=58.0)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton and self.current_mask_region().contains(e.position().toPoint()):
            self._owner.hide()
            return
        if e.button() == Qt.MouseButton.LeftButton and self.current_mask_region().contains(e.position().toPoint()):
            if IS_WINDOWS:
                self._win_press_pos = e.globalPosition().toPoint()
                self._win_origin = self._owner.pos()
                self._win_dragging = False
            else:
                self._drag.start(e.position().toPoint())

    def mouseMoveEvent(self, e):
        if IS_WINDOWS:
            if self._win_press_pos is not None and self._win_origin is not None:
                gp = e.globalPosition().toPoint()
                delta = gp - self._win_press_pos
                if not self._win_dragging and delta.manhattanLength() > 6:
                    self._win_dragging = True
                if self._win_dragging:
                    self._owner.move(self._win_origin + delta)
            return
        self._drag.move(e.position().toPoint())

    def mouseReleaseEvent(self, e):
        if IS_WINDOWS:
            if e.button() == Qt.MouseButton.LeftButton and self._win_press_pos is not None:
                was_click = not self._win_dragging
                self._win_press_pos = None
                self._win_origin = None
                self._win_dragging = False
                if was_click:
                    self._poke_t = 1.0
                    self.clear_done()
                    self.poked.emit()
            return
        if e.button() == Qt.MouseButton.LeftButton and self._drag.end():
            self._poke_t = 1.0
            self.clear_done()
            self.poked.emit()


# ─────────────────────────── chat UI ───────────────────────────

ACCENT = "#7c6cff"
STYLE = f"""
QWidget#chat {{ background: transparent; }}
QFrame#chatcard {{ background: #16171f; border: 1px solid #323446; border-radius: 14px; }}
QWidget#header {{ background: #1e202b; border-top-left-radius: 13px; border-top-right-radius: 13px; border-bottom: 1px solid #2b2d3c; }}
QPushButton#status {{ background: transparent; color: #d7dcf0; font-size: 12px; font-weight: 600; padding: 0; border: none; text-align: left; }}
QPushButton#status:hover {{ color: #ffffff; }}
QPushButton#status:disabled {{ color: #9cd4ff; }}
QPushButton#modebtn {{ background: #272938; color: #9cd4ff; font-size: 10px; padding: 1px 6px; border-radius: 5px; border: 1px solid #383b50; }}
QPushButton#modebtn:hover {{ background: #33364a; color: #ffffff; }}
QPushButton#modebtn:disabled {{ color: #757682; }}
QScrollArea, QWidget#messages {{ background: #16171f; border: none; }}
QTextBrowser {{ padding: 0px; border: none; selection-background-color: {ACCENT}; }}
QTextBrowser[kind="user"] {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #6758f5, stop:1 #7b6cff); color: white; border-radius: 11px; font-size: 12px; }}
QTextBrowser[kind="assistant"] {{ background: #222430; color: #e8eaf2; border-radius: 11px; border: 1px solid #2d3040; font-size: 12px; }}
QTextBrowser[kind="tool"] {{ background: #101218; color: #9fe3a8; border: 1px solid #292c38; border-radius: 7px; font-family: "Cascadia Code", "Consolas", monospace; font-size: 11px; }}
QTextBrowser[kind="error"] {{ background: #3a1d26; color: #ffb4c2; border-radius: 9px; font-size: 12px; }}
QTextBrowser[kind="info"] {{ background: transparent; color: #8b90a6; font-size: 11px; }}
QFrame#card {{ background: #262038; border: 1px solid #53447a; border-radius: 10px; }}
QFrame#card QLabel {{ color: #ececf5; font-size: 12px; }}
QWidget#inputbar {{ background: #1e202b; border-bottom-left-radius: 13px; border-bottom-right-radius: 13px; border-top: 1px solid #2b2d3c; }}
QPlainTextEdit {{ background: #252736; color: #eef0f8; border: 1px solid #35384b; border-radius: 9px;
                  padding: 4px 7px; font-size: 12px; selection-background-color: {ACCENT}; }}
QPlainTextEdit:focus {{ border-color: #69c7ff; }}
QPushButton {{ background: #2b2d3c; color: #e6e8f2; border: none; border-radius: 7px; padding: 0px; font-size: 12px; }}
QPushButton:hover {{ background: #383b4e; }}
QPushButton:disabled {{ color: #66697a; }}
QPushButton#send {{ background: {ACCENT}; color: white; font-weight: 600; }}
QPushButton#send:hover {{ background: #8e80ff; }}
QPushButton#danger {{ background: #4a2a35; }}
QPushButton:checked {{ background: #5a9cf5; color: white; }}
QFrame#card QPushButton {{ padding: 4px 10px; }}
QMenu {{ background: #20222d; color: #e8eaf2; border: 1px solid #36394c; padding: 4px; }}
QMenu::item {{ padding: 5px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT}; color: white; }}
QScrollBar:vertical {{ background: transparent; width: 7px; }}
QScrollBar::handle:vertical {{ background: #3a3d4e; border-radius: 3px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""


class MessageView(QTextBrowser):
    """Message bubble with accurate word wrapping and width-aware sizing."""

    def __init__(self, kind: str, text: str = ""):
        super().__init__()
        self.kind = kind
        self._raw_text = ""
        self._last_max_w = 280
        self.setProperty("kind", kind)
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setOpenExternalLinks(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)

        doc = self.document()
        opt = doc.defaultTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        doc.setDefaultTextOption(opt)
        doc.setDocumentMargin(0)
        doc.setDefaultStyleSheet(
            "a { color: #7fd8ff; } "
            "code { background: rgba(255,255,255,0.08); } "
            "pre { white-space: pre-wrap; margin: 4px 0; } "
            "p { margin: 0 0 4px 0; }"
        )

        if kind in ("user", "assistant"):
            self._pad_x, self._pad_y = 9, 6
        elif kind in ("tool", "error"):
            self._pad_x, self._pad_y = 7, 5
        else:
            self._pad_x, self._pad_y = 3, 2
        self.setViewportMargins(self._pad_x, self._pad_y, self._pad_x, self._pad_y)
        self.set_content(text)

    def set_content(self, text: str) -> None:
        self._raw_text = text
        if self.kind == "assistant":
            self.setMarkdown(text)
        else:
            self.setPlainText(text)
        self.sync_size(self._last_max_w)

    def sync_size(self, max_w: int) -> None:
        max_w = max(80, max_w)
        self._last_max_w = max_w
        h_pad = self._pad_x * 2 + 4
        v_pad = self._pad_y * 2 + 4
        avail = max(40, max_w - h_pad)

        doc = self.document()
        doc.setTextWidth(-1)
        ideal = math.ceil(doc.idealWidth())

        if self.kind in ("user", "assistant"):
            inner_w = min(max(36, ideal + 2), avail)
        else:
            inner_w = avail

        doc.setTextWidth(inner_w)
        inner_h = math.ceil(doc.size().height())
        self.setFixedSize(inner_w + h_pad, max(16, inner_h) + v_pad)


class ChatScrollArea(QScrollArea):
    viewport_resized = pyqtSignal(int)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        vw = max(120, self.viewport().width())
        if self.widget() is not None:
            self.widget().setFixedWidth(vw)
        self.viewport_resized.emit(vw)


class Input(QPlainTextEdit):
    submitted = pyqtSignal()
    MIN_H = 30
    MAX_H = 92

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.textChanged.connect(self._adjust_height)
        self._adjust_height()

    def _adjust_height(self) -> None:
        lines = max(1.0, self.document().size().height())
        needed = int(math.ceil(lines * self.fontMetrics().lineSpacing() + 12))
        h = max(self.MIN_H, min(self.MAX_H, needed))
        self.setFixedHeight(h)
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if needed > self.MAX_H else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._adjust_height()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.submitted.emit()
            return
        if e.key() == Qt.Key.Key_Escape:
            self.window().hide()
            return
        super().keyPressEvent(e)


class ChatWindow(QWidget):
    screenshot_send_requested = pyqtSignal(str)
    reset_position_requested = pyqtSignal()
    about_to_hide = pyqtSignal()
    visibility_changed = pyqtSignal(bool)
    permission_answered = pyqtSignal()
    call_acknowledged = pyqtSignal()

    def __init__(self, client: AcpClient, cfg: dict, sprites: SpriteSet):
        super().__init__()
        self.client, self.cfg = client, cfg
        self._allow_close = False
        self._stream_lbl: MessageView | None = None
        self._stream_buf = ""
        self._tool_widgets: dict[str, MessageView] = {}
        self._bubbles: list[tuple[MessageView, str]] = []
        self._cards: list[tuple[QFrame, MessageView | None]] = []
        self._models: list[dict] = []
        self._cur_model = cfg.get("model", "")
        self._modes: list[dict] = []
        self._cur_mode = cfg.get("mode", "auto")
        self._status_override = "connecting…"

        self.setObjectName("chat")
        self.setWindowTitle("Agy-chan Chat")
        if IS_WINDOWS:
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.Tool
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setMinimumSize(250, 358)
            self.resize(270, 463)
        else:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setMinimumSize(250, 250)
            self.resize(270, 355)
        self.setStyleSheet(STYLE)

        self._win_drag_press: QPoint | None = None
        self._win_drag_origin: QPoint | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        if IS_WINDOWS:
            self.peek_stage = PeekStage(sprites, self)
            self.peek_stage.poked.connect(self.call_acknowledged.emit)
            root.addWidget(self.peek_stage, 0)

        # chat card
        card_frame = QFrame(objectName="chatcard")
        self._card_frame = card_frame
        card_layout = QVBoxLayout(card_frame)
        card_layout.setContentsMargins(1, 1, 1, 1)
        card_layout.setSpacing(0)

        # compact single-line header (~32px)
        header = QWidget(objectName="header")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(8, 4, 6, 4)
        hl.setSpacing(4)

        self.model_btn = QPushButton("✦ connecting…", objectName="status", toolTip="Switch model")
        self.model_btn.setFlat(True)
        self.model_btn.setMinimumWidth(50)
        self.model_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.model_btn.clicked.connect(self._open_model_menu)

        self.mode_btn = QPushButton(self._cur_mode, objectName="modebtn", toolTip="Agent mode")
        self.mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_btn.clicked.connect(self._open_mode_menu)

        hl.addWidget(self.model_btn, 0)
        hl.addWidget(self.mode_btn, 0)
        hl.addStretch(1)

        self.hist_btn = QPushButton("🕘", toolTip="Chat history")
        self.hist_btn.clicked.connect(self._request_history)
        self.new_btn = QPushButton("🗑", toolTip="New chat")
        self.new_btn.clicked.connect(self.new_chat)
        reset_btn = QPushButton("↘", toolTip="Reset to default position")
        reset_btn.clicked.connect(self.reset_position_requested.emit)
        hide_btn = QPushButton("—", toolTip="Minimize (Esc)")
        hide_btn.clicked.connect(self.hide)
        for b in (self.hist_btn, self.new_btn, reset_btn, hide_btn):
            b.setFixedSize(24, 24)
            hl.addWidget(b)
        header.mousePressEvent = self._header_mouse_press
        header.mouseMoveEvent = self._header_mouse_move
        header.mouseReleaseEvent = self._header_mouse_release
        card_layout.addWidget(header)

        # messages
        self.scroll = ChatScrollArea(widgetResizable=True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box = QWidget(objectName="messages")
        self.msgs = QVBoxLayout(box)
        self.msgs.setContentsMargins(7, 7, 7, 7)
        self.msgs.setSpacing(6)
        self.msgs.addStretch()
        self.scroll.setWidget(box)
        self.scroll.viewport_resized.connect(self._reflow_messages)
        self.scroll.verticalScrollBar().rangeChanged.connect(
            lambda _a, b: self.scroll.verticalScrollBar().setValue(b))
        card_layout.addWidget(self.scroll, 1)

        # compact input bar
        bar = QWidget(objectName="inputbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(6, 5, 10 if IS_WINDOWS else 6, 5)
        bl.setSpacing(5)
        self.shot_btn = QPushButton("📷", checkable=True, toolTip="Attach screen screenshot")
        self.shot_btn.setFixedSize(30, 30)
        self.input = Input(placeholderText="Type a message… (Enter)")
        self.input.submitted.connect(self.send)
        self.input.textChanged.connect(self._on_input_changed)
        self.send_btn = QPushButton("➤", objectName="send")
        self.send_btn.setFixedSize(30, 30)
        self.send_btn.clicked.connect(self.send_or_stop)
        bl.addWidget(self.shot_btn, 0, Qt.AlignmentFlag.AlignBottom)
        bl.addWidget(self.input, 1)
        bl.addWidget(self.send_btn, 0, Qt.AlignmentFlag.AlignBottom)
        card_layout.addWidget(bar)

        root.addWidget(card_frame, 1)

        self._size_grip: QSizeGrip | None = None
        if IS_WINDOWS:
            self._size_grip = QSizeGrip(card_frame)
            self._size_grip.setFixedSize(10, 10)
            self._size_grip.setStyleSheet("background: transparent;")
        else:
            # top peeking mascot stage in a separate Wayland subsurface
            self.peek_stage = PeekStage(sprites, self)
            self.peek_stage.poked.connect(self.call_acknowledged.emit)

        client.ready.connect(self._on_ready)
        client.stream_delta.connect(self._on_stream_delta)
        client.stream_end.connect(self._on_stream_end)
        client.user_replay.connect(lambda t: self.add_message("user", t))
        client.tool_event.connect(self._on_tool_event)
        client.permission_request.connect(self._on_permission_request)
        client.info_message.connect(lambda t: self.add_message("info", t))
        client.error_message.connect(lambda t: self.add_message("error", t))
        client.busy.connect(self.set_busy)
        client.status_hint.connect(self._on_status_hint)
        client.sessions_loaded.connect(self._show_history_menu)

        self.add_message("info", "Connecting to Antigravity…")

    # --- messages ---
    def _viewport_w(self) -> int:
        return max(160, self.scroll.viewport().width() or (self.width() - 4))

    def _max_w_for(self, kind: str, vw: int) -> int:
        content_w = max(100, vw - 14)
        if kind in ("user", "assistant"):
            return max(90, int(content_w * 0.88))
        return content_w

    def _reflow_messages(self, vw: int) -> None:
        for view, kind in self._bubbles:
            view.sync_size(self._max_w_for(kind, vw))
        card_max = max(120, vw - 14)
        for card, code in self._cards:
            card.setMaximumWidth(card_max)
            if code is not None:
                code.sync_size(max(80, card_max - 20))

    def _add_row(self, w: QWidget, align_right=False, compact=False):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if compact:
            if align_right:
                row.addStretch(1)
            row.addWidget(w)
            if not align_right:
                row.addStretch(1)
        else:
            row.addWidget(w)
        self.msgs.insertLayout(self.msgs.count(), row)

    def add_message(self, kind: str, text: str) -> MessageView:
        view = MessageView(kind, text)
        view.sync_size(self._max_w_for(kind, self._viewport_w()))
        self._bubbles.append((view, kind))
        self._add_row(view, align_right=(kind == "user"), compact=(kind in ("user", "assistant")))
        return view

    def _clear_messages(self) -> None:
        self._stream_lbl = None
        self._stream_buf = ""
        self._tool_widgets.clear()
        self._bubbles.clear()
        self._cards.clear()
        while self.msgs.count() > 1:
            item = self.msgs.takeAt(1)
            lay = item.layout()
            if lay:
                while lay.count():
                    w = lay.takeAt(0).widget()
                    if w:
                        w.deleteLater()

    # --- ACP events ---
    def _refresh_model_btn(self) -> None:
        full = self._status_override or self._model_display(self._cur_model)
        mode_w = self.mode_btn.sizeHint().width()
        avail = max(48, self.width() - mode_w - 4 * 24 - 50)
        elided = self.model_btn.fontMetrics().elidedText(f"✦ {full}", Qt.TextElideMode.ElideRight, avail)
        self.model_btn.setText(elided)
        self.model_btn.setToolTip(f"{full} — click to switch model")

    def _on_ready(self, models: list, cur_model: str, modes: list, cur_mode: str) -> None:
        first_connect = not self._models and bool(models)
        self._models = models
        self._cur_model = cur_model
        self._modes = modes
        self._cur_mode = cur_mode
        if not self.client.running:
            self._status_override = ""
        self.mode_btn.setText(self._mode_display(cur_mode))
        self._refresh_model_btn()
        if first_connect:
            self.add_message("info", "Ready. Ask anything or give a task. 📷 — share screen.")

    def _on_stream_delta(self, chunk: str) -> None:
        if self._stream_lbl is None:
            self._stream_buf = ""
            self._stream_lbl = self.add_message("assistant", "")
        self._stream_buf += chunk
        self._stream_lbl.set_content(self._stream_buf)

    def _on_stream_end(self) -> None:
        self._stream_lbl = None
        self._stream_buf = ""

    def _on_status_hint(self, hint: str) -> None:
        if self.client.running:
            self._status_override = hint
            self._refresh_model_btn()

    def _on_tool_event(self, tid: str, name: str, title: str, status: str, output: str) -> None:
        icon = {"pending": "⏳", "in_progress": "⏳", "completed": "✓", "failed": "✕"}.get(status, "•")
        header = f"{icon} {name}" + (f" · {title}" if title else "")
        text = f"{header}\n{output}" if output else header
        view = self._tool_widgets.get(tid)
        if view is None:
            view = self.add_message("tool", text)
            if tid:
                self._tool_widgets[tid] = view
        else:
            view.set_content(text)

    def _on_permission_request(self, raw_id, name: str, title: str, preview: str, options: list) -> None:
        vw = self._viewport_w()
        card_max = max(120, vw - 14)
        card = QFrame(objectName="card")
        card.setMinimumWidth(0)
        card.setMaximumWidth(card_max)
        v = QVBoxLayout(card)
        v.setContentsMargins(8, 7, 8, 7)
        v.setSpacing(5)
        head = f"⚡ Permission request: {name}" + (f" — {title}" if title and title != preview else "")
        lbl = QLabel(head)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        v.addWidget(lbl)
        code: MessageView | None = None
        if preview:
            code = MessageView("tool", preview)
            code.sync_size(max(80, card_max - 20))
            v.addWidget(code)
        self._cards.append((card, code))

        h = QHBoxLayout()
        h.addStretch()
        buttons: list[QPushButton] = []
        if not options:
            options = [
                {"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                {"optionId": "deny", "name": "Deny", "kind": "reject_once"},
            ]

        for opt in options:
            oid = opt.get("optionId", "")
            okind = opt.get("kind", "")
            text = opt.get("name") or oid
            obj_name = "send" if "allow" in okind else ("danger" if "reject" in okind else "")
            btn = QPushButton(text)
            if obj_name:
                btn.setObjectName(obj_name)
            btn.clicked.connect(lambda _=False, b=btn, o=oid, lb=text: choose(b, o, lb))
            buttons.append(btn)
            h.addWidget(btn)
        v.addLayout(h)

        def choose(clicked_btn: QPushButton, opt_id: str, chosen_text: str):
            for b in buttons:
                b.setEnabled(False)
            clicked_btn.setText(f"✓ {chosen_text}")
            self.client.reply_permission(raw_id, opt_id)
            self.permission_answered.emit()

        self._add_row(card)
        if self.isVisible():
            self.raise_()
            self.activateWindow()
            if buttons:
                buttons[0].setFocus()

    # --- menus & actions ---
    def _model_display(self, model_id: str) -> str:
        for m in self._models:
            if m.get("modelId") == model_id:
                return m.get("name") or model_id
        return model_id or "model"

    def _mode_display(self, mode_id: str) -> str:
        for m in self._modes:
            if m.get("id") == mode_id:
                return m.get("name") or mode_id
        return mode_id or "auto"

    def _open_model_menu(self) -> None:
        if self.client.running or not self._models:
            return
        m = QMenu(self)
        for item in self._models:
            mid = item.get("modelId", "")
            name = item.get("name") or mid
            mark = "✓ " if mid == self._cur_model else "   "
            act = QAction(f"{mark}{name}", m)
            act.triggered.connect(lambda _=False, i=mid, n=name: self.client.set_model(i, n))
            m.addAction(act)
        m.exec(self.model_btn.mapToGlobal(QPoint(0, self.model_btn.height() + 4)))

    def _open_mode_menu(self) -> None:
        if self.client.running or not self._modes:
            return
        m = QMenu(self)
        for item in self._modes:
            mid = item.get("id", "")
            name = item.get("name") or mid
            mark = "✓ " if mid == self._cur_mode else "   "
            act = QAction(f"{mark}{name}", m)
            if item.get("description"):
                act.setToolTip(item["description"])
            act.triggered.connect(lambda _=False, i=mid, n=name: self.client.set_mode(i, n))
            m.addAction(act)
        m.exec(self.mode_btn.mapToGlobal(QPoint(0, self.mode_btn.height() + 4)))

    def _request_history(self) -> None:
        if self.client.running:
            return
        self.hist_btn.setEnabled(False)
        self.client.list_sessions()

    def _show_history_menu(self, sessions: list) -> None:
        self.hist_btn.setEnabled(not self.client.running)
        m = QMenu(self)
        if not sessions:
            empty = QAction("History is empty", m)
            empty.setEnabled(False)
            m.addAction(empty)
        else:
            for s in sessions:
                sid = s.get("sessionId", "")
                title = (s.get("title") or sid[:8] or "Chat").strip()
                if len(title) > 46:
                    title = title[:46] + "…"
                mark = "✓ " if sid == self.client.session_id else "   "
                act = QAction(f"{mark}{title}", m)
                act.triggered.connect(lambda _=False, i=sid, c=s.get("cwd", ""): self._open_session(i, c))
                m.addAction(act)
        m.exec(self.hist_btn.mapToGlobal(QPoint(0, self.hist_btn.height() + 4)))

    def _on_input_changed(self) -> None:
        if self.input.toPlainText().strip():
            self.peek_stage.on_user_typing()

    def _open_session(self, session_id: str, cwd: str) -> None:
        if self.client.running:
            return
        self.peek_stage.clear_done()
        self.call_acknowledged.emit()
        self._clear_messages()
        self.add_message("info", "Loading chat…")
        self.client.load_session(session_id, cwd)

    def send_or_stop(self):
        if self.client.running:
            self.client.cancel()
        else:
            self.send()

    def send(self):
        text = self.input.toPlainText().strip()
        if not text or self.client.running:
            return
        self.peek_stage.clear_done()
        self.call_acknowledged.emit()
        self.input.clear()
        shot = self.shot_btn.isChecked()
        self.shot_btn.setChecked(False)
        self.add_message("user", text + ("  📷" if shot else ""))
        if shot:
            self.screenshot_send_requested.emit(text)
        else:
            self.client.send_prompt(text)

    def new_chat(self):
        if self.client.running:
            return
        self.peek_stage.clear_done()
        self.call_acknowledged.emit()
        self._clear_messages()
        self.client.new_session()

    def set_busy(self, busy: bool):
        self.peek_stage.set_busy(busy)
        self._status_override = "working…" if busy else ""
        self._refresh_model_btn()
        self.model_btn.setEnabled(not busy)
        self.mode_btn.setEnabled(not busy)
        self.hist_btn.setEnabled(not busy)
        self.new_btn.setEnabled(not busy)
        self.send_btn.setText("■" if busy else "➤")
        self.send_btn.setToolTip("Stop" if busy else "Send")

    def _header_mouse_press(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            if IS_WINDOWS:
                self._win_drag_press = e.globalPosition().toPoint()
                self._win_drag_origin = self.pos()
            else:
                self.windowHandle().startSystemMove()

    def _header_mouse_move(self, e) -> None:
        if IS_WINDOWS and self._win_drag_press is not None and self._win_drag_origin is not None:
            self.move(self._win_drag_origin + (e.globalPosition().toPoint() - self._win_drag_press))

    def _header_mouse_release(self, e) -> None:
        if IS_WINDOWS and e.button() == Qt.MouseButton.LeftButton:
            self._win_drag_press = None
            self._win_drag_origin = None

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if self._size_grip is not None:
            self._size_grip.move(
                self._card_frame.width() - self._size_grip.width() - 2,
                self._card_frame.height() - self._size_grip.height() - 2,
            )
            self._size_grip.raise_()
        if not IS_WINDOWS and self.isVisible():
            self.peek_stage.attach_to_owner(force_reposition=True)
        self._refresh_model_btn()

    def closeEvent(self, e) -> None:
        if not self._allow_close:
            e.ignore()
            self.hide()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not self.peek_stage._timer.isActive():
            self.peek_stage._timer.start(33)
        if not IS_WINDOWS:
            self.peek_stage.attach_to_owner()
            QTimer.singleShot(260, self.peek_stage.recenter_if_slid)
            QTimer.singleShot(450, self.peek_stage.recenter_if_slid)
        self.visibility_changed.emit(True)

    def hideEvent(self, e) -> None:
        self.peek_stage._timer.stop()
        if not IS_WINDOWS:
            self.peek_stage.hide()
        super().hideEvent(e)
        self.visibility_changed.emit(False)

    def setVisible(self, visible: bool) -> None:
        if not visible and self.isVisible():
            self.about_to_hide.emit()
        super().setVisible(visible)

    def show_and_focus(self):
        if IS_WINDOWS:
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()


# ─────────────────────────── application ───────────────────────────

class App:
    def __init__(self, qapp: QApplication):
        self.qapp = qapp
        self.cfg = load_config()
        self.sprites = SpriteSet()
        self.client = AcpClient(self.cfg)
        self.chat = ChatWindow(self.client, self.cfg, self.sprites)
        self.mascot = MascotWindow(self.sprites)
        self._suppress_mascot_on_hide = False
        self._call_reason = ""
        self._mascot_pos: tuple[int, int] | None = None
        self._chat_pos: tuple[int, int] | None = None
        self._tray: QSystemTrayIcon | None = None
        self._tray_toggle_act: QAction | None = None
        self._tray_autostart_act: QAction | None = None
        self._hotkey: WinHotkeyManager | None = None

        self.mascot.clicked.connect(self.show_chat)
        self.mascot.quit_requested.connect(self.quit)
        self.mascot.reset_position_requested.connect(self.reset_position)
        self.chat.about_to_hide.connect(self._on_chat_about_to_hide)
        self.chat.visibility_changed.connect(self._on_chat_visibility)
        self.chat.screenshot_send_requested.connect(self.take_screenshot_then_send)
        self.chat.reset_position_requested.connect(self.reset_position)
        self.chat.permission_answered.connect(self._clear_call)
        self.chat.call_acknowledged.connect(self._clear_call)

        self.client.busy.connect(self._on_busy)
        self.client.permission_request.connect(lambda *_: self._set_call("Need OK!"))
        self.client.turn_finished.connect(self._on_turn_finished)

        if IS_WINDOWS:
            self._mascot_pos, self._chat_pos = self._default_win_positions()
            self.mascot.move(*self._mascot_pos)
            self.chat.move(*self._chat_pos)
            self._hotkey = WinHotkeyManager(self.qapp, self.cfg.get("hotkey", "win+shift+a"), self.toggle)
            self._setup_tray()

        self.mascot.show()
        self.client.connect_async()

        self.server = QLocalServer()
        QLocalServer.removeServer(SERVER_NAME)
        self.server.listen(SERVER_NAME)
        self.server.newConnection.connect(self._on_ipc)

    def _default_win_positions(self) -> tuple[tuple[int, int], tuple[int, int]]:
        ax, ay, aw, ah = _win_workarea()
        bx = ax + aw - MascotWindow.CANVAS_W - 10
        by = ay + ah - MascotWindow.CANVAS_H + 4
        cx = ax + aw - self.chat.width() - 12
        cy = ay + ah - self.chat.height() - 10
        return (bx, by), (cx, cy)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon = _build_app_icon(self.sprites)
        tray = QSystemTrayIcon(icon, self.qapp)
        hl = self._hotkey.active_label if (self._hotkey and self._hotkey.active_label) else "Win+Shift+A"
        tray.setToolTip(f"Agy-chan v{__version__} ({hl})")

        menu = QMenu()
        self._tray_toggle_act = QAction("Open chat", menu)
        self._tray_toggle_act.triggered.connect(self.toggle)
        menu.addAction(self._tray_toggle_act)

        reset_act = QAction("Reset position", menu)
        reset_act.triggered.connect(self.reset_position)
        menu.addAction(reset_act)

        pose_act = QAction("Switch pose", menu)
        pose_act.triggered.connect(self.mascot._cycle_pose)
        menu.addAction(pose_act)

        menu.addSeparator()
        self._tray_autostart_act = QAction("Start with Windows", menu)
        self._tray_autostart_act.setCheckable(True)
        self._tray_autostart_act.setChecked(_win_autostart_enabled())
        self._tray_autostart_act.toggled.connect(self._on_autostart_toggled)
        menu.addAction(self._tray_autostart_act)

        menu.addSeparator()
        quit_act = QAction("Quit", menu)
        quit_act.triggered.connect(self.quit)
        menu.addAction(quit_act)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle()

    def _on_autostart_toggled(self, checked: bool) -> None:
        _set_win_autostart(checked)
        if self._tray_autostart_act is not None:
            self._tray_autostart_act.setChecked(_win_autostart_enabled())

    def _set_call(self, reason: str) -> None:
        self._call_reason = reason
        self.mascot.set_call_reason(reason)
        self.chat.peek_stage.set_call_reason(reason)

    def _clear_call(self) -> None:
        self._set_call("")

    def _on_busy(self, busy: bool) -> None:
        self.mascot.set_busy(busy)
        if busy:
            self._clear_call()

    def _on_turn_finished(self, text: str) -> None:
        if text.rstrip().endswith("?"):
            self._set_call("Question!")
        elif text.strip():
            self.chat.peek_stage.trigger_done()
            if not self.chat.isVisible():
                self.mascot.trigger_done()

    def _clamp_chat_pos(self, x: int, y: int) -> tuple[int, int]:
        if IS_WINDOWS:
            ax, ay, aw, ah = _win_workarea(QPoint(x + self.chat.width() // 2, y + self.chat.height() // 2))
            cw, ch = self.chat.width(), self.chat.height()
            cx = max(ax + 4, min(x, ax + aw - cw - 4))
            cy = max(ay + 4, min(y, ay + ah - ch - 4))
            return cx, cy
        area = _hypr_workarea()
        if area is None:
            return x, y
        ax, ay, aw, ah = area
        cw, ch = self.chat.width(), self.chat.height()
        cx = max(ax + 4, min(x, ax + aw - cw - 4))
        cy = max(ay + 108, min(y, ay + ah - ch - 4))
        return cx, cy

    def _clamp_mascot_pos(self, x: int, y: int) -> tuple[int, int]:
        if IS_WINDOWS:
            ax, ay, aw, ah = _win_workarea(QPoint(x + MascotWindow.CANVAS_W // 2, y + MascotWindow.CANVAS_H // 2))
            bx = max(ax + 4, min(x, ax + aw - MascotWindow.CANVAS_W - 4))
            by = max(ay + 4, min(y, ay + ah - MascotWindow.CANVAS_H + 4))
            return bx, by
        area = _hypr_workarea()
        if area is None:
            return x, y
        ax, ay, aw, ah = area
        bx = max(ax + 182, min(x, ax + aw - 14))
        by = max(ay + 178, min(y, ay + ah - 14))
        return bx, by

    def _restore_window_pos(self, title: str, pos: tuple[int, int] | None) -> None:
        if IS_WINDOWS or pos is None:
            return
        x, y = pos
        for delay in (15, 60, 160):
            QTimer.singleShot(delay, lambda tx=x, ty=y, t=title: _hypr_move_window(t, tx, ty))

    def _on_chat_about_to_hide(self) -> None:
        if self._suppress_mascot_on_hide:
            return
        if IS_WINDOWS:
            new_cx, new_cy = self.chat.x(), self.chat.y()
            new_bx, new_by = self._clamp_mascot_pos(
                new_cx + self.chat.width() - MascotWindow.CANVAS_W + 2,
                new_cy + self.chat.height() - MascotWindow.CANVAS_H + 14,
            )
            self._chat_pos = (new_cx, new_cy)
            self._mascot_pos = (new_bx, new_by)
            return
        pos = _hypr_window_pos("Agy-chan Chat")
        if pos is None:
            return
        new_cx, new_cy = pos
        if self._chat_pos is not None and self._mascot_pos is not None:
            dx = new_cx - self._chat_pos[0]
            dy = new_cy - self._chat_pos[1]
            new_bx, new_by = self._clamp_mascot_pos(self._mascot_pos[0] + dx, self._mascot_pos[1] + dy)
        else:
            new_bx, new_by = self._clamp_mascot_pos(
                new_cx + (self.chat.width() - 29),
                new_cy + (self.chat.height() + 80),
            )
        self._chat_pos = (new_cx, new_cy)
        self._mascot_pos = (new_bx, new_by)

    def _on_chat_visibility(self, visible: bool) -> None:
        if self._tray_toggle_act is not None:
            self._tray_toggle_act.setText("Hide chat" if visible else "Open chat")
        if visible:
            self.mascot.clear_done()
            self.mascot.hide()
        elif not self._suppress_mascot_on_hide:
            self.mascot.wake()
            if IS_WINDOWS and self._mascot_pos is not None:
                self.mascot.move(*self._mascot_pos)
            self.mascot.show()
            self._restore_window_pos("Agy-chan", self._mascot_pos)

    def reset_position(self) -> None:
        if IS_WINDOWS:
            self._mascot_pos, self._chat_pos = self._default_win_positions()
            if self.chat.isVisible():
                self.chat.move(*self._chat_pos)
            if self.mascot.isVisible():
                self.mascot.move(*self._mascot_pos)
            return
        mx, my, mw, mh = _hypr_monitor_bounds() or (0, 0, 1920, 1080)
        self._mascot_pos = (mx + mw - 30, my + mh - 66)
        self._chat_pos = (mx + mw - 271, my + mh - 501)
        if self.chat.isVisible():
            _hypr_move_window("Agy-chan Chat", *self._chat_pos)
            QTimer.singleShot(40, lambda: self.chat.peek_stage.recenter_if_slid())
        if self.mascot.isVisible():
            _hypr_move_window("Agy-chan", *self._mascot_pos)

    def show_chat(self) -> None:
        if IS_WINDOWS:
            if self.mascot.isVisible():
                bx, by = self.mascot.x(), self.mascot.y()
                cx, cy = self._clamp_chat_pos(
                    bx + MascotWindow.CANVAS_W - self.chat.width() - 2,
                    by + MascotWindow.CANVAS_H - self.chat.height() - 14,
                )
                self._mascot_pos = (bx, by)
                self._chat_pos = (cx, cy)
            self.mascot.clear_done()
            self.mascot.hide()
            if self._chat_pos is not None:
                self.chat.move(*self._clamp_chat_pos(*self._chat_pos))
            self.chat.show_and_focus()
            return
        if self.mascot.isVisible():
            pos = _hypr_window_pos("Agy-chan")
            if pos is not None:
                bx, by = pos
                cx, cy = self._clamp_chat_pos(
                    bx - (self.chat.width() - 29),
                    by - (self.chat.height() + 80),
                )
                self._mascot_pos = (bx, by)
                self._chat_pos = (cx, cy)
        self.mascot.clear_done()
        self.mascot.hide()
        self.chat.show_and_focus()
        self._restore_window_pos("Agy-chan Chat", self._chat_pos)

    def quit(self) -> None:
        self._suppress_mascot_on_hide = True
        if self._hotkey is not None:
            self._hotkey.unregister()
        if self._tray is not None:
            self._tray.hide()
        self.client.shutdown()
        if not IS_WINDOWS:
            self.chat.peek_stage.hide()
            if self.mascot.canvas is not None:
                self.mascot.canvas.hide()
        self.mascot._allow_close = True
        self.chat._allow_close = True
        self.qapp.quit()

    def _on_ipc(self):
        sock = self.server.nextPendingConnection()
        sock.waitForReadyRead(500)
        cmd = bytes(sock.readAll()).decode().strip()
        sock.disconnectFromServer()
        if cmd == "toggle":
            self.toggle()
        elif cmd == "show":
            self.show_chat()
        elif cmd == "quit":
            self.quit()

    def toggle(self):
        if self.chat.isVisible():
            self.chat.hide()
        else:
            self.show_chat()

    def take_screenshot_then_send(self, text: str):
        """Hide chat (without showing mascot), capture screen, restore chat."""
        was_visible = self.chat.isVisible()
        ref_point = self.chat.geometry().center() if was_visible else self.mascot.geometry().center()
        self._suppress_mascot_on_hide = True
        self.chat.hide()
        self.mascot.hide()

        def grab():
            data = None
            if IS_WINDOWS:
                try:
                    screen = QApplication.screenAt(ref_point) or QApplication.primaryScreen()
                    if screen is None:
                        raise RuntimeError("Screen not found.")
                    pm = screen.grabWindow(0)
                    buf = QBuffer()
                    buf.open(QIODevice.OpenModeFlag.WriteOnly)
                    if not pm.save(buf, "JPG", 75):
                        raise RuntimeError("Failed to encode screenshot.")
                    data = base64.b64encode(bytes(buf.data())).decode("ascii")
                except Exception as e:
                    self.chat.add_message("error", f"Screenshot failed: {e}")
            else:
                fd, path = tempfile.mkstemp(suffix=".jpg", prefix="agy-chan-")
                os.close(fd)
                try:
                    subprocess.run(["grim", "-t", "jpeg", "-q", "75", path], check=True, timeout=10)
                    data = base64.b64encode(Path(path).read_bytes()).decode()
                except Exception as e:
                    self.chat.add_message("error", f"Screenshot failed: {e}")
                finally:
                    Path(path).unlink(missing_ok=True)
            self._suppress_mascot_on_hide = False
            if was_visible:
                self.show_chat()
            else:
                if IS_WINDOWS and self._mascot_pos is not None:
                    self.mascot.move(*self._mascot_pos)
                self.mascot.show()
                self._restore_window_pos("Agy-chan", self._mascot_pos)
            if data:
                self.chat.add_message("info", "📷 screenshot attached")
            self.client.send_prompt(text, data)

        QTimer.singleShot(350, grab)


def send_ipc(cmd: str) -> bool:
    s = QLocalSocket()
    s.connectToServer(SERVER_NAME)
    if not s.waitForConnected(300):
        return False
    s.write(cmd.encode())
    s.flush()
    s.waitForBytesWritten(300)
    s.disconnectFromServer()
    return True


def install_crash_guard() -> None:
    """Prevent unhandled exceptions in handlers from crashing the app; log them to disk."""
    import traceback

    def hook(t, v, tb):
        text = "".join(traceback.format_exception(t, v, tb))
        print(text, file=sys.stderr)
        log_error(text)

    sys.excepthook = hook


def main():
    install_crash_guard()
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg in ("--version", "-v"):
        print(f"{APP_ID} {__version__}")
        return 0
    qapp = QApplication(sys.argv)
    if not IS_WINDOWS:
        qapp.setDesktopFileName(APP_ID)
    qapp.setApplicationName(APP_ID)
    qapp.setQuitOnLastWindowClosed(False)

    if arg in ("--toggle", "--show", "--quit"):
        if send_ipc(arg[2:]):
            return 0
        if arg == "--quit":
            return 0
    elif send_ipc("show"):
        return 0

    _app = App(qapp)
    icon = _build_app_icon(_app.sprites)
    if not icon.isNull():
        qapp.setWindowIcon(icon)
    if arg in ("--toggle", "--show"):
        _app.show_chat()
    return qapp.exec()


if __name__ == "__main__":
    sys.exit(main())
