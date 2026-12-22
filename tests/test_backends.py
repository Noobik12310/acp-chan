"""Tests for platform backend isolation, Hyprland IPC hardening, and Windows helpers."""
from __future__ import annotations

import importlib
import sys
import threading
import types

from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QAction

from acp_chan import IS_WINDOWS
from tests.conftest import wait_until


def test_lazy_backend_isolation_on_linux():
    if IS_WINDOWS:
        return
    import acp_chan.app  # noqa: F401

    assert "acp_chan.backends.windows" not in sys.modules


def test_hyprland_move_window_allowlist_blocks_lua_injection(monkeypatch):
    if IS_WINDOWS:
        return
    from acp_chan.backends import hyprland

    sent: list[str] = []
    monkeypatch.setattr(hyprland, "_hypr_socket_cmd", lambda cmd: sent.append(cmd) or "")

    hyprland._hypr_move_window("ACP-chan", 10, 20)
    hyprland._hypr_move_window("ACP-chan Chat", 30, 40)
    hyprland._hypr_move_window('ACP-chan"}}); os.execute("id"); --', 0, 0)

    assert len(sent) == 2
    assert 'window="title:^ACP-chan$"' in sent[0]
    assert 'window="title:^ACP-chan Chat$"' in sent[1]


def test_hyprland_active_monitor_and_async_screenshot_off_main_thread(qapp, monkeypatch):
    if IS_WINDOWS:
        return
    from acp_chan.backends import hyprland

    monkeypatch.setattr(
        hyprland,
        "_hypr_socket_cmd",
        lambda cmd: '[{"name":"DP-1","focused":false},{"name":"HDMI-A-1","focused":true}]',
    )
    assert hyprland._hypr_active_monitor_name() == "HDMI-A-1"

    # Reject option-like monitor name
    monkeypatch.setattr(hyprland, "_hypr_socket_cmd", lambda cmd: '[{"name":"-evil","focused":true}]')
    assert hyprland._hypr_active_monitor_name() is None

    backend = hyprland.HyprlandBackend()
    main_tid = threading.get_ident()
    worker_tids: list[int] = []
    callback_tids: list[int] = []
    results: list[tuple[str | None, str | None]] = []

    def fake_capture(_ref: QPoint) -> str:
        worker_tids.append(threading.get_ident())
        return "ZmFrZS1qcGVn"

    monkeypatch.setattr(backend, "capture_screenshot", fake_capture)
    backend.capture_screenshot_async(
        QPoint(0, 0),
        lambda data, err: (callback_tids.append(threading.get_ident()), results.append((data, err))),
    )

    assert wait_until(qapp, lambda: len(results) == 1)
    assert results == [("ZmFrZS1qcGVn", None)]
    assert worker_tids[0] != main_tid
    assert callback_tids[0] == main_tid


def test_windows_hotkey_parser_and_autostart_recursion_guard(qapp, monkeypatch):
    """Import windows backend with stubbed winreg/wintypes so Windows logic is tested on Linux CI."""
    fake_winreg = types.ModuleType("winreg")
    fake_winreg.HKEY_CURRENT_USER = 1
    fake_winreg.KEY_READ = 2
    fake_winreg.REG_SZ = 1
    written: list[tuple] = []

    class _DummyKey:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    fake_winreg.CreateKey = lambda *_a: _DummyKey()
    fake_winreg.OpenKey = lambda *_a: _DummyKey()
    fake_winreg.QueryValueEx = lambda *_a: ("", 1)
    fake_winreg.SetValueEx = lambda _k, name, _r, _t, val: written.append((name, val))
    fake_winreg.DeleteValue = lambda *_a: None

    if "winreg" not in sys.modules:
        monkeypatch.setitem(sys.modules, "winreg", fake_winreg)
    if "ctypes.wintypes" not in sys.modules:
        fake_wintypes = types.ModuleType("ctypes.wintypes")
        monkeypatch.setitem(sys.modules, "ctypes.wintypes", fake_wintypes)

    # Ensure cleanup after test so lazy-isolation invariants remain untouched
    prev_mod = sys.modules.pop("acp_chan.backends.windows", None)
    try:
        win_mod = importlib.import_module("acp_chan.backends.windows")

        parsed = win_mod.WinHotkeyManager._parse_hotkey("win+shift+a")
        assert parsed == (
            win_mod.WinHotkeyManager._MOD_NOREPEAT
            | win_mod.WinHotkeyManager._MOD_WIN
            | win_mod.WinHotkeyManager._MOD_SHIFT,
            ord("A"),
            "Win+Shift+A",
        )
        assert win_mod.WinHotkeyManager._parse_hotkey("ctrl+alt+f12")[2] == "Ctrl+Alt+F12"
        assert win_mod.WinHotkeyManager._parse_hotkey("alt+space")[2] == "Alt+Space"
        assert win_mod.WinHotkeyManager._parse_hotkey("badmod+a") is None
        assert win_mod.WinHotkeyManager._parse_hotkey("") is None

        # Verify autostart points to acp_chan.pyw
        monkeypatch.setattr(win_mod, "winreg", fake_winreg)
        win_mod._set_win_autostart(True)
        assert written and written[-1][1].endswith('acp_chan.pyw"')

        # Verify toggling when registry write fails does NOT recurse infinitely
        backend = win_mod.WindowsBackend()
        act = QAction("Start with Windows")
        act.setCheckable(True)
        act.setChecked(False)
        backend._tray_autostart_act = act

        calls = 0

        def counted_toggle(checked: bool) -> None:
            nonlocal calls
            calls += 1
            if calls > 3:
                raise AssertionError("Infinite recursion in _on_autostart_toggled")
            backend._on_autostart_toggled(checked)

        monkeypatch.setattr(win_mod, "_set_win_autostart", lambda _enabled: None)
        monkeypatch.setattr(win_mod, "_win_autostart_enabled", lambda: False)
        act.toggled.connect(counted_toggle)

        act.setChecked(True)
        assert calls == 1
        assert not act.isChecked()
    finally:
        sys.modules.pop("acp_chan.backends.windows", None)
        if prev_mod is not None:
            sys.modules["acp_chan.backends.windows"] = prev_mod


def test_windows_installer_avoids_python_string_interpolation():
    from acp_chan import ROOT_DIR

    script = (ROOT_DIR / "install_windows.ps1").read_text(encoding="utf-8")
    assert "r'$SpritePath'" not in script
    assert "r'$IcoPath'" not in script
    assert "$icoCode = @'" in script
    assert '& $PythonExe -c $icoCode $SpritePath $IcoPath' in script
    assert 'Set-ItemProperty -Path $RunPath -Name "ACP-chan" -Value "`"$PythonW`" `"$PywScript`""' in script


def test_hyprland_popup_drag_throttles_rapid_moves(monkeypatch):
    if IS_WINDOWS:
        return
    from acp_chan.backends import hyprland

    moved: list[tuple[str, int, int]] = []
    now_box = [10.0]
    cur_box = [(100, 100)]

    monkeypatch.setattr(hyprland.time, "monotonic", lambda: now_box[0])
    monkeypatch.setattr(hyprland, "_hypr_cursorpos", lambda: cur_box[0])
    monkeypatch.setattr(hyprland, "_hypr_window_pos", lambda _t: (50, 50))
    monkeypatch.setattr(hyprland, "_hypr_move_window", lambda t, x, y: moved.append((t, x, y)))

    owner = types.SimpleNamespace(windowTitle=lambda: "ACP-chan", windowHandle=lambda: None)
    drag = hyprland._PopupWindowDrag(owner)
    drag.start(QPoint(0, 0))
    drag.move(QPoint(10, 0))  # enters drag mode at t=10.0
    assert moved == []

    now_box[0] = 10.005
    cur_box[0] = (110, 100)
    drag.move(QPoint(20, 0))  # throttled (<16ms)
    assert moved == []

    now_box[0] = 10.025
    cur_box[0] = (120, 105)
    drag.move(QPoint(30, 5))
    assert moved == [("ACP-chan", 70, 55)]

    now_box[0] = 10.050
    drag.move(QPoint(30, 5))  # same cursor pos skipped
    assert moved == [("ACP-chan", 70, 55)]


def test_hyprland_move_window_falls_back_to_dispatch_movewindowpixel(monkeypatch):
    if IS_WINDOWS:
        return
    from acp_chan.backends import hyprland

    sent: list[str] = []
    replies = iter(["ok", "unknown request", "ok"])
    monkeypatch.setattr(hyprland, "_hypr_socket_cmd", lambda cmd: (sent.append(cmd), next(replies, ""))[1])

    hyprland._hypr_move_window("ACP-chan", 10, 20)
    assert len(sent) == 1
    assert sent[0].startswith("eval hl.dispatch(")

    sent.clear()
    hyprland._hypr_move_window("ACP-chan", 10, 20)
    assert len(sent) == 2
    assert sent[0].startswith("eval hl.dispatch(")
    assert sent[1] == "dispatch movewindowpixel exact 10 20,title:^ACP-chan$"

    sent.clear()
    hyprland._hypr_move_window('evil"}}); os.execute("id"); --', 0, 0)
    assert sent == []


def test_windows_on_mascot_changed_updates_tray_icon(qapp, monkeypatch):
    from PyQt6.QtGui import QColor, QIcon, QPixmap

    fake_winreg = types.ModuleType("winreg")
    fake_winreg.HKEY_CURRENT_USER = 1
    fake_winreg.KEY_READ = 2
    fake_winreg.REG_SZ = 1
    if "winreg" not in sys.modules:
        monkeypatch.setitem(sys.modules, "winreg", fake_winreg)
    if "ctypes.wintypes" not in sys.modules:
        monkeypatch.setitem(sys.modules, "ctypes.wintypes", types.ModuleType("ctypes.wintypes"))

    prev_mod = sys.modules.pop("acp_chan.backends.windows", None)
    try:
        win_mod = importlib.import_module("acp_chan.backends.windows")
        backend = win_mod.WindowsBackend()
        applied_icons: list[QIcon] = []
        backend._tray = types.SimpleNamespace(setIcon=applied_icons.append)

        pm = QPixmap(16, 16)
        pm.fill(QColor("#38c98a"))
        valid_icon = QIcon(pm)
        backend.on_mascot_changed(None, valid_icon)
        assert len(applied_icons) == 1

        backend.on_mascot_changed(None, QIcon())
        assert len(applied_icons) == 1
    finally:
        sys.modules.pop("acp_chan.backends.windows", None)
        if prev_mod is not None:
            sys.modules["acp_chan.backends.windows"] = prev_mod
