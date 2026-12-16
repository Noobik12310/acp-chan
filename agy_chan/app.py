"""Application lifecycle, signal wiring, crash guard, and CLI entrypoint."""
from __future__ import annotations

import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from . import APP_ID, IS_WINDOWS, __version__
from .acp_client import AcpClient
from .backends import get_backend
from .config import load_config, log_error
from .ipc import IpcServer, send_ipc
from .ui.chat import ChatWindow
from .ui.mascot import MascotWindow
from .ui.sprites import SpriteSet, build_app_icon


class App:
    def __init__(self, qapp: QApplication):
        self.qapp = qapp
        self.cfg = load_config()
        self.backend = get_backend()
        self.sprites = SpriteSet()
        self.client = AcpClient(self.cfg)
        self.chat = ChatWindow(self.client, self.cfg, self.sprites)
        self.mascot = MascotWindow(self.sprites)
        self._suppress_mascot_on_hide = False
        self._call_reason = ""
        self._mascot_pos: tuple[int, int] | None = None
        self._chat_pos: tuple[int, int] | None = None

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

        self.backend.setup_app(self)

        self.mascot.show()
        self.client.connect_async()

        self.ipc = IpcServer(self._on_ipc_command)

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

    def _on_chat_about_to_hide(self) -> None:
        if self._suppress_mascot_on_hide:
            return
        self.backend.on_chat_about_to_hide(self)

    def _on_chat_visibility(self, visible: bool) -> None:
        self.backend.on_chat_visibility(self, visible)
        if visible:
            self.mascot.clear_done()
            self.mascot.hide()
        elif not self._suppress_mascot_on_hide:
            self.mascot.wake()
            self.backend.show_mascot_at_saved_pos(self)

    def reset_position(self) -> None:
        self.backend.reset_positions(self)

    def show_chat(self) -> None:
        self.backend.prepare_show_chat(self)
        self.mascot.clear_done()
        self.mascot.hide()
        self.chat.show_and_focus()
        self.backend.after_show_chat(self)

    def quit(self) -> None:
        self._suppress_mascot_on_hide = True
        self.backend.cleanup_app(self)
        self.client.shutdown()
        self.mascot._allow_close = True
        self.chat._allow_close = True
        self.qapp.quit()

    def _on_ipc_command(self, cmd: str) -> None:
        if cmd == "toggle":
            self.toggle()
        elif cmd == "show":
            self.show_chat()
        elif cmd == "quit":
            self.quit()

    def toggle(self) -> None:
        if self.chat.isVisible():
            self.chat.hide()
        else:
            self.show_chat()

    def take_screenshot_then_send(self, text: str) -> None:
        """Hide chat (without showing mascot), capture screen, restore chat."""
        was_visible = self.chat.isVisible()
        ref_point = self.chat.geometry().center() if was_visible else self.mascot.geometry().center()
        self._suppress_mascot_on_hide = True
        self.chat.hide()
        self.mascot.hide()

        def grab() -> None:
            data = None
            try:
                data = self.backend.capture_screenshot(ref_point)
            except Exception as e:
                self.chat.add_message("error", f"Screenshot failed: {e}")
            self._suppress_mascot_on_hide = False
            if was_visible:
                self.show_chat()
            else:
                self.backend.show_mascot_at_saved_pos(self)
            if data:
                self.chat.add_message("info", "📷 screenshot attached")
            self.client.send_prompt(text, data)

        QTimer.singleShot(350, grab)


def install_crash_guard() -> None:
    """Prevent unhandled exceptions in handlers from crashing the app; log them to disk."""
    import traceback

    def hook(t, v, tb):
        text = "".join(traceback.format_exception(t, v, tb))
        print(text, file=sys.stderr)
        log_error(text)

    sys.excepthook = hook


def main() -> int:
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
    icon = build_app_icon(_app.sprites)
    if not icon.isNull():
        qapp.setWindowIcon(icon)
    if arg in ("--toggle", "--show"):
        _app.show_chat()
    return qapp.exec()
