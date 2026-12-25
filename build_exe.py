"""Build a standalone TrackBear Watcher executable using PyInstaller."""

from __future__ import annotations

import subprocess
import sys


def main() -> int:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "TrackBearWatcher",
        "--icon=assets/bear_logo.ico",
        "--add-data=assets;assets",
        "main.py",
    ]
    print("Running:", " ".join(cmd))
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
