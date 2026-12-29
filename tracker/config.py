"""Configuration and state persistence stored per-user outside the repo."""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from tracker.secrets import (
    delete_token_from_keyring,
    keyring_available,
    load_token_from_keyring,
    save_token_to_keyring,
)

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


def _as_int(val, default: int, *, minimum: Optional[int] = None) -> int:
    try:
        out = int(val)
    except (TypeError, ValueError):
        return default
    if minimum is not None and out < minimum:
        return minimum
    return out


def _as_opt_int(val) -> Optional[int]:
    if val is None or val == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _as_str_list(val, default: List[str]) -> List[str]:
    if not isinstance(val, list):
        return list(default)
    return [str(x) for x in val if isinstance(x, (str, int, float))]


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
    tracked_folders: List[str] = field(default_factory=list)
    excluded_folders: List[str] = field(default_factory=list)
    excluded_files: List[str] = field(default_factory=list)
    tracked_files: List[str] = field(default_factory=list)
    path_rules: Dict[str, dict] = field(default_factory=dict)
    theme: str = "dark"
    strip_latex_commands: bool = True
    strip_latex_math: bool = True
    auto_flush_on_exit: bool = True
    minimize_to_tray: bool = True
    include_filenames_in_notes: bool = True
    serial_enabled: bool = False
    serial_port: str = ""
    daily_word_goal: int = 500
    display_screen_on: bool = True
    display_brightness: int = 75
    display_idle_minutes: int = 15
    display_mode_override: str = "auto"
    wifi_display_enabled: bool = False
    wifi_display_port: int = 8765
    cached_projects: List[dict] = field(default_factory=list)
    cached_tags: List[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AppConfig":
        cfg = cls()
        cfg.api_token = str(data.get("api_token", "")) if data.get("api_token") is not None else ""
        base_url = data.get("api_base_url")
        if isinstance(base_url, str) and base_url.strip():
            cfg.api_base_url = base_url.strip()
        cfg.default_work_id = _as_opt_int(data.get("default_work_id"))
        cfg.default_tags = _as_str_list(data.get("default_tags"), [])

        measures = [m for m in _as_str_list(data.get("enabled_measures"), ["word"]) if m in ALL_MEASURES]
        cfg.enabled_measures = measures or ["word"]

        cfg.interval_minutes = _as_int(data.get("interval_minutes"), 10, minimum=1)
        cfg.extensions = _as_str_list(data.get("extensions"), DEFAULT_EXTENSIONS) or list(DEFAULT_EXTENSIONS)
        cfg.ignore_patterns = _as_str_list(data.get("ignore_patterns"), DEFAULT_IGNORE_PATTERNS)
        cfg.root_folders = _as_str_list(data.get("root_folders"), [])
        cfg.tracked_folders = _as_str_list(data.get("tracked_folders"), [])
        cfg.excluded_folders = _as_str_list(data.get("excluded_folders"), [])
        cfg.excluded_files = _as_str_list(data.get("excluded_files"), [])
        cfg.tracked_files = _as_str_list(data.get("tracked_files"), [])

        raw_rules = data.get("path_rules")
        if isinstance(raw_rules, dict):
            clean_rules: Dict[str, dict] = {}
            for k, v in raw_rules.items():
                if isinstance(k, str) and isinstance(v, dict):
                    clean_rules[k] = {
                        "work_id": _as_opt_int(v.get("work_id")),
                        "tags": _as_str_list(v.get("tags"), []),
                    }
            cfg.path_rules = clean_rules

        theme = data.get("theme")
        cfg.theme = theme if theme in ("dark", "light") else "dark"
        cfg.strip_latex_commands = bool(data.get("strip_latex_commands", True))
        cfg.strip_latex_math = bool(data.get("strip_latex_math", True))
        cfg.auto_flush_on_exit = bool(data.get("auto_flush_on_exit", True))
        cfg.minimize_to_tray = bool(data.get("minimize_to_tray", True))
        cfg.include_filenames_in_notes = bool(data.get("include_filenames_in_notes", True))
        cfg.serial_enabled = bool(data.get("serial_enabled", False))
        raw_port = data.get("serial_port")
        cfg.serial_port = str(raw_port).strip() if raw_port is not None else ""
        cfg.daily_word_goal = _as_int(data.get("daily_word_goal"), 500, minimum=1)
        cfg.display_screen_on = bool(data.get("display_screen_on", True))
        cfg.display_brightness = max(10, min(100, _as_int(data.get("display_brightness"), 75)))
        cfg.display_idle_minutes = max(1, min(120, _as_int(data.get("display_idle_minutes"), 15)))
        mode_ov = data.get("display_mode_override")
        cfg.display_mode_override = mode_ov if mode_ov in ("auto", "stats", "clock") else "auto"
        cfg.wifi_display_enabled = bool(data.get("wifi_display_enabled", False))
        cfg.wifi_display_port = max(1024, min(65535, _as_int(data.get("wifi_display_port"), 8765)))

        if isinstance(data.get("cached_projects"), list):
            cfg.cached_projects = [p for p in data["cached_projects"] if isinstance(p, dict)]
        if isinstance(data.get("cached_tags"), list):
            cfg.cached_tags = [t for t in data["cached_tags"] if isinstance(t, dict)]
        return cfg

    def get_rule_for_path(self, file_path: str) -> PathRule:
        """Resolve effective project and tags by walking up from file to root."""
        norm_target = os.path.normcase(os.path.normpath(file_path))
        normalized_rules = {
            os.path.normcase(os.path.normpath(k)): v for k, v in self.path_rules.items()
        }

        work_id: Optional[int] = None
        tags: List[str] = []

        cur = Path(norm_target)
        for candidate in [cur, *cur.parents]:
            key = os.path.normcase(os.path.normpath(str(candidate)))
            if key in normalized_rules:
                rule = normalized_rules[key]
                if work_id is None and rule.get("work_id") is not None:
                    work_id = _as_opt_int(rule["work_id"])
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


def _empty_state() -> dict:
    return {
        "counter_version": 0,
        "paused": False,
        "baselines": {},
        "file_meta": {},
        "needs_rebaseline": [],
        "last_log_ts": {},
        "last_save_ts": {},
        "time_remainder_sec": {},
        "pending_entries": [],
        "inflight": [],
        "logged_words_by_date": {},
        "known_files": [],
        "celebrated_date": "",
    }


class ConfigStore:
    def __init__(self, directory: Optional[Path] = None) -> None:
        self.dir = Path(directory) if directory else get_app_data_dir()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.dir / "config.json"
        self.state_path = self.dir / "state.json"
        self.load_warning: Optional[str] = None

    def _backup_bad_file(self, path: Path) -> Optional[Path]:
        if not path.exists():
            return None
        backup = path.with_suffix(path.suffix + ".bad")
        try:
            shutil.copy2(path, backup)
            return backup
        except OSError:
            return None

    def load_config(self) -> AppConfig:
        self.load_warning = None
        if not self.config_path.exists():
            cfg = AppConfig()
            kr_token = load_token_from_keyring()
            if kr_token:
                cfg.api_token = kr_token
            return cfg
        try:
            text = self.config_path.read_text(encoding="utf-8-sig")
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("config.json must contain a JSON object")
            cfg = AppConfig.from_dict(data)
            if keyring_available():
                if cfg.api_token:
                    # Migrate legacy plain-text token into OS keyring and strip it from config.json (R9)
                    if save_token_to_keyring(cfg.api_token):
                        self.save_config(cfg)
                else:
                    kr_token = load_token_from_keyring()
                    if kr_token:
                        cfg.api_token = kr_token
            return cfg
        except Exception as exc:
            backup = self._backup_bad_file(self.config_path)
            where = f" (backed up to {backup.name})" if backup else ""
            self.load_warning = f"Could not read config.json: {exc}{where}. Using defaults."
            cfg = AppConfig()
            # S3: still recover the saved API key from the OS keyring when config.json is damaged
            kr_token = load_token_from_keyring()
            if kr_token:
                cfg.api_token = kr_token
            return cfg

    def save_config(self, config: AppConfig, *, clear_token: bool = False) -> None:
        data = config.to_dict()
        # R9 & S3: store non-empty api_token in OS keyring; only delete if user explicitly cleared it
        if keyring_available():
            if config.api_token:
                if save_token_to_keyring(config.api_token):
                    data["api_token"] = ""
            elif clear_token:
                delete_token_from_keyring()
                data["api_token"] = ""
            else:
                # Never overwrite/delete keyring entry on an unintended empty in-memory token
                data["api_token"] = ""
        tmp = self.config_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.config_path)

    def load_state(self) -> dict:
        if not self.state_path.exists():
            return _empty_state()
        try:
            text = self.state_path.read_text(encoding="utf-8-sig")
            data = json.loads(text)
            if not isinstance(data, dict):
                raise ValueError("state.json must contain a JSON object")
            out = _empty_state()
            out["counter_version"] = _as_int(data.get("counter_version"), 0)
            out["paused"] = bool(data.get("paused", False))
            if isinstance(data.get("baselines"), dict):
                out["baselines"] = data["baselines"]
            if isinstance(data.get("file_meta"), dict):
                out["file_meta"] = data["file_meta"]
            if isinstance(data.get("needs_rebaseline"), list):
                out["needs_rebaseline"] = [str(p) for p in data["needs_rebaseline"]]
            if isinstance(data.get("last_log_ts"), dict):
                out["last_log_ts"] = data["last_log_ts"]
            if isinstance(data.get("last_save_ts"), dict):
                out["last_save_ts"] = data["last_save_ts"]
            if isinstance(data.get("time_remainder_sec"), dict):
                out["time_remainder_sec"] = data["time_remainder_sec"]
            if isinstance(data.get("pending_entries"), list):
                out["pending_entries"] = data["pending_entries"]
            elif isinstance(data.get("pending"), dict):
                # Migrate legacy v0.1.0 `pending` buckets so nothing is dropped on upgrade
                migrated: List[dict] = []
                for bucket in data["pending"].values():
                    if not isinstance(bucket, dict):
                        continue
                    counts = bucket.get("counts", {})
                    if not isinstance(counts, dict):
                        continue
                    files = bucket.get("files") or ["(migrated)"]
                    first_file = str(files[0]) if isinstance(files, list) and files else "(migrated)"
                    for m, c in counts.items():
                        ci = _as_int(c, 0)
                        if ci != 0:
                            migrated.append({"file": first_file, "date": "", "measure": str(m), "count": ci})
                out["pending_entries"] = migrated
            if isinstance(data.get("inflight"), list):
                out["inflight"] = data["inflight"]
            if isinstance(data.get("logged_words_by_date"), dict):
                out["logged_words_by_date"] = data["logged_words_by_date"]
            if isinstance(data.get("known_files"), list):
                out["known_files"] = [str(p) for p in data["known_files"]]
            if isinstance(data.get("celebrated_date"), str):
                out["celebrated_date"] = data["celebrated_date"]
            return out
        except Exception as exc:
            self._backup_bad_file(self.state_path)
            if not self.load_warning:
                self.load_warning = f"Could not read state.json: {exc}. Resetting tracking state."
            return _empty_state()

    def save_state(self, state: dict) -> Tuple[bool, Optional[str]]:
        try:
            tmp = self.state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
            tmp.replace(self.state_path)
            return True, None
        except OSError as exc:
            return False, str(exc)
