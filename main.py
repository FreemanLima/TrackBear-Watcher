"""Entry point for TrackBear Watcher."""

from __future__ import annotations

import ctypes
import os
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from tracker import APP_NAME
from tracker.config import ConfigStore, get_resource_path
from tracker.engine import TrackerEngine
from tracker.ui.main_window import MainWindow


def main() -> int:
    start_minimized = "--minimized" in sys.argv[1:]
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TrackBearWatcher.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    icon_path = get_resource_path("assets/bear_logo.ico")
    if not icon_path.exists():
        icon_path = get_resource_path("assets/bear_logo.png")
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    store = ConfigStore()
    engine = TrackerEngine(store=store)
    window = MainWindow(engine=engine)
    if start_minimized and QSystemTrayIcon.isSystemTrayAvailable() and window._tray is not None:
        window.hide()
    else:
        window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
