"""Manage launching TrackBear Watcher automatically at user login."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Tuple

REG_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
REG_VALUE_NAME = "TrackBearWatcher"


def _build_launch_command() -> str:
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return f'"{exe}" --minimized'

    python_exe = Path(sys.executable).resolve()
    pythonw = python_exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else python_exe
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{runner}" "{main_py}" --minimized'


def is_startup_supported() -> bool:
    return os.name == "nt"


def is_startup_enabled() -> bool:
    """Return True only if the registry entry exists AND matches the current app path (L3)."""
    if os.name != "nt":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_KEY, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, REG_VALUE_NAME)
            return str(val).strip().lower() == _build_launch_command().strip().lower()
    except OSError:
        return False


def set_startup_enabled(enabled: bool) -> Tuple[bool, str]:
    if os.name != "nt":
        return False, "Auto-start toggle is currently supported on Windows only."
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                cmd = _build_launch_command()
                winreg.SetValueEx(key, REG_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return True, "Enabled launch on Windows startup."
            else:
                try:
                    winreg.DeleteValue(key, REG_VALUE_NAME)
                except FileNotFoundError:
                    pass
                return True, "Disabled launch on Windows startup."
    except OSError as exc:
        return False, f"Could not update startup setting: {exc}"
