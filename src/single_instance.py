"""Single-instance guard for AiGUi: one running app per user and data directory.

The primary instance holds a QLockFile (atomic, removes stale locks of dead processes) and
listens on a QLocalServer. A second launch connects to that server, sends "activate\\n" so the
primary shows and raises its window, and exits before creating any window or tray icon.

The lock and socket names include the user id and a hash of the resolved data directory, so
launches from the menu, taskbar, shortcuts or a terminal share one instance, while tests that
use a temporary AIGUI_HOME stay isolated from the desktop app and from each other.
"""
import hashlib
import os
import time
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

ACTIVATE = b"activate\n"


def instance_name(data_dir, uid=None):
    uid = os.getuid() if uid is None else uid
    try:
        resolved = str(Path(data_dir).expanduser().resolve())
    except OSError:
        resolved = str(data_dir)
    digest = hashlib.sha256(resolved.encode("utf-8")).hexdigest()[:12]
    return f"aigui-{uid}-{digest}"


class SingleInstance(QObject):
    activated = Signal()

    def __init__(self, data_dir, parent=None, connect_timeout_ms=3000):
        super().__init__(parent)
        self.data_dir = Path(data_dir)
        self.name = instance_name(self.data_dir)
        self.connect_timeout_ms = connect_timeout_ms
        self._lock = None
        self._server = None
        self._clients = []
        self.notified_primary = False

    @property
    def lock_path(self):
        return self.data_dir / f"{self.name}.lock"

    def _try_lock(self):
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        lock = QLockFile(str(self.lock_path))
        lock.setStaleLockTime(0)  # a lock whose process is gone is stale immediately
        if lock.tryLock(100):
            self._lock = lock
            return True
        return False

    def _notify_primary(self):
        """Send activate to the running primary. Returns True if it was delivered."""
        deadline = time.monotonic() + self.connect_timeout_ms / 1000.0
        while True:
            sock = QLocalSocket()
            sock.connectToServer(self.name)
            if sock.waitForConnected(300):
                sock.write(ACTIVATE)
                sock.flush()
                sock.waitForBytesWritten(1000)
                sock.disconnectFromServer()
                if sock.state() != QLocalSocket.LocalSocketState.UnconnectedState:
                    sock.waitForDisconnected(1000)
                return True
            sock.abort()
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)

    def acquire(self):
        """Return True if this process is the primary instance, False if another one is running."""
        if self._try_lock():
            self._listen()
            return True
        if self._notify_primary():
            self.notified_primary = True
            return False
        # The lock is held but nobody answers: the primary may still be starting, or it died
        # without releasing. Try the lock again (stale locks are removed), else give up quietly.
        if self._try_lock():
            self._listen()
            return True
        self.notified_primary = self._notify_primary()
        return False

    def _listen(self):
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(self.name):
            # Leftover socket from a crashed instance: we hold the lock, so nobody is listening.
            QLocalServer.removeServer(self.name)
            server.listen(self.name)
        server.newConnection.connect(self._on_new_connection)
        self._server = server

    def _on_new_connection(self):
        while self._server is not None and self._server.hasPendingConnections():
            conn = self._server.nextPendingConnection()
            if conn is None:
                break
            self._clients.append(conn)
            conn.readyRead.connect(lambda c=conn: self._read(c))
            conn.disconnected.connect(lambda c=conn: self._drop(c))
            if conn.bytesAvailable():
                self._read(conn)

    def _read(self, conn):
        try:
            data = bytes(conn.readAll())
        except RuntimeError:
            return
        if b"activate" in data:
            self.activated.emit()

    def _drop(self, conn):
        if conn in self._clients:
            self._clients.remove(conn)
        try:
            conn.deleteLater()
        except RuntimeError:
            pass

    @property
    def is_primary(self):
        return self._lock is not None

    def close(self):
        if self._server is not None:
            self._server.close()
            QLocalServer.removeServer(self.name)
            self._server = None
        if self._lock is not None:
            self._lock.unlock()
            self._lock = None
