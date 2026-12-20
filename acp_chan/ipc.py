"""Single-instance lock and local IPC server/client (`--toggle`, `--show`, `--quit`)."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QLockFile, QTimer
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

from . import config

log = logging.getLogger(__name__)

VALID_COMMANDS = frozenset({"toggle", "show", "quit"})
_MAX_IPC_BYTES = 256
_READ_TIMEOUT_MS = 500


class InstanceLock:
    """Cross-platform single-instance lock backed by QLockFile."""

    def __init__(self, lock_path: Path | None = None):
        path = lock_path or config.LOCK_FILE
        if path.parent == config.CONFIG_DIR:
            config._ensure_private_dir(path.parent)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = QLockFile(str(path))
        self._lock.setStaleLockTime(0)

    def acquire(self, timeout_ms: int = 100) -> bool:
        return self._lock.tryLock(timeout_ms)

    def release(self) -> None:
        if self._lock.isLocked():
            self._lock.unlock()


def send_ipc(cmd: str, *, server_name: str | None = None, timeout_ms: int = 300) -> bool:
    name = server_name or config.SERVER_NAME
    s = QLocalSocket()
    s.connectToServer(name)
    if not s.waitForConnected(timeout_ms):
        return False
    payload = (cmd.strip() + "\n").encode("utf-8")
    s.write(payload)
    s.flush()
    s.waitForBytesWritten(timeout_ms)
    s.disconnectFromServer()
    if s.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        s.waitForDisconnected(100)
    s.close()
    return True


class IpcServer:
    """Listens on QLocalServer (user-only) and dispatches CLI commands asynchronously."""

    def __init__(self, on_command: Callable[[str], None], *, server_name: str | None = None):
        self._on_command = on_command
        self._server_name = server_name or config.SERVER_NAME
        self.server = QLocalServer()
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        QLocalServer.removeServer(self._server_name)
        if not self.server.listen(self._server_name):
            log.warning("IPC listen failed on %s: %s", self._server_name, self.server.errorString())
        self.server.newConnection.connect(self._on_connection)

    def close(self) -> None:
        if self.server.isListening():
            self.server.close()

    def _on_connection(self) -> None:
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            if sock is None:
                return
            self._attach_socket(sock)

    def _attach_socket(self, sock: QLocalSocket) -> None:
        buf = bytearray()
        done = False

        timer = QTimer(sock)
        timer.setSingleShot(True)

        def finish() -> None:
            nonlocal done
            if done:
                return
            done = True
            timer.stop()
            if sock.bytesAvailable() > 0 and len(buf) < _MAX_IPC_BYTES:
                buf.extend(bytes(sock.read(_MAX_IPC_BYTES - len(buf))))
            raw = bytes(buf).decode("utf-8", errors="replace").strip()
            cmd = raw.splitlines()[0].strip() if raw else ""
            if sock.state() != QLocalSocket.LocalSocketState.UnconnectedState:
                sock.disconnectFromServer()
            sock.deleteLater()
            if cmd in VALID_COMMANDS:
                self._on_command(cmd)
            elif cmd:
                log.warning("Ignored unknown IPC command (len=%d)", len(cmd))

        def on_ready_read() -> None:
            if done:
                return
            remaining = _MAX_IPC_BYTES - len(buf)
            if remaining > 0:
                buf.extend(bytes(sock.read(remaining)))
            if b"\n" in buf or len(buf) >= _MAX_IPC_BYTES:
                finish()

        sock.readyRead.connect(on_ready_read)
        sock.disconnected.connect(finish)
        timer.timeout.connect(finish)
        timer.start(_READ_TIMEOUT_MS)

        if sock.bytesAvailable() > 0:
            on_ready_read()
        elif sock.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            finish()
