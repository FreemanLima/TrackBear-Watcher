"""Build a clean TrackBear Watcher Windows bundle (--onedir + zip) with PyInstaller."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from tracker import APP_VERSION


def main() -> int:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        "TrackBearWatcher",
        "--icon=assets/bear_logo.ico",
        "--add-data=assets;assets",
        "--version-file=version_info.txt",
        "main.py",
    ]
    print("Running:", " ".join(cmd))
    code = subprocess.call(cmd)
    if code != 0:
        return code

    dist_dir = Path("dist") / "TrackBearWatcher"
    zip_base = Path("dist") / f"TrackBearWatcher-v{APP_VERSION}-windows"
    archive_path = shutil.make_archive(str(zip_base), "zip", root_dir=dist_dir.parent, base_dir=dist_dir.name)
    print(f"Created release archive: {archive_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
