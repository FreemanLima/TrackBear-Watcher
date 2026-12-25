"""Entry point for TrackBear Watcher with single-instance lock and rotating file logging."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QLockFile
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from tracker import APP_NAME
from tracker.config import ConfigStore, get_app_data_dir, get_resource_path
from tracker.engine import TrackerEngine
from tracker.ui.main_window import MainWindow

IPC_SERVER_NAME = "TrackBearWatcher_SingleInstance_IPC"


def _setup_logging(app_dir: Path) -> logging.Logger:
    logger = logging.getLogger("trackbear_watcher")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = RotatingFileHandler(
            app_dir / "app.log",
            maxBytes=1_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(handler)

    def _excepthook(exc_type, exc_value, exc_tb):
        logger.exception("Unhandled exception", exc_info=(exc_type, exc_value, exc_tb))
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = _excepthook
    return logger


def _notify_existing_instance() -> bool:
    socket = QLocalSocket()
    socket.connectToServer(IPC_SERVER_NAME)
    if socket.waitForConnected(800):
        socket.write(b"SHOW\n")
        socket.waitForBytesWritten(500)
        socket.disconnectFromServer()
        return True
    return False


def main() -> int:
    start_minimized = "--minimized" in sys.argv[1:]
    app_dir = get_app_data_dir()
    logger = _setup_logging(app_dir)

    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TrackBearWatcher.App")
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)

    # H4: enforce a single running instance so two copies never double-count words
    lock = QLockFile(str(app_dir / "instance.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        _notify_existing_instance()
        logger.info("Another instance is already running; signaled it to show and exiting.")
        return 0

    icon_path = get_resource_path("assets/bear_logo.ico")
    if not icon_path.exists():
        icon_path = get_resource_path("assets/bear_logo.png")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    store = ConfigStore(directory=app_dir)
    engine = TrackerEngine(store=store)
    window = MainWindow(engine=engine, logger=logger)

    # Listen for secondary launches asking to bring the window forward
    QLocalServer.removeServer(IPC_SERVER_NAME)
    server = QLocalServer(app)
    if server.listen(IPC_SERVER_NAME):
        def _on_new_connection() -> None:
            client = server.nextPendingConnection()
            if client is not None:
                client.readAll()
                client.disconnectFromServer()
            window._restore_from_tray()

        server.newConnection.connect(_on_new_connection)

    if start_minimized and QSystemTrayIcon.isSystemTrayAvailable() and window._tray is not None:
        window.hide()
    else:
        window.show()

    exit_code = app.exec()
    server.close()
    lock.unlock()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
