"""Configuration and state persistence stored per-user outside the repo."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

ALL_MEASURES = ["word", "time", "page", "chapter", "scene", "line"]

MEASURE_LABELS = {
    "word": "Words",
    "time": "Time (minutes)",
    "page": "Pages",
    "chapter": "Chapters",
    "scene": "Scenes",
    "line": "Lines",
}

DEFAULT_EXTENSIONS = [".tex", ".md", ".txt"]

DEFAULT_IGNORE_PATTERNS = [
    ".git",
    ".obsidian",
    ".trash",
    "__pycache__",
    "node_modules",
    "build",
    "dist",
    "*.aux",
    "*.log",
    "*.bbl",
    "*.blg",
    "*.fls",
    "*.fdb_latexmk",
    "*.synctex.gz",
    "*.toc",
    "*.out",
    "*.lof",
    "*.lot",
    "*.nav",
    "*.snm",
    "*.vrb",
]


def get_resource_path(relative_path: str) -> Path:
    """Resolve bundled asset paths both from source and inside a PyInstaller .exe."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative_path
    return Path(__file__).resolve().parent.parent / relative_path


def get_app_data_dir() -> Path:
    """Return a per-user writable directory for config and baseline state."""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        path = Path(base) / "TrackBearWatcher"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
        path = Path(base) / "trackbear-watcher"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class PathRule:
    """Per-file or per-folder override for project and tags."""

    work_id: Optional[int] = None
    tags: List[str] = field(default_factory=list)


@dataclass
class AppConfig:
    api_token: str = ""
    api_base_url: str = "https://trackbear.app/api/v1"
    default_work_id: Optional[int] = None
    default_tags: List[str] = field(default_factory=list)
    enabled_measures: List[str] = field(default_factory=lambda: ["word"])
    interval_minutes: int = 10
    extensions: List[str] = field(default_factory=lambda: list(DEFAULT_EXTENSIONS))
    ignore_patterns: List[str] = field(default_factory=lambda: list(DEFAULT_IGNORE_PATTERNS))
    root_folders: List[str] = field(default_factory=list)
    tracked_files: List[str] = field(default_factory=list)
    path_rules: Dict[str, dict] = field(default_factory=dict)
    theme: str = "dark"
    strip_latex_commands: bool = True
    strip_latex_math: bool = True
    auto_flush_on_exit: bool = True
    minimize_to_tray: bool = True
    cached_projects: List[dict] = field(default_factory=list)
    cached_tags: List[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AppConfig":
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        cfg = cls(**known)
        if cfg.interval_minutes < 1:
            cfg.interval_minutes = 1
        if not cfg.enabled_measures:
            cfg.enabled_measures = ["word"]
        return cfg

    def get_rule_for_path(self, file_path: str) -> PathRule:
        """Resolve effective project and tags by walking up from file to root."""
        norm_target = os.path.normcase(os.path.normpath(file_path))
        normalized_rules = {
            os.path.normcase(os.path.normpath(k)): v for k, v in self.path_rules.items()
        }

        work_id: Optional[int] = None
        tags: List[str] = []

        # Walk up parent directories looking for explicit rules
        cur = Path(norm_target)
        for candidate in [cur, *cur.parents]:
            key = os.path.normcase(os.path.normpath(str(candidate)))
            if key in normalized_rules:
                rule = normalized_rules[key]
                if work_id is None and rule.get("work_id") is not None:
                    work_id = int(rule["work_id"])
                if not tags and rule.get("tags"):
                    tags = list(rule["tags"])
                if work_id is not None and tags:
                    break

        if work_id is None:
            work_id = self.default_work_id
        if not tags and self.default_tags:
            tags = list(self.default_tags)
        return PathRule(work_id=work_id, tags=tags)

    def set_rule(self, path: str, work_id: Optional[int], tags: List[str]) -> None:
        norm = os.path.normpath(path)
        if work_id is None and not tags:
            self.path_rules.pop(norm, None)
        else:
            self.path_rules[norm] = {"work_id": work_id, "tags": list(tags)}


class ConfigStore:
    def __init__(self, directory: Optional[Path] = None) -> None:
        self.dir = Path(directory) if directory else get_app_data_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.dir / "config.json"
        self.state_path = self.dir / "state.json"

    def load_config(self) -> AppConfig:
        if not self.config_path.exists():
            return AppConfig()
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            return AppConfig.from_dict(data if isinstance(data, dict) else {})
        except Exception:
            return AppConfig()

    def save_config(self, config: AppConfig) -> None:
        tmp = self.config_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(config.to_dict(), indent=2), encoding="utf-8")
        tmp.replace(self.config_path)

    def load_state(self) -> dict:
        if not self.state_path.exists():
            return {"baselines": {}, "last_log_ts": {}, "pending": {}}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"baselines": {}, "last_log_ts": {}, "pending": {}}
            data.setdefault("baselines", {})
            data.setdefault("last_log_ts", {})
            data.setdefault("pending", {})
            return data
        except Exception:
            return {"baselines": {}, "last_log_ts": {}, "pending": {}}

    def save_state(self, state: dict) -> None:
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        tmp.replace(self.state_path)
