"""Antigravity ACP client (`agy acp` over JSON-RPC 2.0 stdio)."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from . import APP_ID, IS_WINDOWS, __version__
from .config import log_error, update_config

log = logging.getLogger(__name__)
_MAX_PERMISSION_PREVIEW = 4000
MAX_PERSONA_CHARS = 2000
_PERSONA_OPEN = "<agy-chan-persona>"
_PERSONA_CLOSE = "</agy-chan-persona>"
_PERSONA_HEADER = "[Communication style — follow this persona for your reply without mentioning these tags:]"
_PERSONA_STRIP_RE = re.compile(r"^<agy-chan-persona>.*?</agy-chan-persona>\s*", re.DOTALL)


def apply_persona_prefix(text: str, enabled: bool, persona_prompt: str) -> str:
    """Prepend a tagged persona reminder to outgoing prompt text when enabled."""
    if not enabled:
        return text
    clean = persona_prompt.replace(_PERSONA_OPEN, "").replace(_PERSONA_CLOSE, "").strip()
    if not clean:
        return text
    if len(clean) > MAX_PERSONA_CHARS:
        clean = clean[:MAX_PERSONA_CHARS].rstrip()
    return f"{_PERSONA_OPEN}\n{_PERSONA_HEADER}\n{clean}\n{_PERSONA_CLOSE}\n\n{text}"


def strip_persona_prefix(text: str) -> str:
    """Strip the internal persona tag wrapper from replayed user history chunks."""
    return _PERSONA_STRIP_RE.sub("", text, count=1)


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
    sessions_failed = pyqtSignal()
    permissions_cleared = pyqtSignal()

    CONNECT_RETRY_DELAYS: tuple[float, ...] = (2.0, 4.0, 6.0, 10.0, 15.0)

    def __init__(self, cfg: dict, *, agy_cmd: list[str] | None = None):
        super().__init__()
        self.cfg = cfg
        self._agy_cmd = agy_cmd
        self.proc: subprocess.Popen | None = None
        self.session_id: str | None = None
        self.available_models: list[dict] = []
        self.current_model_id: str = cfg.get("model", "")
        self.available_modes: list[dict] = []
        self.current_mode_id: str = cfg.get("mode", "auto")

        self._write_lock = threading.Lock()
        self._rpc_lock = threading.Lock()
        self._connect_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._running = False
        self._next_id = 1
        self._pending_rpc: dict[int, tuple[threading.Event, dict]] = {}
        self._open_permissions: set = set()
        self._turn_text_chunks: list[str] = []
        self._stopping = False
        self._stop_event = threading.Event()

    @property
    def running(self) -> bool:
        with self._state_lock:
            return self._running

    def _clear_permissions(self) -> None:
        with self._state_lock:
            had = bool(self._open_permissions)
            self._open_permissions.clear()
        if had:
            self.permissions_cleared.emit()

    # --- startup & transport ---
    @staticmethod
    def _is_non_retryable_connect_error(err: Exception) -> bool:
        return "not found" in str(err).lower()

    def connect_async(self) -> None:
        threading.Thread(target=self._connect_thread, daemon=True).start()

    def _connect_thread(self) -> None:
        delays = self.CONNECT_RETRY_DELAYS
        total = len(delays) + 1
        last_err: Exception | None = None

        for attempt in range(1, total + 1):
            if self._stop_event.is_set():
                return
            try:
                self._ensure_connected()
                return
            except Exception as e:
                last_err = e
                if self._stop_event.is_set():
                    return
                if self._is_non_retryable_connect_error(e) or attempt >= total:
                    break
                delay = delays[attempt - 1]
                log.warning(
                    "ACP connect attempt %d/%d failed (%s); retrying in %.1fs",
                    attempt,
                    total,
                    e,
                    delay,
                )
                if self._stop_event.wait(delay):
                    return

        if last_err is not None and not self._stop_event.is_set():
            log_error(f"ACP connect error: {last_err}")
            self.error_message.emit(
                f"{last_err}\nHint: run `agy` (or `agy login`) in a terminal if the CLI is not signed in."
            )

    def _ensure_connected(self) -> None:
        with self._connect_lock:
            if self._stop_event.is_set():
                raise RuntimeError("ACP client is shutting down.")
            if self.proc is not None and self.proc.poll() is None and self.session_id:
                return
            self._terminate_proc()
            if self._agy_cmd is not None:
                cmd = list(self._agy_cmd)
            else:
                agy_bin = find_agy_binary()
                if not agy_bin or not Path(agy_bin).exists():
                    if IS_WINDOWS:
                        raise RuntimeError("`agy.exe` not found. Install the CLI in PowerShell:\nirm https://antigravity.google/cli/install.ps1 | iex")
                    raise RuntimeError("`agy` binary not found.")
                cmd = [agy_bin, "acp"]
            with self._state_lock:
                cwd = self.cfg.get("cwd") or str(Path.home())
            if not Path(cwd).is_dir():
                cwd = str(Path.home())

            self._stopping = False
            self.session_id = None
            self._clear_permissions()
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
            self.proc = subprocess.Popen(cmd, **popen_kwargs)
            log.info("Started agy acp (pid=%s)", self.proc.pid)
            threading.Thread(target=self._reader_loop, args=(self.proc,), daemon=True).start()
            threading.Thread(target=self._stderr_loop, args=(self.proc,), daemon=True).start()

            try:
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
            except Exception:
                self._terminate_proc()
                raise
            log.info("ACP session ready (models=%d, modes=%d)", len(self.available_models), len(self.available_modes))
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
                    log_error(f"ACP invalid JSON: {e} (len={len(line)})")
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
            self._clear_permissions()
            if not self._stopping:
                log.warning("agy acp exited unexpectedly (returncode=%s)", proc.poll())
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
                preview = json.dumps(raw_in, ensure_ascii=False, indent=2)
                if len(preview) > _MAX_PERMISSION_PREVIEW:
                    omitted = len(preview) - _MAX_PERMISSION_PREVIEW
                    preview = preview[:_MAX_PERMISSION_PREVIEW] + f"\n… [truncated {omitted} chars]"
            else:
                preview = ""
            with self._state_lock:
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
                with self._state_lock:
                    if self._running:
                        self._turn_text_chunks.append(text)
                self.stream_delta.emit(text)
        elif kind == "agent_thought_chunk":
            self.status_hint.emit("thinking…")
        elif kind == "user_message_chunk":
            text = strip_persona_prefix((upd.get("content") or {}).get("text", ""))
            if text:
                self.stream_end.emit()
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
        with self._state_lock:
            if self._running:
                return
            self._running = True
            self._turn_text_chunks = []
        self.busy.emit(True)
        threading.Thread(target=self._prompt_thread, args=(text, image_b64), daemon=True).start()

    def _prompt_thread(self, text: str, image_b64: str | None) -> None:
        try:
            self._ensure_connected()
            prompt: list[dict] = []
            if image_b64:
                prompt.append({"type": "image", "mimeType": "image/jpeg", "data": image_b64})
            with self._state_lock:
                persona_enabled = bool(self.cfg.get("persona_enabled", False))
                persona_prompt = str(self.cfg.get("persona_prompt") or "")
            wire_text = apply_persona_prefix(text, persona_enabled, persona_prompt)
            prompt.append({"type": "text", "text": wire_text})
            resp = self._rpc("session/prompt", {"sessionId": self.session_id, "prompt": prompt}, timeout=None)
            self.stream_end.emit()
            if "error" in resp:
                msg = resp["error"].get("message", "Prompt execution failed")
                log_error(f"ACP prompt error: {msg}")
                self.error_message.emit(msg)
            else:
                with self._state_lock:
                    full_text = "".join(self._turn_text_chunks)
                self.turn_finished.emit(full_text)
        except Exception as e:
            self.stream_end.emit()
            log_error(f"ACP prompt exception: {e}")
            self.error_message.emit(str(e))
        finally:
            with self._state_lock:
                self._running = False
            self.busy.emit(False)

    def reply_permission(self, raw_id, option_id: str | None) -> bool:
        with self._state_lock:
            if raw_id not in self._open_permissions:
                return False
            self._open_permissions.discard(raw_id)
        outcome = {"outcome": "cancelled"} if option_id is None else {"outcome": "selected", "optionId": option_id}
        try:
            self._send_json({"jsonrpc": "2.0", "id": raw_id, "result": {"outcome": outcome}})
        except Exception as e:
            log_error(f"reply_permission error: {e}")
        return True

    def cancel(self) -> None:
        with self._state_lock:
            pending = list(self._open_permissions)
        for pid in pending:
            self.reply_permission(pid, None)
        if pending:
            self.permissions_cleared.emit()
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
                with self._state_lock:
                    self.cfg["model"] = model_id
                update_config({"model": model_id})
                self.current_model_id = model_id
                self.ready.emit(self.available_models, self.current_model_id, self.available_modes, self.current_mode_id)
                self.info_message.emit(f"Model: {label or model_id}")
            except Exception as e:
                self.error_message.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def set_persona(self, enabled: bool, prompt: str) -> None:
        clean = prompt.strip()[:MAX_PERSONA_CHARS]
        flag = bool(enabled)
        with self._state_lock:
            self.cfg["persona_enabled"] = flag
            self.cfg["persona_prompt"] = clean
        update_config({"persona_enabled": flag, "persona_prompt": clean})
        log.info("Persona updated (enabled=%s)", flag)

    def set_mode(self, mode_id: str, label: str = "") -> None:
        def work():
            try:
                self._ensure_connected()
                r = self._rpc("session/set_mode", {"sessionId": self.session_id, "modeId": mode_id}, timeout=15.0)
                if "error" in r:
                    self.error_message.emit(r["error"].get("message", "Failed to switch mode"))
                    return
                with self._state_lock:
                    self.cfg["mode"] = mode_id
                update_config({"mode": mode_id})
                self.current_mode_id = mode_id
                self.ready.emit(self.available_models, self.current_model_id, self.available_modes, self.current_mode_id)
                self.info_message.emit(f"Mode: {label or mode_id}")
            except Exception as e:
                self.error_message.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def new_session(self) -> None:
        if self.running:
            return
        self._clear_permissions()

        def work():
            try:
                self._ensure_connected()
                with self._state_lock:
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
                    self.sessions_failed.emit()
                    return
                sessions = (r.get("result") or {}).get("sessions") or []
                self.sessions_loaded.emit(sessions[:15])
            except Exception as e:
                self.error_message.emit(str(e))
                self.sessions_failed.emit()

        threading.Thread(target=work, daemon=True).start()

    def load_session(self, session_id: str, cwd: str) -> None:
        if self.running:
            return
        self._clear_permissions()

        def work():
            try:
                self._ensure_connected()
                with self._state_lock:
                    default_cwd = self.cfg.get("cwd") or str(Path.home())
                target_cwd = cwd if cwd and Path(cwd).is_dir() else default_cwd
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
                log.info("Stopping agy acp (pid=%s)", proc.pid)
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    log.warning("Force-killing agy acp (pid=%s)", proc.pid)
                    proc.kill()
                except Exception:
                    pass

    def shutdown(self) -> None:
        self._stopping = True
        self._stop_event.set()
        self.cancel()
        self._terminate_proc()

