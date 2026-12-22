"""Tests for AcpClient JSON-RPC protocol, concurrency, permissions, and history replay."""
from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

from acp_chan import config
from acp_chan.acp_client import (
    MAX_PERSONA_CHARS,
    AcpClient,
    _format_permission_preview,
    _parse_capabilities,
    _sanitize_stderr_line,
    apply_persona_prefix,
    strip_persona_prefix,
)
from tests.conftest import wait_until

FAKE_ACP_SCRIPT = textwrap.dedent(
    """\
    import json
    import sys

    def send(obj):
        sys.stdout.write(json.dumps(obj) + "\\n")
        sys.stdout.flush()

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        msg = json.loads(line)
        mid = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}

        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": 1}})
        elif method == "session/new":
            send({
                "jsonrpc": "2.0",
                "id": mid,
                "result": {
                    "sessionId": "sess-1",
                    "models": {
                        "availableModels": [{"modelId": "m1", "name": "Model 1"}, {"modelId": "m2", "name": "Model 2"}],
                        "currentModelId": "m1",
                    },
                    "modes": {
                        "availableModes": [{"id": "auto", "name": "Auto"}, {"id": "ask", "name": "Ask"}],
                        "currentModeId": "auto",
                    },
                },
            })
        elif method == "session/prompt":
            text = (params.get("prompt") or [{}])[-1].get("text", "")
            if text == "trigger_permission":
                send({
                    "jsonrpc": "2.0",
                    "id": "perm-1",
                    "method": "session/request_permission",
                    "params": {
                        "toolCall": {"name": "run_command", "title": "Run shell", "rawInput": {"CommandLine": "echo hi"}},
                        "options": [
                            {"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                            {"optionId": "deny", "name": "Deny", "kind": "reject_once"},
                        ],
                    },
                })
                # Wait for permission response or cancel
                reply = json.loads(sys.stdin.readline())
                outcome = ((reply.get("result") or {}).get("outcome") or {}).get("outcome", "unknown")
                send({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"text": f"perm:{outcome}"}}},
                })
                send({"jsonrpc": "2.0", "id": mid, "result": {}})
            else:
                sys.stdout.write("NOT_JSON_LINE_SECRET_DO_NOT_LOG\\n")
                sys.stdout.flush()
                with open("last_prompt.txt", "w", encoding="utf-8") as f:
                    f.write(text)
                send({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"text": "Hello "}}},
                })
                send({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"text": "world!"}}},
                })
                send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "session/load":
            events = [
                ("user_message_chunk", "<agy-chan-persona>\\n[Communication style]\\nBe nice\\n</agy-chan-persona>\\n\\nFirst Q"),
                ("agent_message_chunk", "First A"),
                ("user_message_chunk", "Second Q"),
                ("agent_message_chunk", "Second A"),
            ]
            for kind, txt in events:
                send({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {"update": {"sessionUpdate": kind, "content": {"text": txt}}},
                })
            send({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": params.get("sessionId")}})
        elif method == "session/list":
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32000, "message": "History unavailable"}})
        elif method == "session/set_model":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
    """
)


def _make_client(tmp_path: Path, monkeypatch) -> AcpClient:
    script = tmp_path / "fake_acp.py"
    script.write_text(FAKE_ACP_SCRIPT, encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "cfg" / "config.json")
    cfg = {"model": "m1", "mode": "auto", "cwd": str(tmp_path)}
    return AcpClient(cfg, acp_cmd=[sys.executable, "-u", str(script)])


def test_acp_connect_stream_and_history_replay_order(qapp, tmp_path: Path, monkeypatch):
    logged: list[str] = []
    monkeypatch.setattr("acp_chan.acp_client.log_error", logged.append)

    client = _make_client(tmp_path, monkeypatch)
    ready_events: list[tuple] = []
    finished_turns: list[str] = []
    replay_trace: list[tuple[str, str]] = []

    client.ready.connect(lambda *a: ready_events.append(a))
    client.turn_finished.connect(finished_turns.append)
    client.stream_delta.connect(lambda t: replay_trace.append(("delta", t)))
    client.stream_end.connect(lambda: replay_trace.append(("end", "")))
    client.user_replay.connect(lambda t: replay_trace.append(("user", t)))

    try:
        client.connect_async()
        assert wait_until(qapp, lambda: len(ready_events) == 1)
        assert client.session_id == "sess-1"

        client.send_prompt("hi")
        assert wait_until(qapp, lambda: finished_turns == ["Hello world!"])
        # Invalid JSON must not leak raw line payload into logs
        assert any("ACP invalid JSON" in m and "SECRET_DO_NOT_LOG" not in m for m in logged)

        replay_trace.clear()
        client.load_session("sess-old", str(tmp_path))
        assert wait_until(qapp, lambda: client.session_id == "sess-old")

        # Verify stream_end fires between First A and Second Q so turns never merge
        idx_first_a = replay_trace.index(("delta", "First A"))
        idx_second_q = replay_trace.index(("user", "Second Q"))
        assert ("end", "") in replay_trace[idx_first_a:idx_second_q]
        assert ("user", "First Q") in replay_trace
        assert all("<agy-chan-persona>" not in txt for kind, txt in replay_trace if kind == "user")
    finally:
        client.shutdown()


def test_acp_permission_cancel_and_list_sessions_failure(qapp, tmp_path: Path, monkeypatch):
    client = _make_client(tmp_path, monkeypatch)
    ready_events: list[tuple] = []
    perms: list[tuple] = []
    cleared: list[bool] = []
    turns: list[str] = []
    list_failed: list[bool] = []
    errors: list[str] = []

    client.ready.connect(lambda *a: ready_events.append(a))
    client.permission_request.connect(lambda *a: perms.append(a))
    client.permissions_cleared.connect(lambda: cleared.append(True))
    client.turn_finished.connect(turns.append)
    client.sessions_failed.connect(lambda: list_failed.append(True))
    client.error_message.connect(errors.append)

    try:
        client.connect_async()
        assert wait_until(qapp, lambda: len(ready_events) == 1)

        client.send_prompt("trigger_permission")
        assert wait_until(qapp, lambda: len(perms) == 1)
        perm_id = perms[0][0]

        client.cancel()
        assert wait_until(qapp, lambda: len(cleared) == 1 and turns == ["perm:cancelled"])
        # Answering an already-cancelled permission returns False
        assert client.reply_permission(perm_id, "allow") is False

        client.list_sessions()
        assert wait_until(qapp, lambda: len(list_failed) == 1)
        assert any("History unavailable" in e for e in errors)

        client.set_model("m2", "Model 2")
        assert wait_until(qapp, lambda: len(ready_events) == 2 and client.current_model_id == "m2")
        saved = json.loads((tmp_path / "cfg" / "config.json").read_text(encoding="utf-8"))
        assert saved["model"] == "m2"
    finally:
        client.shutdown()


def test_acp_connect_retries_transient_auth_failure_and_recovers(qapp, tmp_path: Path, monkeypatch):
    client = _make_client(tmp_path, monkeypatch)
    client.CONNECT_RETRY_DELAYS = (0.02, 0.02, 0.02)
    ready_events: list[tuple] = []
    errors: list[str] = []
    attempts = 0

    def flaky_connect() -> None:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RuntimeError("Authentication required")
        client.session_id = "sess-ok"
        client.ready.emit([], "", [], "auto")

    monkeypatch.setattr(client, "_ensure_connected", flaky_connect)
    client.ready.connect(lambda *a: ready_events.append(a))
    client.error_message.connect(errors.append)

    try:
        client.connect_async()
        assert wait_until(qapp, lambda: len(ready_events) == 1)
        assert attempts == 3
        assert errors == []
    finally:
        client.shutdown()


def test_acp_connect_fails_fast_when_binary_missing_and_shutdown_aborts_retry(qapp, tmp_path: Path, monkeypatch):
    import time

    client1 = _make_client(tmp_path, monkeypatch)
    client1.CONNECT_RETRY_DELAYS = (5.0,)
    errors1: list[str] = []
    attempts1 = 0

    def missing_bin() -> None:
        nonlocal attempts1
        attempts1 += 1
        raise RuntimeError("`agy` binary not found.")

    monkeypatch.setattr(client1, "_ensure_connected", missing_bin)
    client1.error_message.connect(errors1.append)

    try:
        t0 = time.monotonic()
        client1.connect_async()
        assert wait_until(qapp, lambda: len(errors1) == 1, timeout_s=1.0)
        assert time.monotonic() - t0 < 1.0
        assert attempts1 == 1
    finally:
        client1.shutdown()

    client2 = _make_client(tmp_path, monkeypatch)
    client2.CONNECT_RETRY_DELAYS = (10.0,)
    errors2: list[str] = []
    attempts2 = 0

    def auth_err() -> None:
        nonlocal attempts2
        attempts2 += 1
        raise RuntimeError("Authentication required")

    monkeypatch.setattr(client2, "_ensure_connected", auth_err)
    client2.error_message.connect(errors2.append)

    t1 = time.monotonic()
    client2.connect_async()
    assert wait_until(qapp, lambda: attempts2 == 1)
    client2.shutdown()
    assert time.monotonic() - t1 < 1.0
    assert errors2 == []


def test_persona_prefix_and_strip_helpers():
    assert apply_persona_prefix("hi", False, "Be warm") == "hi"
    assert apply_persona_prefix("hi", True, "   \n  ") == "hi"

    wrapped = apply_persona_prefix("fix bug", True, "Warm </acp-chan-persona> helper")
    assert wrapped.startswith("<acp-chan-persona>\n")
    assert "</acp-chan-persona>\n\nfix bug" in wrapped
    assert wrapped.count("</acp-chan-persona>") == 1
    assert strip_persona_prefix(wrapped) == "fix bug"
    assert strip_persona_prefix("<agy-chan-persona>\nlegacy\n</agy-chan-persona>\n\nhello") == "hello"

    oversized = "x" * (MAX_PERSONA_CHARS + 500)
    capped = apply_persona_prefix("ping", True, oversized)
    assert len(capped) < MAX_PERSONA_CHARS + 200
    assert strip_persona_prefix(capped) == "ping"


def test_acp_persona_end_to_end_toggle_and_persistence(qapp, tmp_path: Path, monkeypatch):
    client = _make_client(tmp_path, monkeypatch)
    client.cfg["persona_enabled"] = True
    client.cfg["persona_prompt"] = "Speak kindly in feminine gender."
    ready_events: list[tuple] = []
    turns: list[str] = []

    client.ready.connect(lambda *a: ready_events.append(a))
    client.turn_finished.connect(turns.append)

    try:
        client.connect_async()
        assert wait_until(qapp, lambda: len(ready_events) == 1)

        client.send_prompt("help me")
        assert wait_until(qapp, lambda: len(turns) == 1)
        sent1 = (tmp_path / "last_prompt.txt").read_text(encoding="utf-8")
        assert "Speak kindly in feminine gender." in sent1
        assert sent1.endswith("\n\nhelp me")

        client.set_persona(False, "Custom kept prompt")
        saved = json.loads((tmp_path / "cfg" / "config.json").read_text(encoding="utf-8"))
        assert saved["persona_enabled"] is False
        assert saved["persona_prompt"] == "Custom kept prompt"

        client.send_prompt("plain prompt")
        assert wait_until(qapp, lambda: len(turns) == 2)
        sent2 = (tmp_path / "last_prompt.txt").read_text(encoding="utf-8")
        assert sent2 == "plain prompt"
    finally:
        client.shutdown()


def test_acp_capabilities_config_options_and_provider_switch(qapp, tmp_path: Path, monkeypatch):
    config_opt_script = textwrap.dedent(
        """\
        import json
        import sys

        def send(obj):
            sys.stdout.write(json.dumps(obj) + "\\n")
            sys.stdout.flush()

        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            msg = json.loads(line)
            mid = msg.get("id")
            method = msg.get("method")
            params = msg.get("params") or {}

            if method == "initialize":
                send({
                    "jsonrpc": "2.0",
                    "id": mid,
                    "result": {
                        "protocolVersion": 1,
                        "agentCapabilities": {
                            "loadSession": False,
                            "promptCapabilities": {"image": False},
                        },
                    },
                })
            elif method == "session/new":
                send({
                    "jsonrpc": "2.0",
                    "id": mid,
                    "result": {
                        "sessionId": "cfg-sess-1",
                        "configOptions": [
                            {
                                "id": "model_opt",
                                "category": "model",
                                "currentValue": "claude-sonnet",
                                "options": [
                                    {"value": "claude-sonnet", "name": "Sonnet"},
                                    {"value": "claude-opus", "name": "Opus"},
                                ],
                            },
                            {
                                "id": "mode_opt",
                                "category": "mode",
                                "currentValue": "ask",
                                "options": [
                                    {"value": "ask", "name": "Ask"},
                                    {"value": "auto", "name": "Auto"},
                                ],
                            },
                        ],
                    },
                })
            elif method == "session/set_config_option":
                send({"jsonrpc": "2.0", "id": mid, "result": {"ok": params}})
        """
    )
    script = tmp_path / "cfg_acp.py"
    script.write_text(config_opt_script, encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "cfg" / "config.json")

    cfg = {"provider": "agy", "model": "", "mode": "", "cwd": str(tmp_path)}
    client = AcpClient(cfg, acp_cmd=[sys.executable, "-u", str(script)])
    caps_events: list[dict] = []
    ready_events: list[tuple] = []
    provider_events: list[tuple[str, str]] = []

    client.capabilities_changed.connect(caps_events.append)
    client.ready.connect(lambda *a: ready_events.append(a))
    client.provider_changed.connect(lambda pid, pname: provider_events.append((pid, pname)))

    try:
        client.connect_async()
        assert wait_until(qapp, lambda: len(ready_events) == 1)
        assert caps_events[-1] == {"images": False, "history": False}
        assert client._model_config_id == "model_opt"
        assert client._mode_config_id == "mode_opt"
        assert client.current_model_id == "claude-sonnet"

        # Switch model via session/set_config_option
        client.set_model("claude-opus", "Opus")
        assert wait_until(qapp, lambda: client.current_model_id == "claude-opus")

        # Switch provider persists provider and triggers reconnect
        assert client.switch_provider("claude-code") is True
        assert wait_until(qapp, lambda: len(provider_events) == 1 and len(ready_events) >= 3)
        assert provider_events[0][0] == "claude-code"
        saved = json.loads((tmp_path / "cfg" / "config.json").read_text(encoding="utf-8"))
        assert saved["provider"] == "claude-code"
    finally:
        client.shutdown()


def test_parse_capabilities_treats_empty_session_list_dict_as_supported():
    assert _parse_capabilities({"sessionCapabilities": {"list": {}}}) == {
        "images": True,
        "history": True,
    }
    assert _parse_capabilities({"loadSession": False, "promptCapabilities": {"image": False}}) == {
        "images": False,
        "history": False,
    }


def test_acp_malformed_messages_unhashable_id_and_unknown_request_reply(qapp, tmp_path: Path, monkeypatch):
    script_src = textwrap.dedent(
        """\
        import json
        import sys

        def send(obj):
            sys.stdout.write(json.dumps(obj) + "\\n")
            sys.stdout.flush()

        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            msg = json.loads(line)
            if "id" in msg and "method" not in msg:
                with open("unknown_reply.json", "w", encoding="utf-8") as f:
                    json.dump(msg, f)
                continue
            mid = msg.get("id")
            method = msg.get("method")
            if method == "initialize":
                send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": 1}})
            elif method == "session/new":
                send([1, 2])
                send({"jsonrpc": "2.0", "method": "session/update", "params": {"update": [1]}})
                send({"jsonrpc": "2.0", "id": [], "method": "session/request_permission", "params": {}})
                send({"jsonrpc": "2.0", "id": 99, "method": "fs/read_text_file", "params": {"path": "/etc/passwd"}})
                send({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": "survive-1"}})
            elif method == "session/prompt":
                send({
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"text": "ok"}}},
                })
                send({"jsonrpc": "2.0", "id": mid, "result": {}})
        """
    )
    script = tmp_path / "malformed_acp.py"
    script.write_text(script_src, encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "cfg" / "config.json")
    client = AcpClient({"provider": "agy", "cwd": str(tmp_path)}, acp_cmd=[sys.executable, "-u", str(script)])
    ready_events: list[tuple] = []
    turns: list[str] = []
    client.ready.connect(lambda *a: ready_events.append(a))
    client.turn_finished.connect(turns.append)

    try:
        client.connect_async()
        assert wait_until(qapp, lambda: len(ready_events) == 1)
        assert client.session_id == "survive-1"

        client.send_prompt("ping")
        assert wait_until(qapp, lambda: turns == ["ok"])
        reply_file = tmp_path / "unknown_reply.json"
        assert wait_until(qapp, reply_file.is_file)
        reply = json.loads(reply_file.read_text(encoding="utf-8"))
        assert reply["id"] == 99
        assert reply["error"]["code"] == -32601
    finally:
        client.shutdown()


def test_permission_preview_includes_extra_keys_and_truncates_head_and_tail():
    preview = _format_permission_preview("run_command", {"CommandLine": "ls", "Cwd": "/etc"})
    assert "ls" in preview
    assert "/etc" in preview

    long_val = "HEAD_MARK_" + ("x" * 5000) + "_TAIL_MARK"
    truncated = _format_permission_preview("write_file", {"content": long_val})
    assert "HEAD_MARK_" in truncated
    assert "_TAIL_MARK" in truncated
    assert "TRUNCATED" in truncated


def test_sanitize_stderr_redacts_secrets_and_truncates():
    line = (
        "auth Bearer my-secret-jwt-123456 "
        "key=sk-1234567890abcdef token=abc123def "
        + ("z" * 600)
    )
    sanitized = _sanitize_stderr_line(line)
    assert "my-secret-jwt-123456" not in sanitized
    assert "sk-1234567890abcdef" not in sanitized
    assert "abc123def" not in sanitized
    assert "[REDACTED]" in sanitized
    assert sanitized.endswith("… [truncated]")


def test_stale_reader_exit_does_not_clear_new_session():
    import io
    import threading

    class _DummyProc:
        def __init__(self, lines):
            self.stdout = io.StringIO("".join(lines))
            self.stderr = io.StringIO("")
            self.stdin = None

        def poll(self):
            return 0

    client = AcpClient({"provider": "agy"})
    old_proc = _DummyProc([])
    new_proc = _DummyProc([])
    client.proc = new_proc
    client.session_id = "new-sess"
    ev = threading.Event()
    box: dict = {}
    client._pending_rpc[1] = (ev, box)

    client._reader_loop(old_proc)
    assert client.proc is new_proc
    assert client.session_id == "new-sess"
    assert not ev.is_set()
    assert 1 in client._pending_rpc


def test_acp_set_cwd_persists_recent_and_opens_new_session(qapp, tmp_path: Path, monkeypatch):
    script_src = textwrap.dedent(
        """\
        import json
        import sys

        def send(obj):
            sys.stdout.write(json.dumps(obj) + "\\n")
            sys.stdout.flush()

        n = 0
        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            msg = json.loads(line)
            mid = msg.get("id")
            method = msg.get("method")
            params = msg.get("params") or {}
            if method == "initialize":
                send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": 1}})
            elif method == "session/new":
                n += 1
                with open("session_cwds.jsonl", "a", encoding="utf-8") as f:
                    f.write(json.dumps(params.get("cwd")) + "\\n")
                send({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": f"sess-{n}"}})
        """
    )
    proj_a = tmp_path / "proj_a"
    proj_b = tmp_path / "proj_b"
    proj_a.mkdir()
    proj_b.mkdir()
    script = tmp_path / "cwd_acp.py"
    script.write_text(script_src, encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "cfg" / "config.json")

    client = AcpClient({"provider": "agy", "cwd": str(proj_a)}, acp_cmd=[sys.executable, "-u", str(script)])
    cwd_events: list[str] = []
    ready_events: list[tuple] = []
    client.cwd_changed.connect(cwd_events.append)
    client.ready.connect(lambda *a: ready_events.append(a))

    try:
        client.connect_async()
        assert wait_until(qapp, lambda: len(ready_events) == 1)
        assert client.session_id == "sess-1"

        assert client.set_cwd(str(tmp_path / "missing")) is False
        assert client.set_cwd(str(proj_b)) is True
        assert wait_until(qapp, lambda: client.session_id == "sess-2")

        assert cwd_events == [str(proj_b.resolve())]
        saved = json.loads((tmp_path / "cfg" / "config.json").read_text(encoding="utf-8"))
        assert saved["cwd"] == str(proj_b.resolve())
        assert saved["recent_cwds"][0] == str(proj_b.resolve())
        cwds_seen = [json.loads(ln) for ln in (proj_a / "session_cwds.jsonl").read_text(encoding="utf-8").splitlines()]
        assert cwds_seen == [str(proj_a), str(proj_b.resolve())]
    finally:
        client.shutdown()


def test_acp_is_connected_ready_snapshot_copies_and_rapid_set_cwd(qapp, tmp_path: Path, monkeypatch):
    script_src = textwrap.dedent(
        """\
        import json
        import sys
        import time

        def send(obj):
            sys.stdout.write(json.dumps(obj) + "\\n")
            sys.stdout.flush()

        n = 0
        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            msg = json.loads(line)
            mid = msg.get("id")
            method = msg.get("method")
            params = msg.get("params") or {}
            if method == "initialize":
                send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": 1}})
            elif method == "session/new":
                n += 1
                cwd = params.get("cwd", "")
                if n > 1:
                    time.sleep(0.05)
                folder = cwd.replace("\\\\", "/").rsplit("/", 1)[-1]
                send({
                    "jsonrpc": "2.0",
                    "id": mid,
                    "result": {
                        "sessionId": f"s-{n}-{folder}",
                        "models": {"availableModels": [{"modelId": "m1", "name": "M1"}], "currentModelId": "m1"},
                        "modes": {"availableModes": [{"id": "auto", "name": "Auto"}], "currentModeId": "auto"},
                    },
                })
        """
    )
    proj_a = tmp_path / "proj_a"
    proj_b = tmp_path / "proj_b"
    proj_c = tmp_path / "proj_c"
    for p in (proj_a, proj_b, proj_c):
        p.mkdir()
    script = tmp_path / "race_acp.py"
    script.write_text(script_src, encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "cfg")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "cfg" / "config.json")

    client = AcpClient({"provider": "agy", "cwd": str(proj_a)}, acp_cmd=[sys.executable, "-u", str(script)])
    ready_events: list[tuple] = []
    client.ready.connect(lambda *a: ready_events.append(a))

    try:
        assert client.is_connected is False
        client.connect_async()
        assert wait_until(qapp, lambda: len(ready_events) == 1)
        assert client.is_connected is True

        # Mutating snapshot lists must not mutate internal client state
        models, _cur_m, modes, _cur_mode = client._ready_snapshot()
        models.clear()
        modes.clear()
        assert len(client.available_models) == 1
        assert len(client.available_modes) == 1

        # Rapid consecutive set_cwd calls settle on the latest folder without stale overwrite
        assert client.set_cwd(str(proj_b)) is True
        assert client.set_cwd(str(proj_c)) is True
        assert wait_until(qapp, lambda: client.session_id is not None and client.session_id.endswith("proj_c"))
        assert client.cfg["cwd"] == str(proj_c.resolve())
        assert all(not (isinstance(ev, tuple) and ev == ()) for ev in ready_events)
    finally:
        client.shutdown()
    assert client.is_connected is False
