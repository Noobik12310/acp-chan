"""Single-instance local IPC server and client (`--toggle`, `--show`, `--quit`)."""
from __future__ import annotations

from typing import Callable

from PyQt6.QtNetwork import QLocalServer, QLocalSocket

from .config import SERVER_NAME


def send_ipc(cmd: str) -> bool:
    s = QLocalSocket()
    s.connectToServer(SERVER_NAME)
    if not s.waitForConnected(300):
        return False
    s.write(cmd.encode())
    s.flush()
    s.waitForBytesWritten(300)
    s.disconnectFromServer()
    return True


class IpcServer:
    """Listens on QLocalServer and dispatches CLI commands to the running instance."""

    def __init__(self, on_command: Callable[[str], None]):
        self._on_command = on_command
        self.server = QLocalServer()
        QLocalServer.removeServer(SERVER_NAME)
        self.server.listen(SERVER_NAME)
        self.server.newConnection.connect(self._on_connection)

    def _on_connection(self) -> None:
        sock = self.server.nextPendingConnection()
        if sock is None:
            return
        sock.waitForReadyRead(500)
        cmd = bytes(sock.readAll()).decode().strip()
        sock.disconnectFromServer()
        if cmd:
            self._on_command(cmd)
