"""Windows 10/11 platform backend (Win32 hotkeys, tray, autostart, QScreen capture)."""
from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import logging
import sys
import winreg
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QAbstractNativeEventFilter, QBuffer, QIODevice, QPoint, QTimer
from PyQt6.QtGui import QAction, QIcon, QRegion
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

from .. import ROOT_DIR, __version__
from ..config import log_error
from .base import PlatformBackend

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from ..app import App

_WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_WIN_RUN_NAME = "ACP-chan"


def _win_workarea(point: QPoint | None = None) -> tuple[int, int, int, int]:
    """Return the Windows screen work area excluding the taskbar."""
    screen = (QApplication.screenAt(point) if point is not None else None) or QApplication.primaryScreen()
    if screen is None:
        return (0, 0, 1920, 1080)
    g = screen.availableGeometry()
    return (g.x(), g.y(), g.width(), g.height())


def _win_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, _WIN_RUN_NAME)
            return bool(val)
    except FileNotFoundError:
        return False
    except Exception:
        return False


def _set_win_autostart(enabled: bool) -> None:
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _WIN_RUN_KEY) as k:
            if enabled:
                exe = Path(sys.executable)
                pythonw = exe.with_name("pythonw.exe")
                launcher = str(pythonw if pythonw.exists() else exe)
                pyw = (ROOT_DIR / "acp_chan.pyw").resolve()
                entry = pyw if pyw.exists() else (ROOT_DIR / "acp_chan.py").resolve()
                winreg.SetValueEx(k, _WIN_RUN_NAME, 0, winreg.REG_SZ, f'"{launcher}" "{entry}"')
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


class WindowsBackend(PlatformBackend):
    """Windows 10/11 backend with RegisterHotKey, system tray, and QScreen capture."""

    is_windows = True

    def __init__(self) -> None:
        self._tray: QSystemTrayIcon | None = None
        self._tray_toggle_act: QAction | None = None
        self._tray_autostart_act: QAction | None = None
        self._tray_autoupdate_act: QAction | None = None
        self._tray_check_update_act: QAction | None = None
        self._update_ready = False
        self._app: App | None = None
        self._hotkey: WinHotkeyManager | None = None

    def set_input_mask(self, widget: QWidget, region: QRegion) -> None:
        # Windows layered windows pass clicks through alpha=0 automatically.
        return

    def _default_positions(self, app: App) -> tuple[tuple[int, int], tuple[int, int]]:
        ax, ay, aw, ah = _win_workarea()
        bx = ax + aw - app.mascot.CANVAS_W - 10
        by = ay + ah - app.mascot.CANVAS_H + 4
        cx = ax + aw - app.chat.width() - 12
        cy = ay + ah - app.chat.height() - 10
        return (bx, by), (cx, cy)

    def setup_app(self, app: App) -> None:
        self._app = app
        app._mascot_pos, app._chat_pos = self._default_positions(app)
        app.mascot.move(*app._mascot_pos)
        app.chat.move(*app._chat_pos)
        self._hotkey = WinHotkeyManager(app.qapp, app.cfg.get("hotkey", "win+shift+a"), app.toggle)
        self._setup_tray(app)

    def _setup_tray(self, app: App) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        from ..ui.sprites import build_app_icon

        icon = build_app_icon(app.sprites)
        tray = QSystemTrayIcon(icon, app.qapp)
        hl = self._hotkey.active_label if (self._hotkey and self._hotkey.active_label) else "Win+Shift+A"
        tray.setToolTip(f"ACP-chan v{__version__} ({hl})")

        menu = QMenu()
        self._tray_toggle_act = QAction("Open chat", menu)
        self._tray_toggle_act.triggered.connect(app.toggle)
        menu.addAction(self._tray_toggle_act)

        reset_act = QAction("Reset position", menu)
        reset_act.triggered.connect(app.reset_position)
        menu.addAction(reset_act)

        pose_act = QAction("Switch pose", menu)
        pose_act.triggered.connect(app.mascot._cycle_pose)
        menu.addAction(pose_act)

        menu.addSeparator()
        self._tray_autostart_act = QAction("Start with Windows", menu)
        self._tray_autostart_act.setCheckable(True)
        self._tray_autostart_act.setChecked(_win_autostart_enabled())
        self._tray_autostart_act.toggled.connect(self._on_autostart_toggled)
        menu.addAction(self._tray_autostart_act)

        branch = str(app.cfg.get("update_branch") or "main")
        self._tray_autoupdate_act = QAction(f"Auto-update ({branch})", menu)
        self._tray_autoupdate_act.setCheckable(True)
        self._tray_autoupdate_act.setChecked(bool(app.cfg.get("auto_update", False)))
        self._tray_autoupdate_act.toggled.connect(app.set_auto_update)
        menu.addAction(self._tray_autoupdate_act)

        self._tray_check_update_act = QAction("Check for updates", menu)
        self._tray_check_update_act.triggered.connect(self._on_update_action_triggered)
        menu.addAction(self._tray_check_update_act)

        menu.addSeparator()
        quit_act = QAction("Quit", menu)
        quit_act.triggered.connect(app.quit)
        menu.addAction(quit_act)

        tray.setContextMenu(menu)
        tray.activated.connect(lambda reason: app.toggle() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        tray.show()
        self._tray = tray

    def _on_autostart_toggled(self, checked: bool) -> None:
        _set_win_autostart(checked)
        if self._tray_autostart_act is not None:
            prev = self._tray_autostart_act.blockSignals(True)
            try:
                self._tray_autostart_act.setChecked(_win_autostart_enabled())
            finally:
                self._tray_autostart_act.blockSignals(prev)

    def _on_update_action_triggered(self) -> None:
        if self._app is None:
            return
        if self._update_ready:
            if self._tray_check_update_act is not None:
                self._tray_check_update_act.setEnabled(False)
                self._tray_check_update_act.setText("Updating...")
            self._app.install_update()
            return
        if self._tray_check_update_act is not None:
            self._tray_check_update_act.setEnabled(False)
            self._tray_check_update_act.setText("Checking for updates...")
        self._app.check_updates(manual=True)

    def show_notification(self, title: str, message: str) -> None:
        if self._tray is not None:
            self._tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 4000)

    def on_update_status(self, app: App, result: Any, *, manual: bool = False) -> None:
        status = getattr(result, "status", "")
        if self._tray_check_update_act is not None:
            self._tray_check_update_act.setEnabled(True)
            if status == "update_available":
                self._update_ready = True
                self._tray_check_update_act.setText(f"Install update ({result.behind_count}) & restart")
            else:
                self._update_ready = False
                self._tray_check_update_act.setText("Check for updates")

        if status == "update_available":
            detail = result.summary or f"{result.behind_count} new commit(s) on {result.target_branch}"
            self.show_notification("ACP-chan update available", detail)
        elif status == "up_to_date" and manual:
            self.show_notification("ACP-chan", "You are already on the latest version.")
        elif status == "dirty":
            log.info("Auto-update skipped: local uncommitted changes present")
            if manual:
                self.show_notification("ACP-chan update skipped", "Local uncommitted changes present.")
        elif status in ("wrong_branch", "not_git") and manual:
            self.show_notification("ACP-chan update skipped", result.summary or status)
        elif status == "error" and manual:
            self.on_update_error(app, result.error or "Update check failed.", manual=True)

    def on_update_error(self, app: App, message: str, *, manual: bool = False) -> None:
        self._update_ready = False
        if self._tray_check_update_act is not None:
            self._tray_check_update_act.setEnabled(True)
            self._tray_check_update_act.setText("Check for updates")
        if manual and self._tray is not None:
            self._tray.showMessage("ACP-chan update failed", message, QSystemTrayIcon.MessageIcon.Warning, 5000)

    def cleanup_app(self, app: App) -> None:
        if self._hotkey is not None:
            self._hotkey.unregister()
        if self._tray is not None:
            self._tray.hide()

    def on_chat_visibility(self, app: App, visible: bool) -> None:
        if self._tray_toggle_act is not None:
            self._tray_toggle_act.setText("Hide chat" if visible else "Open chat")

    def on_mascot_changed(self, app: App, icon: QIcon) -> None:
        if self._tray is not None and not icon.isNull():
            self._tray.setIcon(icon)

    def clamp_chat_pos(self, app: App, x: int, y: int) -> tuple[int, int]:
        ax, ay, aw, ah = _win_workarea(QPoint(x + app.chat.width() // 2, y + app.chat.height() // 2))
        cw, ch = app.chat.width(), app.chat.height()
        cx = max(ax + 4, min(x, ax + aw - cw - 4))
        cy = max(ay + 4, min(y, ay + ah - ch - 4))
        return cx, cy

    def clamp_mascot_pos(self, app: App, x: int, y: int) -> tuple[int, int]:
        ax, ay, aw, ah = _win_workarea(QPoint(x + app.mascot.CANVAS_W // 2, y + app.mascot.CANVAS_H // 2))
        bx = max(ax + 4, min(x, ax + aw - app.mascot.CANVAS_W - 4))
        by = max(ay + 4, min(y, ay + ah - app.mascot.CANVAS_H + 4))
        return bx, by

    def on_chat_about_to_hide(self, app: App) -> None:
        new_cx, new_cy = app.chat.x(), app.chat.y()
        new_bx, new_by = self.clamp_mascot_pos(
            app,
            new_cx + app.chat.width() - app.mascot.CANVAS_W + 2,
            new_cy + app.chat.height() - app.mascot.CANVAS_H + 14,
        )
        app._chat_pos = (new_cx, new_cy)
        app._mascot_pos = (new_bx, new_by)

    def prepare_show_chat(self, app: App) -> None:
        if app.mascot.isVisible():
            bx, by = app.mascot.x(), app.mascot.y()
            cx, cy = self.clamp_chat_pos(
                app,
                bx + app.mascot.CANVAS_W - app.chat.width() - 2,
                by + app.mascot.CANVAS_H - app.chat.height() - 14,
            )
            app._mascot_pos = (bx, by)
            app._chat_pos = (cx, cy)
        if app._chat_pos is not None:
            app.chat.move(*self.clamp_chat_pos(app, *app._chat_pos))

    def show_mascot_at_saved_pos(self, app: App) -> None:
        if app._mascot_pos is not None:
            app.mascot.move(*app._mascot_pos)
        app.mascot.show()

    def reset_positions(self, app: App) -> None:
        app._mascot_pos, app._chat_pos = self._default_positions(app)
        if app.chat.isVisible():
            app.chat.move(*app._chat_pos)
        if app.mascot.isVisible():
            app.mascot.move(*app._mascot_pos)

    def capture_screenshot(self, ref_point: QPoint) -> str:
        screen = QApplication.screenAt(ref_point) or QApplication.primaryScreen()
        if screen is None:
            raise RuntimeError("Screen not found.")
        pm = screen.grabWindow(0)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not pm.save(buf, "JPG", 75):
            raise RuntimeError("Failed to encode screenshot.")
        return base64.b64encode(bytes(buf.data())).decode("ascii")
