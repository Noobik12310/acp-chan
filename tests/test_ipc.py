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
        s_bad = QLocalSocket()
        s_bad.connectToServer(name)
        assert s_bad.waitForConnected(500)
        s_bad.write(b"\xff\xfe\xfd;rm -rf /\n")
        s_bad.flush()
        s_bad.waitForBytesWritten(500)
        s_bad.disconnectFromServer()
        s_bad.close()

        # Oversized junk payload
        s_big = QLocalSocket()
        s_big.connectToServer(name)
        assert s_big.waitForConnected(500)
        s_big.write(b"x" * 2048)
        s_big.flush()
        s_big.waitForBytesWritten(500)
        s_big.disconnectFromServer()
        s_big.close()

        # Legacy client sending valid command without newline
        s_legacy = QLocalSocket()
        s_legacy.connectToServer(name)
        assert s_legacy.waitForConnected(500)
        s_legacy.write(b"quit")
        s_legacy.flush()
        s_legacy.waitForBytesWritten(500)
        s_legacy.disconnectFromServer()
        s_legacy.close()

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
