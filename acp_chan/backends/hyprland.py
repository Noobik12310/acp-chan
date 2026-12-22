"""Linux (Wayland / Hyprland) platform backend."""
from __future__ import annotations

import base64
import json
import logging
import os
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from PyQt6.QtCore import QObject, QPoint, QTimer, pyqtSignal
from PyQt6.QtGui import QRegion
from PyQt6.QtWidgets import QWidget

from .. import APP_ID
from .base import PlatformBackend

if TYPE_CHECKING:
    from ..app import App

log = logging.getLogger(__name__)

# Must match window rules in hypr-acp-chan.lua.
_ALLOWED_WINDOW_TITLES = frozenset({"ACP-chan", "ACP-chan Chat"})
_DEFAULT_MASCOT_OFFSET = (30, 66)
_DEFAULT_CHAT_OFFSET = (271, 501)
_CHAT_MASCOT_DX = 29
_CHAT_MASCOT_DY = 80
_CHAT_CLAMP_TOP = 108
_MASCOT_CLAMP_LEFT = 182
_MASCOT_CLAMP_TOP = 178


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
    if title not in _ALLOWED_WINDOW_TITLES:
        log.warning("Refused Hyprland move for disallowed window title")
        return
    ix, iy = int(x), int(y)
    resp = _hypr_socket_cmd(f'eval hl.dispatch(hl.dsp.window.move({{x={ix}, y={iy}, window="title:^{title}$"}}))')
    if resp and resp.strip().lower() != "ok":
        _hypr_socket_cmd(f"dispatch movewindowpixel exact {ix} {iy},title:^{title}$")


def _hypr_active_monitor_name() -> str | None:
    raw = _hypr_socket_cmd("j/monitors")
    if not raw:
        return None
    try:
        mons = json.loads(raw)
        mon = next((m for m in mons if m.get("focused")), mons[0] if mons else None)
        if not mon:
            return None
        name = mon.get("name")
        if isinstance(name, str) and name and not name.startswith("-"):
            return name
    except Exception:
        pass
    return None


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
        self._last_move_ts = 0.0
        self._last_cur: tuple[int, int] | None = None

    def start(self, pos: QPoint) -> None:
        self._press = pos
        self._origin = None
        self._last_move_ts = 0.0
        self._last_cur = None

    def move(self, pos: QPoint) -> None:
        if self._origin is not None:
            now = time.monotonic()
            if now - self._last_move_ts < 0.016:
                return
            self._last_move_ts = now
            cur = _hypr_cursorpos()
            if cur is not None and cur != self._last_cur:
                self._last_cur = cur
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
                self._last_cur = cur_xy
                self._last_move_ts = time.monotonic()
            else:
                wh = self._owner.windowHandle()
                if wh is not None:
                    wh.startSystemMove()

    def end(self) -> bool:
        """Return True if it was a click without dragging."""
        was_click = self._press is not None and self._origin is None
        self._press = None
        self._origin = None
        self._last_move_ts = 0.0
        self._last_cur = None
        return was_click


class _ScreenshotBridge(QObject):
    """Marshals background screenshot capture results back onto the Qt GUI thread."""

    finished = pyqtSignal(object, object)


class HyprlandBackend(PlatformBackend):
    """Wayland / Hyprland backend using wl_surface input masks, Hyprland IPC, and grim."""

    is_windows = False

    def __init__(self) -> None:
        self._active_bridges: set[_ScreenshotBridge] = set()

    def set_input_mask(self, widget: QWidget, region: QRegion) -> None:
        wh = widget.windowHandle()
        if wh is not None:
            wh.setMask(region)

    def create_popup_drag(self, owner: QWidget) -> _PopupWindowDrag:
        return _PopupWindowDrag(owner)

    def clamp_chat_pos(self, app: App, x: int, y: int) -> tuple[int, int]:
        area = _hypr_workarea()
        if area is None:
            return x, y
        ax, ay, aw, ah = area
        cw, ch = app.chat.width(), app.chat.height()
        cx = max(ax + 4, min(x, ax + aw - cw - 4))
        cy = max(ay + _CHAT_CLAMP_TOP, min(y, ay + ah - ch - 4))
        return cx, cy

    def clamp_mascot_pos(self, app: App, x: int, y: int) -> tuple[int, int]:
        area = _hypr_workarea()
        if area is None:
            return x, y
        ax, ay, aw, ah = area
        bx = max(ax + _MASCOT_CLAMP_LEFT, min(x, ax + aw - 14))
        by = max(ay + _MASCOT_CLAMP_TOP, min(y, ay + ah - 14))
        return bx, by

    def restore_window_pos(self, title: str, pos: tuple[int, int] | None) -> None:
        if pos is None:
            return
        x, y = pos
        for delay in (15, 60, 160):
            QTimer.singleShot(delay, lambda tx=x, ty=y, t=title: _hypr_move_window(t, tx, ty))

    def on_chat_about_to_hide(self, app: App) -> None:
        pos = _hypr_window_pos("ACP-chan Chat")
        if pos is None:
            return
        new_cx, new_cy = pos
        if app._chat_pos is not None and app._mascot_pos is not None:
            dx = new_cx - app._chat_pos[0]
            dy = new_cy - app._chat_pos[1]
            new_bx, new_by = self.clamp_mascot_pos(app, app._mascot_pos[0] + dx, app._mascot_pos[1] + dy)
        else:
            new_bx, new_by = self.clamp_mascot_pos(
                app,
                new_cx + (app.chat.width() - _CHAT_MASCOT_DX),
                new_cy + (app.chat.height() + _CHAT_MASCOT_DY),
            )
        app._chat_pos = (new_cx, new_cy)
        app._mascot_pos = (new_bx, new_by)

    def prepare_show_chat(self, app: App) -> None:
        if app.mascot.isVisible():
            pos = _hypr_window_pos("ACP-chan")
            if pos is not None:
                bx, by = pos
                cx, cy = self.clamp_chat_pos(
                    app,
                    bx - (app.chat.width() - _CHAT_MASCOT_DX),
                    by - (app.chat.height() + _CHAT_MASCOT_DY),
                )
                app._mascot_pos = (bx, by)
                app._chat_pos = (cx, cy)

    def after_show_chat(self, app: App) -> None:
        self.restore_window_pos("ACP-chan Chat", app._chat_pos)

    def show_mascot_at_saved_pos(self, app: App) -> None:
        app.mascot.show()
        self.restore_window_pos("ACP-chan", app._mascot_pos)

    def reset_positions(self, app: App) -> None:
        mx, my, mw, mh = _hypr_monitor_bounds() or (0, 0, 1920, 1080)
        app._mascot_pos = (mx + mw - _DEFAULT_MASCOT_OFFSET[0], my + mh - _DEFAULT_MASCOT_OFFSET[1])
        app._chat_pos = (mx + mw - _DEFAULT_CHAT_OFFSET[0], my + mh - _DEFAULT_CHAT_OFFSET[1])
        if app.chat.isVisible():
            _hypr_move_window("ACP-chan Chat", *app._chat_pos)
            QTimer.singleShot(40, lambda: app.chat.peek_stage.recenter_if_slid())
        if app.mascot.isVisible():
            _hypr_move_window("ACP-chan", *app._mascot_pos)

    def cleanup_app(self, app: App) -> None:
        app.chat.peek_stage.hide()
        if app.mascot.canvas is not None:
            app.mascot.canvas.hide()

    def capture_screenshot(self, ref_point: QPoint) -> str:
        fd, path = tempfile.mkstemp(suffix=".jpg", prefix="acp-chan-")
        os.close(fd)
        try:
            mon_name = _hypr_active_monitor_name()
            if mon_name:
                try:
                    subprocess.run(["grim", "-o", mon_name, "-t", "jpeg", "-q", "75", path], check=True, timeout=10)
                except subprocess.CalledProcessError:
                    subprocess.run(["grim", "-t", "jpeg", "-q", "75", path], check=True, timeout=10)
            else:
                subprocess.run(["grim", "-t", "jpeg", "-q", "75", path], check=True, timeout=10)
            return base64.b64encode(Path(path).read_bytes()).decode("ascii")
        finally:
            Path(path).unlink(missing_ok=True)

    def capture_screenshot_async(
        self,
        ref_point: QPoint,
        on_done: Callable[[str | None, str | None], None],
    ) -> None:
        bridge = _ScreenshotBridge()
        self._active_bridges.add(bridge)

        def handle(data: str | None, err: str | None) -> None:
            self._active_bridges.discard(bridge)
            bridge.deleteLater()
            on_done(data, err)

        bridge.finished.connect(handle)

        def worker() -> None:
            try:
                data = self.capture_screenshot(ref_point)
            except Exception as e:
                bridge.finished.emit(None, str(e))
                return
            bridge.finished.emit(data, None)

        threading.Thread(target=worker, daemon=True).start()
