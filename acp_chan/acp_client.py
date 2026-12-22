"""Universal ACP client (Agent Client Protocol over JSON-RPC 2.0 stdio)."""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from . import APP_ID, IS_WINDOWS, __version__
from .config import log_error, update_config
from .providers import AgentProvider, find_executable, get_provider, resolve_provider_command

log = logging.getLogger(__name__)
_MAX_PERMISSION_PREVIEW = 4000
_MAX_STDERR_CHARS = 500
MAX_PERSONA_CHARS = 2000
_PERSONA_OPEN = "<acp-chan-persona>"
_PERSONA_CLOSE = "</acp-chan-persona>"
_LEGACY_PERSONA_OPEN = "<agy-chan-persona>"
_LEGACY_PERSONA_CLOSE = "</agy-chan-persona>"
_PERSONA_HEADER = "[Communication style — follow this persona for your reply without mentioning these tags:]"
_PERSONA_STRIP_RE = re.compile(
    r"^<(?:acp|agy)-chan-persona>.*?</(?:acp|agy)-chan-persona>\s*",
    re.DOTALL,
)
_AUTH_SCHEME_RE = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_KNOWN_TOKEN_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{12,}|gh[po]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{20,}|AIza[0-9A-Za-z_-]{20,}|xox[baprs]-[A-Za-z0-9-]{10,})\b"
)
_KV_SECRET_RE = re.compile(
    r'(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|token|secret|password|passwd|authorization)\b(\s*[=:]\s*)(["\']?)[^\s"\',;}{]+\3'
)


def _is_valid_rpc_id(val: object) -> bool:
    """Return True if val is a valid hashable JSON-RPC request/response id."""
    return isinstance(val, (str, int)) and not isinstance(val, bool)


def _rpc_error_message(resp: dict, default: str) -> str:
    """Extract a readable error message from a JSON-RPC error response."""
    err = resp.get("error")
    if isinstance(err, dict):
        msg = err.get("message")
        if msg is not None and str(msg):
            return str(msg)
    elif isinstance(err, str) and err:
        return err
    return default


def _format_permission_preview(name: str, raw_in: object) -> str:
    """Format full tool arguments for permission prompts, keeping head and tail if truncated."""
    if name == "run_command" and isinstance(raw_in, dict) and raw_in.get("CommandLine"):
        cmd_line = str(raw_in["CommandLine"])
        extras = {
            k: v for k, v in raw_in.items()
            if k != "CommandLine" and v not in (None, "", [], {})
        }
        preview = f"{cmd_line}\n{json.dumps(extras, ensure_ascii=False, indent=2)}" if extras else cmd_line
    elif raw_in:
        preview = json.dumps(raw_in, ensure_ascii=False, indent=2)
    else:
        return ""
    if len(preview) > _MAX_PERMISSION_PREVIEW:
        half = _MAX_PERMISSION_PREVIEW // 2
        omitted = len(preview) - _MAX_PERMISSION_PREVIEW
        return f"{preview[:half]}\n… [TRUNCATED {omitted} chars — review carefully] …\n{preview[-half:]}"
    return preview


def _sanitize_stderr_line(line: str, max_chars: int = _MAX_STDERR_CHARS) -> str:
    """Redact common credentials/tokens and bound stderr line length before logging."""
    redacted = _AUTH_SCHEME_RE.sub(r"\1 [REDACTED]", line)
    redacted = _KNOWN_TOKEN_RE.sub("[REDACTED]", redacted)
    redacted = _KV_SECRET_RE.sub(r"\1\2\3[REDACTED]\3", redacted)
    if len(redacted) > max_chars:
        return redacted[:max_chars] + "… [truncated]"
    return redacted


def apply_persona_prefix(text: str, enabled: bool, persona_prompt: str) -> str:
    """Prepend a tagged persona reminder to outgoing prompt text when enabled."""
    if not enabled:
        return text
    clean = (
        persona_prompt.replace(_PERSONA_OPEN, "")
        .replace(_PERSONA_CLOSE, "")
        .replace(_LEGACY_PERSONA_OPEN, "")
        .replace(_LEGACY_PERSONA_CLOSE, "")
        .strip()
    )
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
    return find_executable("agy")


def _flatten_config_option_values(raw_opts: object, *, id_key: str) -> list[dict]:
    """Flatten ACP configOption choices (both flat and grouped) into widget dicts."""
    items: list[dict] = []
    if not isinstance(raw_opts, list):
        return items
    for entry in raw_opts:
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("options"), list):
            items.extend(_flatten_config_option_values(entry["options"], id_key=id_key))
            continue
        val = entry.get("value")
        if val is None:
            continue
        items.append({
            id_key: str(val),
            "name": str(entry.get("name") or val),
            "description": str(entry.get("description") or ""),
        })
    return items


def _parse_capabilities(caps: object) -> dict:
    """Normalize ACP initialize result.agentCapabilities."""
    if not isinstance(caps, dict) or not caps:
        return {"images": True, "history": True}
    prompt_caps = caps.get("promptCapabilities")
    if isinstance(prompt_caps, dict) and prompt_caps:
        supports_images = bool(prompt_caps.get("image", False))
    else:
        supports_images = True
    sess_caps = caps.get("sessionCapabilities")
    has_list = isinstance(sess_caps, dict) and sess_caps.get("list") is not None
    supports_history = bool(caps.get("loadSession") or caps.get("load_session") or has_list)
    return {"images": supports_images, "history": supports_history}


class AcpClient(QObject):
    """Client for any ACP-compatible agent over JSON-RPC stdio."""

    ready = pyqtSignal(list, str, list, str)              # models, cur_model, modes, cur_mode
    provider_changed = pyqtSignal(str, str)               # provider_id, provider_name
    cwd_changed = pyqtSignal(str)                         # resolved project folder
    capabilities_changed = pyqtSignal(dict)               # {"images": bool, "history": bool}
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

    def __init__(self, cfg: dict, *, acp_cmd: list[str] | None = None):
        super().__init__()
        self.cfg = cfg
        self._acp_cmd = acp_cmd
        self.provider_id: str = str(cfg.get("provider") or "agy")
        self.proc: subprocess.Popen | None = None
        self.session_id: str | None = None
        self.available_models: list[dict] = []
        self.current_model_id: str = self._saved_pref("model")
        self.available_modes: list[dict] = []
        self.current_mode_id: str = self._saved_pref("mode", "auto")
        self.capabilities: dict = {"images": True, "history": True}
        self._model_config_id: str | None = None
        self._mode_config_id: str | None = None

        self._write_lock = threading.Lock()
        self._rpc_lock = threading.Lock()
        self._connect_lock = threading.Lock()
        self._session_op_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._running = False
        self._next_id = 1
        self._pending_rpc: dict[int, tuple[threading.Event, dict]] = {}
        self._open_permissions: set = set()
        self._turn_text_chunks: list[str] = []
        self._stopping = False
        self._stop_event = threading.Event()
        self._connect_gen = 0
        self._session_op_gen = 0

    def active_provider(self) -> AgentProvider:
        with self._state_lock:
            pid = self.provider_id
            custom = self.cfg.get("custom_agents")
        return get_provider(pid, custom if isinstance(custom, list) else None)

    def _saved_pref(self, key: str, default: str = "") -> str:
        prefs = self.cfg.get("provider_prefs")
        if isinstance(prefs, dict):
            entry = prefs.get(self.provider_id)
            if isinstance(entry, dict) and isinstance(entry.get(key), str) and entry[key]:
                return entry[key]
        if self.provider_id == "agy" and isinstance(self.cfg.get(key), str) and self.cfg[key]:
            return self.cfg[key]
        return default

    def _persist_pref(self, key: str, value: str) -> None:
        with self._state_lock:
            pid = self.provider_id
            prefs = self.cfg.setdefault("provider_prefs", {})
            if not isinstance(prefs, dict):
                prefs = {}
                self.cfg["provider_prefs"] = prefs
            entry = prefs.setdefault(pid, {})
            if not isinstance(entry, dict):
                entry = {}
                prefs[pid] = entry
            entry[key] = value
            if pid == "agy":
                self.cfg[key] = value
            prefs_copy = {k: dict(v) if isinstance(v, dict) else v for k, v in prefs.items()}
        updates: dict = {"provider_prefs": prefs_copy}
        if pid == "agy":
            updates[key] = value
        update_config(updates)

    @property
    def running(self) -> bool:
        with self._state_lock:
            return self._running

    @property
    def is_connected(self) -> bool:
        """Return True when the active ACP subprocess is alive with an open session."""
        with self._state_lock:
            return self.proc is not None and self.proc.poll() is None and bool(self.session_id)

    def _ready_snapshot(self) -> tuple[list[dict], str, list[dict], str]:
        with self._state_lock:
            return (
                list(self.available_models),
                self.current_model_id,
                list(self.available_modes),
                self.current_mode_id,
            )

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
        with self._state_lock:
            gen = self._connect_gen
        threading.Thread(target=self._connect_thread, args=(gen,), daemon=True).start()

    def _connect_thread(self, gen: int) -> None:
        delays = self.CONNECT_RETRY_DELAYS
        total = len(delays) + 1
        last_err: Exception | None = None

        for attempt in range(1, total + 1):
            if self._stop_event.is_set() or self._connect_gen != gen:
                return
            try:
                self._ensure_connected()
                return
            except Exception as e:
                last_err = e
                if self._stop_event.is_set() or self._connect_gen != gen:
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

        if last_err is not None and not self._stop_event.is_set() and self._connect_gen == gen:
            provider = self.active_provider()
            log_error(f"ACP connect error ({provider.id}): {last_err}")
            msg = str(last_err)
            if provider.hint and provider.hint not in msg:
                msg = f"{msg}\nHint: {provider.hint}"
            self.error_message.emit(msg)

    def _ensure_connected(self) -> None:
        with self._connect_lock:
            with self._state_lock:
                connect_gen = self._connect_gen
                cur_proc = self.proc
                cur_sid = self.session_id
            if self._stop_event.is_set():
                raise RuntimeError("ACP client is shutting down.")
            if cur_proc is not None and cur_proc.poll() is None and cur_sid:
                return
            self._terminate_proc()
            provider = self.active_provider()
            if self._acp_cmd is not None:
                cmd = list(self._acp_cmd)
            else:
                resolved = resolve_provider_command(provider)
                if not resolved:
                    raise RuntimeError(f"`{provider.name}` CLI not found.\nHint: {provider.hint}")
                cmd = resolved
            with self._state_lock:
                cwd = self.cfg.get("cwd") or str(Path.home())
            if not Path(cwd).is_dir():
                cwd = str(Path.home())

            with self._state_lock:
                if self._stop_event.is_set() or self._connect_gen != connect_gen:
                    raise RuntimeError("ACP provider switched.")
                self._stopping = False
                self.session_id = None
                self._model_config_id = None
                self._mode_config_id = None
            self._clear_permissions()
            env = os.environ.copy()
            env["NPM_CONFIG_UPDATE_NOTIFIER"] = "false"
            env["NPM_CONFIG_FUND"] = "false"
            env["NO_UPDATE_NOTIFIER"] = "1"
            popen_kwargs: dict = {
                "stdin": subprocess.PIPE,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "bufsize": 1,
                "cwd": cwd,
                "env": env,
            }
            if IS_WINDOWS:
                popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            proc = subprocess.Popen(cmd, **popen_kwargs)
            with self._state_lock:
                if self._stop_event.is_set() or self._connect_gen != connect_gen:
                    aborted = True
                else:
                    self.proc = proc
                    aborted = False
            if aborted:
                self._terminate_proc(target=proc)
                raise RuntimeError("ACP provider switched.")
            log.info("Started %s ACP (pid=%s)", provider.id, proc.pid)
            threading.Thread(target=self._reader_loop, args=(proc,), daemon=True).start()
            threading.Thread(target=self._stderr_loop, args=(proc,), daemon=True).start()

            init_timeout = 60.0 if Path(cmd[0]).stem.lower() == "npx" else 20.0
            try:
                init = self._rpc(
                    "initialize",
                    {
                        "protocolVersion": 1,
                        "clientCapabilities": {},
                        "clientInfo": {"name": APP_ID, "version": __version__},
                    },
                    timeout=init_timeout,
                    proc=proc,
                )
                if "error" in init:
                    raise RuntimeError(_rpc_error_message(init, "Initialize failed"))

                init_res = init.get("result")
                caps = _parse_capabilities(init_res.get("agentCapabilities") if isinstance(init_res, dict) else None)
                with self._state_lock:
                    if self._stop_event.is_set() or self._connect_gen != connect_gen:
                        raise RuntimeError("ACP provider switched.")
                    self.capabilities = caps
                self.capabilities_changed.emit(dict(caps))

                sess = self._rpc("session/new", {"cwd": cwd, "mcpServers": []}, timeout=25.0, proc=proc)
                if "error" in sess:
                    raise RuntimeError(_rpc_error_message(sess, "session/new failed"))
                raw_res = sess.get("result")
                res = raw_res if isinstance(raw_res, dict) else {}
                with self._state_lock:
                    if self._stop_event.is_set() or self._connect_gen != connect_gen:
                        raise RuntimeError("ACP provider switched.")
                self._apply_session_meta(res)
                self._apply_saved_prefs(proc=proc)
                with self._state_lock:
                    if self._stop_event.is_set() or self._connect_gen != connect_gen:
                        raise RuntimeError("ACP provider switched.")
                    models = list(self.available_models)
                    cur_model = self.current_model_id
                    modes = list(self.available_modes)
                    cur_mode = self.current_mode_id
            except Exception:
                self._terminate_proc(target=proc)
                raise
            log.info("ACP session ready (provider=%s, models=%d, modes=%d)", provider.id, len(models), len(modes))
            self.ready.emit(models, cur_model, modes, cur_mode)

    def _apply_session_meta(self, res: object) -> None:
        if not isinstance(res, dict):
            return
        new_sid = str(res["sessionId"]) if res.get("sessionId") else None

        raw_models = res.get("models")
        models_info = raw_models if isinstance(raw_models, dict) else {}
        avail_models = models_info.get("availableModels")
        new_models: list[dict] | None = None
        new_model_cfg_id: str | None = None
        new_model_cfg_set = False
        new_cur_model: str | None = None
        if isinstance(avail_models, list) and avail_models:
            clean_models = [m for m in avail_models if isinstance(m, dict)]
            if clean_models:
                new_models = clean_models
                new_model_cfg_id = None
                new_model_cfg_set = True
        if models_info.get("currentModelId"):
            new_cur_model = str(models_info["currentModelId"])

        raw_modes = res.get("modes")
        modes_info = raw_modes if isinstance(raw_modes, dict) else {}
        avail_modes = modes_info.get("availableModes")
        new_modes: list[dict] | None = None
        new_mode_cfg_id: str | None = None
        new_mode_cfg_set = False
        new_cur_mode: str | None = None
        if isinstance(avail_modes, list) and avail_modes:
            clean_modes = [m for m in avail_modes if isinstance(m, dict)]
            if clean_modes:
                new_modes = clean_modes
                new_mode_cfg_id = None
                new_mode_cfg_set = True
        if modes_info.get("currentModeId"):
            new_cur_mode = str(modes_info["currentModeId"])

        config_opts = res.get("configOptions")
        if isinstance(config_opts, list):
            for opt in config_opts:
                if not isinstance(opt, dict):
                    continue
                cat = str(opt.get("category") or opt.get("id") or "").lower()
                opt_id = str(opt.get("id") or "")
                cur_val = opt.get("currentValue")
                if cat == "model" and not models_info.get("availableModels"):
                    parsed = _flatten_config_option_values(opt.get("options"), id_key="modelId")
                    if parsed:
                        new_models = parsed
                        new_model_cfg_id = opt_id or "model"
                        new_model_cfg_set = True
                        if cur_val is not None:
                            new_cur_model = str(cur_val)
                elif cat == "mode" and not modes_info.get("availableModes"):
                    parsed = _flatten_config_option_values(opt.get("options"), id_key="id")
                    if parsed:
                        new_modes = parsed
                        new_mode_cfg_id = opt_id or "mode"
                        new_mode_cfg_set = True
                        if cur_val is not None:
                            new_cur_mode = str(cur_val)

        with self._state_lock:
            if new_sid is not None:
                self.session_id = new_sid
            if new_models is not None:
                self.available_models = new_models
            if new_model_cfg_set:
                self._model_config_id = new_model_cfg_id
            if new_cur_model is not None:
                self.current_model_id = new_cur_model
            if new_modes is not None:
                self.available_modes = new_modes
            if new_mode_cfg_set:
                self._mode_config_id = new_mode_cfg_id
            if new_cur_mode is not None:
                self.current_mode_id = new_cur_mode

    def _set_model_rpc(self, model_id: str, *, proc: subprocess.Popen | None = None) -> dict:
        with self._state_lock:
            sid = self.session_id
            cfg_id = self._model_config_id
        if cfg_id:
            return self._rpc(
                "session/set_config_option",
                {"sessionId": sid, "configId": cfg_id, "value": model_id},
                timeout=15.0,
                proc=proc,
            )
        return self._rpc("session/set_model", {"sessionId": sid, "modelId": model_id}, timeout=15.0, proc=proc)

    def _set_mode_rpc(self, mode_id: str, *, proc: subprocess.Popen | None = None) -> dict:
        with self._state_lock:
            sid = self.session_id
            cfg_id = self._mode_config_id
        if cfg_id:
            return self._rpc(
                "session/set_config_option",
                {"sessionId": sid, "configId": cfg_id, "value": mode_id},
                timeout=15.0,
                proc=proc,
            )
        return self._rpc("session/set_mode", {"sessionId": sid, "modeId": mode_id}, timeout=15.0, proc=proc)

    def _apply_saved_prefs(self, *, proc: subprocess.Popen | None = None) -> None:
        with self._state_lock:
            sid = self.session_id
            if not sid:
                return
            wanted_model = self._saved_pref("model")
            model_ids = {m.get("modelId") for m in self.available_models}
            cur_model = self.current_model_id
            wanted_mode = self._saved_pref("mode")
            mode_ids = {m.get("id") for m in self.available_modes}
            cur_mode = self.current_mode_id

        if wanted_model and wanted_model in model_ids and wanted_model != cur_model:
            r = self._set_model_rpc(wanted_model, proc=proc)
            if "error" not in r:
                with self._state_lock:
                    if self.session_id == sid:
                        self.current_model_id = wanted_model

        if wanted_mode and wanted_mode in mode_ids and wanted_mode != cur_mode:
            r = self._set_mode_rpc(wanted_mode, proc=proc)
            if "error" not in r:
                with self._state_lock:
                    if self.session_id == sid:
                        self.current_mode_id = wanted_mode

    def _send_json(self, obj: dict, *, proc: subprocess.Popen | None = None) -> None:
        if proc is None:
            with self._state_lock:
                proc = self.proc
        if proc is None or proc.stdin is None:
            raise RuntimeError("ACP process is not running.")
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        with self._write_lock:
            proc.stdin.write(line)
            proc.stdin.flush()

    def _rpc(
        self,
        method: str,
        params: dict,
        timeout: float | None = 25.0,
        *,
        proc: subprocess.Popen | None = None,
    ) -> dict:
        ev = threading.Event()
        box: dict = {}
        with self._rpc_lock:
            req_id = self._next_id
            self._next_id += 1
            self._pending_rpc[req_id] = (ev, box)
        try:
            self._send_json({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}, proc=proc)
            if not ev.wait(timeout):
                raise TimeoutError(f"Timed out waiting for ACP agent ({method})")
            return box.get("msg") or {"error": {"message": "Empty response from ACP agent"}}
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
                with self._state_lock:
                    if self.proc is not proc:
                        break
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except Exception as e:
                    log_error(f"ACP invalid JSON: {e} (len={len(line)})")
                    continue
                if not isinstance(msg, dict):
                    log_error(f"ACP non-object JSON message ignored (type={type(msg).__name__})")
                    continue
                if "id" in msg and "method" not in msg:
                    msg_id = msg.get("id")
                    if not _is_valid_rpc_id(msg_id):
                        log_error(f"ACP invalid response id ignored (type={type(msg_id).__name__})")
                        continue
                    with self._rpc_lock:
                        waiter = self._pending_rpc.get(msg_id)
                        if waiter:
                            waiter[1]["msg"] = msg
                            ev = waiter[0]
                        else:
                            ev = None
                    if ev is not None:
                        ev.set()
                elif "method" in msg:
                    try:
                        self._handle_incoming(msg, proc)
                    except Exception as e:
                        log_error(f"ACP message handling error: {e}")
        except Exception as e:
            log_error(f"ACP reader error: {e}")
        finally:
            with self._state_lock:
                is_current = self.proc is proc
                if is_current:
                    self.proc = None
                    self.session_id = None
            if is_current:
                self._wake_all_pending("Connection to ACP agent closed.")
                self._clear_permissions()
                if not self._stopping:
                    log.warning("ACP agent exited unexpectedly (returncode=%s)", proc.poll())

    def _stderr_loop(self, proc: subprocess.Popen) -> None:
        assert proc.stderr is not None
        try:
            for raw in proc.stderr:
                line = raw.strip()
                if line:
                    log_error(f"ACP stderr: {_sanitize_stderr_line(line)}")
        except Exception:
            pass

    def _handle_incoming(self, msg: dict, proc: subprocess.Popen | None = None) -> None:
        method = msg.get("method")
        if not isinstance(method, str):
            return
        raw_params = msg.get("params")
        params = raw_params if isinstance(raw_params, dict) else {}

        if method == "session/request_permission":
            raw_id = msg.get("id")
            if not _is_valid_rpc_id(raw_id):
                log_error(f"ACP invalid permission id ignored (type={type(raw_id).__name__})")
                return
            tc = params.get("toolCall")
            if not isinstance(tc, dict):
                tc = {}
            name = str(tc.get("name") or "tool")
            title = str(tc.get("title") or "")
            raw_in = tc.get("rawInput") if tc.get("rawInput") is not None else tc.get("args")
            raw_opts = params.get("options")
            options = [o for o in raw_opts if isinstance(o, dict)] if isinstance(raw_opts, list) else []
            preview = _format_permission_preview(name, raw_in)
            with self._state_lock:
                self._open_permissions.add(raw_id)
            self.stream_end.emit()
            self.permission_request.emit(raw_id, name, title, preview, options)
            return

        if method != "session/update":
            if "id" in msg and _is_valid_rpc_id(msg.get("id")):
                try:
                    self._send_json(
                        {
                            "jsonrpc": "2.0",
                            "id": msg["id"],
                            "error": {"code": -32601, "message": f"Method not found: {method}"},
                        },
                        proc=proc,
                    )
                except Exception as e:
                    log_error(f"ACP unsupported method reply error ({method}): {e}")
            return

        upd = params.get("update")
        if not isinstance(upd, dict):
            return
        kind = upd.get("sessionUpdate", "")

        if kind == "agent_message_chunk":
            content = upd.get("content")
            raw_text = content.get("text", "") if isinstance(content, dict) else ""
            text = raw_text if isinstance(raw_text, str) else ""
            if text:
                with self._state_lock:
                    if self._running:
                        self._turn_text_chunks.append(text)
                self.stream_delta.emit(text)
        elif kind == "agent_thought_chunk":
            self.status_hint.emit("thinking…")
        elif kind == "user_message_chunk":
            content = upd.get("content")
            raw_text = content.get("text", "") if isinstance(content, dict) else ""
            text = strip_persona_prefix(raw_text) if isinstance(raw_text, str) else ""
            if text:
                self.stream_end.emit()
                self.user_replay.emit(text)
        elif kind in ("tool_call", "tool_call_update"):
            status = str(upd.get("status") or "")
            if status in ("pending", "in_progress"):
                self.stream_end.emit()
            tid = str(upd.get("toolCallId") or "")
            name = str(upd.get("name") or "tool")
            title = str(upd.get("title") or "")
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
            if isinstance(mode_id, str) and mode_id:
                with self._state_lock:
                    self.current_mode_id = mode_id
                self.ready.emit(*self._ready_snapshot())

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
            with self._session_op_lock:
                self._ensure_connected()
                with self._state_lock:
                    sid = self.session_id
                    persona_enabled = bool(self.cfg.get("persona_enabled", False))
                    persona_prompt = str(self.cfg.get("persona_prompt") or "")
            prompt: list[dict] = []
            if image_b64:
                prompt.append({"type": "image", "mimeType": "image/jpeg", "data": image_b64})
            wire_text = apply_persona_prefix(text, persona_enabled, persona_prompt)
            prompt.append({"type": "text", "text": wire_text})
            resp = self._rpc("session/prompt", {"sessionId": sid, "prompt": prompt}, timeout=None)
            self.stream_end.emit()
            if "error" in resp:
                msg = _rpc_error_message(resp, "Prompt execution failed")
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
            sid = self.session_id
            proc = self.proc
        for pid in pending:
            self.reply_permission(pid, None)
        if pending:
            self.permissions_cleared.emit()
        if sid and proc and proc.poll() is None:
            try:
                self._send_json(
                    {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": sid}},
                    proc=proc,
                )
            except Exception as e:
                log_error(f"cancel error: {e}")

    def set_model(self, model_id: str, label: str = "") -> None:
        with self._state_lock:
            if self._running:
                return
            gen = self._connect_gen

        def work():
            try:
                with self._session_op_lock:
                    if self._stop_event.is_set() or self._connect_gen != gen:
                        return
                    self._ensure_connected()
                    if self._stop_event.is_set() or self._connect_gen != gen:
                        return
                    with self._state_lock:
                        sid = self.session_id
                    r = self._set_model_rpc(model_id)
                    if self._stop_event.is_set() or self._connect_gen != gen:
                        return
                    if "error" in r:
                        self.error_message.emit(_rpc_error_message(r, "Failed to switch model"))
                        return
                    self._persist_pref("model", model_id)
                    with self._state_lock:
                        if self.session_id == sid:
                            self.current_model_id = model_id
                    self.ready.emit(*self._ready_snapshot())
                    self.info_message.emit(f"Model: {label or model_id}")
            except Exception as e:
                if not self._stop_event.is_set() and self._connect_gen == gen:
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
        with self._state_lock:
            if self._running:
                return
            gen = self._connect_gen

        def work():
            try:
                with self._session_op_lock:
                    if self._stop_event.is_set() or self._connect_gen != gen:
                        return
                    self._ensure_connected()
                    if self._stop_event.is_set() or self._connect_gen != gen:
                        return
                    with self._state_lock:
                        sid = self.session_id
                    r = self._set_mode_rpc(mode_id)
                    if self._stop_event.is_set() or self._connect_gen != gen:
                        return
                    if "error" in r:
                        self.error_message.emit(_rpc_error_message(r, "Failed to switch mode"))
                        return
                    self._persist_pref("mode", mode_id)
                    with self._state_lock:
                        if self.session_id == sid:
                            self.current_mode_id = mode_id
                    self.ready.emit(*self._ready_snapshot())
                    self.info_message.emit(f"Mode: {label or mode_id}")
            except Exception as e:
                if not self._stop_event.is_set() and self._connect_gen == gen:
                    self.error_message.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def switch_provider(self, provider_id: str) -> bool:
        with self._state_lock:
            if self._running:
                return False
            self.provider_id = provider_id
            self.cfg["provider"] = provider_id
            self._connect_gen += 1
            old_proc = self.proc
            self.proc = None
            self.session_id = None
            self.available_models = []
            self.available_modes = []
            self.current_model_id = self._saved_pref("model")
            self.current_mode_id = self._saved_pref("mode", "auto")
            self._model_config_id = None
            self._mode_config_id = None
            self.capabilities = {"images": True, "history": True}
            cur_model = self.current_model_id
            cur_mode = self.current_mode_id
            caps = dict(self.capabilities)
        update_config({"provider": provider_id})
        self._clear_permissions()
        self._wake_all_pending("Switching ACP provider.")
        if old_proc is not None:
            self._terminate_proc(target=old_proc)
        provider = self.active_provider()
        self.provider_changed.emit(provider.id, provider.name)
        self.capabilities_changed.emit(caps)
        self.ready.emit([], cur_model, [], cur_mode)
        self.connect_async()
        return True

    def set_cwd(self, path: str) -> bool:
        """Validate, persist, and switch the active project folder (opening a fresh session if connected)."""
        try:
            resolved = Path(path).expanduser().resolve()
        except OSError:
            return False
        if not resolved.is_dir():
            return False
        cwd_str = str(resolved)
        with self._state_lock:
            if self._running:
                return False
            changed = cwd_str != str(self.cfg.get("cwd") or "")
            self.cfg["cwd"] = cwd_str
            raw_recent = self.cfg.get("recent_cwds")
            recent: list[str] = [cwd_str]
            if isinstance(raw_recent, list):
                for entry in raw_recent:
                    if not isinstance(entry, str) or entry == cwd_str or entry in recent:
                        continue
                    try:
                        if Path(entry).is_dir():
                            recent.append(entry)
                    except OSError:
                        continue
                    if len(recent) >= 6:
                        break
            self.cfg["recent_cwds"] = recent
            connected = self.proc is not None and self.proc.poll() is None and bool(self.session_id)
        update_config({"cwd": cwd_str, "recent_cwds": recent})
        self.cwd_changed.emit(cwd_str)
        if changed:
            self.info_message.emit(f"Folder: {cwd_str}")
            if connected:
                self.new_session(announce=False)
        return True

    def new_session(self, *, announce: bool = True) -> None:
        with self._state_lock:
            if self._running:
                return
            gen = self._connect_gen
            self._session_op_gen += 1
            op_gen = self._session_op_gen
        self._clear_permissions()

        def work():
            try:
                with self._session_op_lock:
                    if self._stop_event.is_set() or self._connect_gen != gen or self._session_op_gen != op_gen:
                        return
                    self._ensure_connected()
                    if self._stop_event.is_set() or self._connect_gen != gen or self._session_op_gen != op_gen:
                        return
                    with self._state_lock:
                        cwd = self.cfg.get("cwd") or str(Path.home())
                    r = self._rpc("session/new", {"cwd": cwd, "mcpServers": []}, timeout=25.0)
                    if self._stop_event.is_set() or self._connect_gen != gen or self._session_op_gen != op_gen:
                        return
                    if "error" in r:
                        self.error_message.emit(_rpc_error_message(r, "Failed to create chat"))
                        return
                    self._apply_session_meta(r.get("result") or {})
                    self._apply_saved_prefs()
                    if self._stop_event.is_set() or self._connect_gen != gen or self._session_op_gen != op_gen:
                        return
                    self.ready.emit(*self._ready_snapshot())
                    if announce:
                        self.info_message.emit("New chat.")
            except Exception as e:
                if not self._stop_event.is_set() and self._connect_gen == gen and self._session_op_gen == op_gen:
                    self.error_message.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def list_sessions(self) -> None:
        with self._state_lock:
            gen = self._connect_gen

        def work():
            try:
                self._ensure_connected()
                if self._stop_event.is_set() or self._connect_gen != gen:
                    return
                r = self._rpc("session/list", {}, timeout=15.0)
                if self._stop_event.is_set() or self._connect_gen != gen:
                    return
                if "error" in r:
                    self.error_message.emit(_rpc_error_message(r, "Failed to load history"))
                    self.sessions_failed.emit()
                    return
                res = r.get("result")
                raw_sessions = res.get("sessions") if isinstance(res, dict) else None
                sessions = [s for s in raw_sessions if isinstance(s, dict)] if isinstance(raw_sessions, list) else []
                self.sessions_loaded.emit(sessions[:15])
            except Exception as e:
                if not self._stop_event.is_set() and self._connect_gen == gen:
                    self.error_message.emit(str(e))
                    self.sessions_failed.emit()

        threading.Thread(target=work, daemon=True).start()

    def load_session(self, session_id: str, cwd: str) -> None:
        with self._state_lock:
            if self._running:
                return
            gen = self._connect_gen
            self._session_op_gen += 1
            op_gen = self._session_op_gen
        self._clear_permissions()

        def work():
            try:
                with self._session_op_lock:
                    if self._stop_event.is_set() or self._connect_gen != gen or self._session_op_gen != op_gen:
                        return
                    self._ensure_connected()
                    if self._stop_event.is_set() or self._connect_gen != gen or self._session_op_gen != op_gen:
                        return
                    with self._state_lock:
                        default_cwd = self.cfg.get("cwd") or str(Path.home())
                    target_cwd = cwd if cwd and Path(cwd).is_dir() else default_cwd
                    r = self._rpc(
                        "session/load",
                        {"sessionId": session_id, "cwd": target_cwd, "mcpServers": []},
                        timeout=25.0,
                    )
                    if self._stop_event.is_set() or self._connect_gen != gen or self._session_op_gen != op_gen:
                        return
                    self.stream_end.emit()
                    if "error" in r:
                        self.error_message.emit(_rpc_error_message(r, "Failed to open chat"))
                        return
                    self._apply_session_meta(r.get("result") or {})
                    self.ready.emit(*self._ready_snapshot())
            except Exception as e:
                if not self._stop_event.is_set() and self._connect_gen == gen and self._session_op_gen == op_gen:
                    self.stream_end.emit()
                    self.error_message.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def _terminate_proc(self, target: subprocess.Popen | None = None) -> None:
        with self._state_lock:
            if target is None:
                proc = self.proc
                self.proc = None
                self.session_id = None
                wake = proc is not None
            else:
                proc = target
                if self.proc is target:
                    self.proc = None
                    self.session_id = None
                    wake = True
                else:
                    wake = False
        if wake:
            self._wake_all_pending("Connection to ACP agent closed.")
        if proc is not None and proc.poll() is None:
            try:
                log.info("Stopping ACP agent (pid=%s)", proc.pid)
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    log.warning("Force-killing ACP agent (pid=%s)", proc.pid)
                    proc.kill()
                    proc.wait(timeout=1)
                except Exception:
                    pass

    def shutdown(self) -> None:
        self._stopping = True
        self._stop_event.set()
        self.cancel()
        self._terminate_proc()

