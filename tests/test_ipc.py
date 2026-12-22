"""Tests for hardened single-instance lock and local IPC server."""
from __future__ import annotations

import threading
import uuid
from pathlib import Path

from PyQt6.QtNetwork import QLocalServer, QLocalSocket

from acp_chan.ipc import InstanceLock, IpcServer, send_ipc
from tests.conftest import wait_until


def _unique_server() -> str:
    return f"acp-chan-test-{uuid.uuid4().hex[:12]}"


def _send_ipc_threaded(qapp, cmd: str, server_name: str) -> bool:
    result: list[bool] = []
    t = threading.Thread(target=lambda: result.append(send_ipc(cmd, server_name=server_name)))
    t.start()
    assert wait_until(qapp, lambda: not t.is_alive())
    t.join(timeout=1.0)
    return bool(result and result[0])


def _send_raw_threaded(qapp, payload: bytes, server_name: str) -> bool:
    result: list[bool] = []

    def worker() -> None:
        s = QLocalSocket()
        s.connectToServer(server_name)
        if not s.waitForConnected(500):
            result.append(False)
            return
        s.write(payload)
        s.flush()
        s.waitForBytesWritten(500)
        s.disconnectFromServer()
        if s.state() != QLocalSocket.LocalSocketState.UnconnectedState:
            s.waitForDisconnected(100)
        s.close()
        result.append(True)

    t = threading.Thread(target=worker)
    t.start()
    assert wait_until(qapp, lambda: not t.is_alive())
    t.join(timeout=1.0)
    return bool(result and result[0])


def test_ipc_server_user_access_and_commands(qapp):
    name = _unique_server()
    received: list[str] = []
    srv = IpcServer(received.append, server_name=name)
    try:
        assert srv.server.socketOptions() & QLocalServer.SocketOption.UserAccessOption
        assert _send_ipc_threaded(qapp, "toggle", name)
        assert wait_until(qapp, lambda: received == ["toggle"])

        assert _send_ipc_threaded(qapp, "show", name)
        assert wait_until(qapp, lambda: received == ["toggle", "show"])
    finally:
        srv.close()
        QLocalServer.removeServer(name)


def test_ipc_server_handles_legacy_without_newline_and_bad_bytes(qapp):
    name = _unique_server()
    received: list[str] = []
    srv = IpcServer(received.append, server_name=name)
    try:
        # Invalid UTF-8 and unknown command should be safely ignored
        assert _send_raw_threaded(qapp, b"\xff\xfe\xfd;rm -rf /\n", name)

        # Oversized junk payload
        assert _send_raw_threaded(qapp, b"x" * 2048, name)

        # Legacy client sending valid command without newline
        assert _send_raw_threaded(qapp, b"quit", name)

        assert wait_until(qapp, lambda: received == ["quit"])
    finally:
        srv.close()
        QLocalServer.removeServer(name)


def test_instance_lock_prevents_duplicates(tmp_path: Path):
    lock_file = tmp_path / "instance.lock"
    first = InstanceLock(lock_file)
    second = InstanceLock(lock_file)

    assert first.acquire(timeout_ms=50)
    assert not second.acquire(timeout_ms=50)

    first.release()
    assert second.acquire(timeout_ms=50)
    second.release()
