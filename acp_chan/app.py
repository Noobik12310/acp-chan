"""Application lifecycle, signal wiring, crash guard, and CLI entrypoint."""
from __future__ import annotations

import logging
import sys
import threading

from PyQt6.QtCore import QTimer, QtMsgType, qInstallMessageHandler
from PyQt6.QtWidgets import QApplication

from . import APP_ID, IS_WINDOWS, __version__
from .acp_client import AcpClient
from .backends import get_backend
from .config import DEFAULT_PERSONA, ensure_logging, load_config, setup_logging, update_config
from .ipc import InstanceLock, IpcServer, send_ipc
from .mascots import discover_mascots, get_mascot_pack, is_default_persona_prompt
from .providers import is_provider_available, load_providers
from .ui.chat import ChatWindow
from .ui.mascot import MascotWindow
from .ui.sprites import SpriteSet, build_app_icon
from .updater import AutoUpdater, UpdateCheckResult, spawn_relaunch

log = logging.getLogger(__name__)
_qt_log = logging.getLogger("acp_chan.qt")
_qt_guard = threading.local()
_QT_HANDLER = None


class App:
    def __init__(self, qapp: QApplication):
        self.qapp = qapp
        self.cfg = load_config()
        self.backend = get_backend()
        log.info("Platform backend selected: %s", type(self.backend).__name__)
        pack = get_mascot_pack(str(self.cfg.get("mascot") or "agy"))
        self.cfg["mascot"] = pack.id
        self.sprites = SpriteSet(pack.directory, hue_shift=pack.hue_shift)
        self.client = AcpClient(self.cfg)
        self.chat = ChatWindow(self.client, self.cfg, self.sprites)
        self.chat.apply_theme(pack.accent)
        self.mascot = MascotWindow(self.sprites)
        self.mascot.refresh_sprites(pack.name)
        self.mascot.set_switcher_providers(self._agent_menu_items, self._mascot_menu_items)
        self._suppress_mascot_on_hide = False
        self._capturing_screenshot = False
        self._pending_auto_apply = False
        self._call_reason = ""
        self._mascot_pos: tuple[int, int] | None = None
        self._chat_pos: tuple[int, int] | None = None
        self.updater = AutoUpdater(self.cfg)

        self.mascot.clicked.connect(self.show_chat)
        self.mascot.quit_requested.connect(self.quit)
        self.mascot.reset_position_requested.connect(self.reset_position)
        self.mascot.agent_selected.connect(self.switch_agent)
        self.mascot.mascot_selected.connect(self.switch_mascot)
        self.chat.about_to_hide.connect(self._on_chat_about_to_hide)
        self.chat.visibility_changed.connect(self._on_chat_visibility)
        self.chat.screenshot_send_requested.connect(self.take_screenshot_then_send)
        self.chat.reset_position_requested.connect(self.reset_position)
        self.chat.permission_answered.connect(self._clear_call)
        self.chat.call_acknowledged.connect(self._clear_call)
        self.chat.agent_selected.connect(self.switch_agent)
        self.chat.mascot_selected.connect(self.switch_mascot)

        self.client.busy.connect(self._on_busy)
        self.client.permission_request.connect(lambda *_: self._set_call("Need OK!"))
        self.client.turn_finished.connect(self._on_turn_finished)

        self.updater.check_finished.connect(self._on_update_check_finished)
        self.updater.update_applied.connect(self._on_update_applied)
        self.updater.update_failed.connect(self._on_update_failed)

        self.backend.setup_app(self)

        self.mascot.show()
        self.client.connect_async()
        self.updater.start()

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
        if self._pending_auto_apply and not self.client.running:
            self._pending_auto_apply = False
            self.updater.apply_async(manual=False)

    def check_updates(self, *, manual: bool = True) -> None:
        auto = bool(self.cfg.get("auto_update", False)) and not self.client.running
        self.updater.check_async(manual=manual, auto_apply=auto)

    def install_update(self) -> None:
        if self.client.running:
            self.backend.show_notification("ACP-chan update", "Finish current task before updating.")
            return
        self.updater.apply_async(manual=True)

    def set_auto_update(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self.cfg["auto_update"] = enabled
        update_config({"auto_update": enabled})
        self.updater.set_enabled(enabled)

    def _on_update_check_finished(self, result: UpdateCheckResult, manual: bool) -> None:
        if not manual and result.status == "update_available" and self.cfg.get("auto_update", False):
            if self.client.running:
                self._pending_auto_apply = True
            else:
                self.updater.apply_async(manual=False)
                return
        self.backend.on_update_status(self, result, manual=manual)

    def _on_update_applied(self, msg: str) -> None:
        log.info("Update applied: %s; restarting", msg)
        self.backend.show_notification("ACP-chan updated", f"{msg}. Restarting...")
        if spawn_relaunch():
            QTimer.singleShot(250, self.quit)
        else:
            self.backend.on_update_error(self, "Updated, please restart ACP-chan manually.", manual=True)

    def _on_update_failed(self, err: str, manual: bool) -> None:
        log.warning("Update failed: %s", err)
        self.backend.on_update_error(self, err, manual=manual)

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

    def _agent_menu_items(self) -> list[tuple[str, str, bool]]:
        cur = self.client.provider_id
        items: list[tuple[str, str, bool]] = []
        for p in load_providers(self.cfg.get("custom_agents")):
            dot = "" if p.id == cur else ("● " if is_provider_available(p) else "○ ")
            items.append((p.id, f"{dot}{p.name}", p.id == cur))
        return items

    def _mascot_menu_items(self) -> list[tuple[str, str, bool]]:
        cur = str(self.cfg.get("mascot") or "agy")
        return [(p.id, p.name, p.id == cur) for p in discover_mascots()]

    def switch_mascot(self, mascot_id: str) -> None:
        packs = discover_mascots()
        pack = get_mascot_pack(mascot_id, packs)
        self.cfg["mascot"] = pack.id
        update_config({"mascot": pack.id})
        cur_prompt = str(self.cfg.get("persona_prompt") or "")
        if pack.builtin and is_default_persona_prompt(cur_prompt, packs):
            target_prompt = pack.default_persona or DEFAULT_PERSONA
            if target_prompt != cur_prompt:
                self.client.set_persona(bool(self.cfg.get("persona_enabled", True)), target_prompt)
        self.sprites.reload(pack.directory, hue_shift=pack.hue_shift)
        self.mascot.refresh_sprites(pack.name)
        self.chat.peek_stage.refresh_sprites()
        self.chat.apply_theme(pack.accent)
        icon = build_app_icon(self.sprites)
        if not icon.isNull():
            self.qapp.setWindowIcon(icon)
            self.backend.on_mascot_changed(self, icon)
        self.chat.add_message("info", f"Mascot: {pack.name}")
        if not pack.builtin and pack.default_persona.strip() and pack.default_persona.strip() != cur_prompt.strip():
            self.chat.add_message(
                "info",
                f"Custom mascot '{pack.name}' includes a persona prompt (not auto-applied; review via ♡ → Default).",
            )
        log.info("Switched mascot pack to %s", pack.id)

    def switch_agent(self, provider_id: str) -> None:
        if not self.client.switch_provider(provider_id):
            return
        if self.cfg.get("sync_mascot_with_agent", True):
            provider = self.client.active_provider()
            target_mascot = provider.default_mascot
            if target_mascot and target_mascot != str(self.cfg.get("mascot") or "agy"):
                packs = discover_mascots()
                if any(p.id == target_mascot for p in packs):
                    self.switch_mascot(target_mascot)

    def show_chat(self) -> None:
        self.backend.prepare_show_chat(self)
        self.mascot.clear_done()
        self.mascot.hide()
        self.chat.show_and_focus()
        self.backend.after_show_chat(self)

    def quit(self) -> None:
        log.info("Shutting down %s cleanly", APP_ID)
        self._suppress_mascot_on_hide = True
        self.updater.stop()
        self.ipc.close()
        self.backend.cleanup_app(self)
        self.client.shutdown()
        self.mascot._allow_close = True
        self.chat._allow_close = True
        self.qapp.quit()

    def _on_ipc_command(self, cmd: str) -> None:
        log.info("IPC command received: %s", cmd[:32])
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
        """Hide chat (without showing mascot), capture screen asynchronously, restore chat."""
        if self._capturing_screenshot or self.client.running:
            return
        self._capturing_screenshot = True
        was_visible = self.chat.isVisible()
        ref_point = self.chat.geometry().center() if was_visible else self.mascot.geometry().center()
        self._suppress_mascot_on_hide = True
        self.chat.hide()
        self.mascot.hide()

        def finish(data: str | None, error: str | None) -> None:
            self._capturing_screenshot = False
            self._suppress_mascot_on_hide = False
            if was_visible:
                self.show_chat()
            else:
                self.backend.show_mascot_at_saved_pos(self)
            if error or not data:
                self.chat.add_message("error", f"Screenshot failed: {error or 'empty capture'} (message not sent)")
                if not self.chat.input.toPlainText().strip():
                    self.chat.input.setPlainText(text)
                return
            self.chat.add_message("user", f"{text}  📷")
            self.chat.add_message("info", "📷 screenshot attached")
            self.client.send_prompt(text, data)

        QTimer.singleShot(350, lambda: self.backend.capture_screenshot_async(ref_point, finish))


def install_crash_guard() -> None:
    """Install global exception hooks for main thread, worker threads, and Qt messages."""
    global _QT_HANDLER

    def sys_hook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            if sys.__excepthook__ is not None:
                sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        try:
            ensure_logging()
            log.critical("Unhandled exception", exc_info=(exc_type, exc_value, exc_tb))
        except Exception:
            pass

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit:
            return
        try:
            ensure_logging()
            tname = args.thread.name if args.thread is not None else "unknown"
            log.critical(
                "Unhandled exception in thread %s",
                tname,
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )
        except Exception:
            pass

    qt_levels = {
        QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR,
        QtMsgType.QtFatalMsg: logging.CRITICAL,
    }

    def qt_handler(msg_type, context, message: str) -> None:
        level = qt_levels.get(msg_type)
        if level is None or getattr(_qt_guard, "active", False):
            return
        _qt_guard.active = True
        try:
            ensure_logging()
            category = getattr(context, "category", None)
            if category and category != "default":
                _qt_log.log(level, "[%s] %s", category, message)
            else:
                _qt_log.log(level, "%s", message)
        except Exception:
            pass
        finally:
            _qt_guard.active = False

    sys.excepthook = sys_hook
    threading.excepthook = thread_hook
    _QT_HANDLER = qt_handler
    qInstallMessageHandler(_QT_HANDLER)


def main() -> int:
    args = sys.argv[1:]
    debug = "--debug" in args
    cmds = [a for a in args if a != "--debug"]
    arg = cmds[0] if cmds else ""
    if arg in ("--version", "-v"):
        print(f"{APP_ID} {__version__}")
        return 0
    qapp = QApplication(sys.argv)
    if not IS_WINDOWS:
        qapp.setDesktopFileName(APP_ID)
    qapp.setApplicationName(APP_ID)
    qapp.setQuitOnLastWindowClosed(False)

    ipc_cmd = arg[2:] if arg in ("--toggle", "--show", "--quit") else "show"
    if send_ipc(ipc_cmd):
        return 0
    if arg == "--quit":
        return 0

    lock = InstanceLock()
    if not lock.acquire(timeout_ms=100):
        # Another instance holds the lock (busy or starting up); retry forwarding instead of hijacking its socket.
        send_ipc(ipc_cmd, timeout_ms=1000)
        return 0

    try:
        setup_logging(debug=debug)
        install_crash_guard()
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        log.info("Starting %s %s (platform=%s, python=%s, debug=%s)", APP_ID, __version__, sys.platform, py_ver, debug)

        _app = App(qapp)
        icon = build_app_icon(_app.sprites)
        if not icon.isNull():
            qapp.setWindowIcon(icon)
        if arg in ("--toggle", "--show"):
            _app.show_chat()
        code = qapp.exec()
        log.info("Exited %s (code=%s)", APP_ID, code)
        return code
    finally:
        lock.release()
