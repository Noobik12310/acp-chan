"""Tests for AcpClient JSON-RPC protocol, concurrency, permissions, and history replay."""
from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

from agy_chan import config
from agy_chan.acp_client import AcpClient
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
                ("user_message_chunk", "First Q"),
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
    return AcpClient(cfg, agy_cmd=[sys.executable, "-u", str(script)])


def test_acp_connect_stream_and_history_replay_order(qapp, tmp_path: Path, monkeypatch):
    logged: list[str] = []
    monkeypatch.setattr("agy_chan.acp_client.log_error", logged.append)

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
