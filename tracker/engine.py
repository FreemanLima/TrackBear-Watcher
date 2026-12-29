"""Core tracking engine: file scanning, baseline management, idempotent logging, and hybrid throttle."""

from __future__ import annotations

import fnmatch
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from tracker.config import AppConfig, ConfigStore
from tracker.counters import COUNTER_VERSION, count_file_metrics
from tracker.trackbear_api import TrackBearAPIError, TrackBearClient

SEND_ID_PREFIX = "[tbw:"


@dataclass
class PendingEntry:
    """Unsent metric delta for a specific file, date, and measure."""

    file: str
    date: str
    measure: str
    count: int


@dataclass
class InflightTally:
    """A tally persisted before POST so ambiguous failures never double-send (H3, R4, R6)."""

    send_id: str
    work_id: int
    date: str
    measure: str
    count: int
    note: str
    tags: List[str] = field(default_factory=list)
    needs_verify: bool = False
    sources: List[dict] = field(default_factory=list)


class TrackerEngine:
    def __init__(
        self,
        store: ConfigStore,
        on_log: Optional[Callable[[str, str], None]] = None,
        client_factory: Optional[Callable[[AppConfig], TrackBearClient]] = None,
        clock: Callable[[], float] = time.time,
        today_fn: Callable[[], str] = lambda: date.today().isoformat(),
    ) -> None:
        self.store = store
        self.config: AppConfig = store.load_config()
        self.state: dict = store.load_state()
        self.on_log = on_log or (lambda level, msg: None)
        self.client_factory = client_factory or (
            lambda cfg: TrackBearClient(cfg.api_token, cfg.api_base_url)
        )
        self.clock = clock
        self.today_fn = today_fn
        self.paused = False

        # Settle buffer: require (mtime, size) unchanged for one tick before measuring (H1)
        self._unsettled: Dict[str, Tuple[float, int]] = {}
        self._last_folder_scan_ts: float = 0.0
        # R8: newly discovered non-empty files waiting for user confirmation
        self.newly_discovered: List[Tuple[str, Dict[str, int]]] = []
        # Pending deltas stored per-file, per-date, per-measure (H2, H5, H6, M5)
        self._pending: List[PendingEntry] = []
        # Persisted inflight tallies for read-timeout/restart deduplication (H3)
        self._inflight: List[InflightTally] = []
        self._last_log_ts: Dict[str, float] = {}
        self._last_save_ts: Dict[str, float] = {}
        self._last_word_activity_ts: float = self.clock()
        self._time_remainder_sec: Dict[str, float] = {}
        self._needs_rebaseline: Set[str] = set()
        self._known_files: Set[str] = set()
        self._retry_after_ts: Dict[str, float] = {}
        self._retry_backoff_sec: Dict[str, float] = {}
        self._permanent_error_keys: Set[str] = set()
        self._warned_states: Set[str] = set()

        self._restore_runtime_state()
        # Seed known_files once on upgrade so pre-existing unticked files aren't retroactively ticked
        if not self._known_files and self.config.root_folders:
            self.seed_known_files()
        if self.store.load_warning:
            self._emit("warn", self.store.load_warning)

        # Auto-rebaseline when counter logic changes across app updates without deleting pending words (H7, R7)
        if self.state.get("counter_version", 0) != COUNTER_VERSION:
            if self.config.tracked_files:
                self.rebaseline_all(silent=True, clear_pending=False)
                self._emit("info", "Updated word-counter rules and re-baselined tracked files cleanly.")
            else:
                self.state["counter_version"] = COUNTER_VERSION
                self._persist_state()

    def _emit(self, level: str, message: str) -> None:
        self.on_log(level, message)

    def _warn_once(self, key: str, message: str) -> None:
        if key not in self._warned_states:
            self._warned_states.add(key)
            self._emit("warn", message)

    def _clear_warning(self, key: str) -> None:
        self._warned_states.discard(key)

    @staticmethod
    def _bucket_key(work_id: Optional[int]) -> str:
        return str(work_id) if work_id is not None else "none"

    @staticmethod
    def _norm(path: str) -> str:
        return os.path.normpath(path)

    @staticmethod
    def _norm_key(path: str) -> str:
        return os.path.normcase(os.path.normpath(path))

    @staticmethod
    def _file_stat(path: str) -> Optional[Tuple[float, int]]:
        try:
            st = os.stat(path)
            return (st.st_mtime, st.st_size)
        except OSError:
            return None

    def _restore_runtime_state(self) -> None:
        self.paused = bool(self.state.get("paused", False))
        self._needs_rebaseline = {self._norm_key(p) for p in self.state.get("needs_rebaseline", [])}
        self._known_files = {self._norm_key(p) for p in self.state.get("known_files", [])}
        for k, v in self.state.get("time_remainder_sec", {}).items():
            try:
                self._time_remainder_sec[str(k)] = float(v)
            except (TypeError, ValueError):
                pass
        for k, v in self.state.get("last_log_ts", {}).items():
            try:
                self._last_log_ts[str(k)] = float(v)
            except (TypeError, ValueError):
                pass
        for k, v in self.state.get("last_save_ts", {}).items():
            try:
                self._last_save_ts[str(k)] = float(v)
            except (TypeError, ValueError):
                pass

        for raw in self.state.get("pending_entries", []):
            if not isinstance(raw, dict):
                continue
            try:
                count = int(raw["count"])
                if count == 0:
                    continue
                self._pending.append(
                    PendingEntry(
                        file=str(raw["file"]),
                        date=str(raw.get("date") or self.today_fn()),
                        measure=str(raw["measure"]),
                        count=count,
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue

        for raw in self.state.get("inflight", []):
            if not isinstance(raw, dict):
                continue
            try:
                self._inflight.append(
                    InflightTally(
                        send_id=str(raw["send_id"]),
                        work_id=int(raw["work_id"]),
                        date=str(raw["date"]),
                        measure=str(raw["measure"]),
                        count=int(raw["count"]),
                        note=str(raw.get("note") or ""),
                        tags=[str(t) for t in raw.get("tags", [])],
                        # Any inflight tally loaded after a restart must be checked via GET /tally first (H3)
                        needs_verify=True,
                        sources=[s for s in raw.get("sources", []) if isinstance(s, dict)],
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue

    def _persist_state(self) -> bool:
        self.state["counter_version"] = COUNTER_VERSION
        self.state["paused"] = self.paused
        self.state["needs_rebaseline"] = sorted(self._needs_rebaseline)
        self.state["known_files"] = sorted(self._known_files)
        self.state["time_remainder_sec"] = dict(self._time_remainder_sec)
        self.state["last_log_ts"] = dict(self._last_log_ts)
        self.state["last_save_ts"] = dict(self._last_save_ts)
        self.state["pending_entries"] = [
            {"file": e.file, "date": e.date, "measure": e.measure, "count": e.count}
            for e in self._pending
            if e.count != 0
        ]
        self.state["inflight"] = [
            {
                "send_id": t.send_id,
                "work_id": t.work_id,
                "date": t.date,
                "measure": t.measure,
                "count": t.count,
                "note": t.note,
                "tags": list(t.tags),
                "needs_verify": t.needs_verify,
                "sources": list(t.sources),
            }
            for t in self._inflight
        ]
        ok, err = self.store.save_state(self.state)
        if not ok:
            self._warn_once("state_write", f"Could not save tracking state: {err}")
        else:
            self._clear_warning("state_write")
        return ok

    def save_config(self) -> None:
        self.store.save_config(self.config)

    def reset_error_state(self) -> None:
        """Clear permanent-error locks & retry timers (e.g., after user saves Settings)."""
        self._permanent_error_keys.clear()
        self._retry_after_ts.clear()
        self._retry_backoff_sec.clear()
        self._warned_states.clear()

    # ── Ignore / extension helpers ────────────────────────────────────────────

    def is_ignored_name(self, name: str) -> bool:
        return any(
            fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(name.lower(), pat.lower())
            for pat in self.config.ignore_patterns
        )

    def is_path_ignored(self, path: str | Path) -> bool:
        """Check whether any path segment under root matches ignore rules (M6)."""
        p = Path(path)
        for root_str in self.config.root_folders:
            root = Path(root_str)
            try:
                rel = p.relative_to(root)
                return any(self.is_ignored_name(part) for part in rel.parts)
            except ValueError:
                continue
        return self.is_ignored_name(p.name)

    def is_supported_file(self, path: str | Path) -> bool:
        p = Path(path)
        if not p.suffix:
            return False
        return p.suffix.lower() in {ext.lower() for ext in self.config.extensions}

    def scan_folder(self, root_path: str) -> List[Path]:
        """Return all non-ignored supported files inside a root folder."""
        root = Path(root_path)
        if not root.exists():
            return []
        results: List[Path] = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not self.is_ignored_name(d))
            for fname in sorted(filenames):
                if self.is_ignored_name(fname):
                    continue
                full = Path(dirpath) / fname
                if self.is_supported_file(full):
                    results.append(full)
        return results

    # ── Tracked files & baselines ─────────────────────────────────────────────

    def tracked_file_set(self) -> Set[str]:
        return {self._norm_key(p) for p in self.config.tracked_files}

    def is_file_tracked(self, path: str) -> bool:
        return self._norm_key(path) in self.tracked_file_set()

    def _measure_file(self, path: str) -> Optional[Dict[str, int]]:
        return count_file_metrics(
            path,
            strip_latex_commands=self.config.strip_latex_commands,
            strip_latex_math=self.config.strip_latex_math,
        )

    def _remove_pending_for_file(self, key: str) -> int:
        before = len(self._pending)
        self._pending = [e for e in self._pending if self._norm_key(e.file) != key]
        removed = before - len(self._pending)

        # R6: also strip unsent source entries for this file from any inflight tallies
        updated_inflight: List[InflightTally] = []
        for tally in self._inflight:
            if not tally.sources:
                updated_inflight.append(tally)
                continue
            kept_sources = [s for s in tally.sources if self._norm_key(str(s.get("file", ""))) != key]
            if len(kept_sources) == len(tally.sources):
                updated_inflight.append(tally)
                continue
            removed += len(tally.sources) - len(kept_sources)
            new_count = sum(int(s.get("count", 0)) for s in kept_sources)
            if new_count != 0 and kept_sources:
                tally.sources = kept_sources
                tally.count = new_count
                updated_inflight.append(tally)
        self._inflight = updated_inflight
        return removed

    def set_file_tracked(self, path: str, tracked: bool, *, baseline_now: bool = True) -> None:
        norm = self._norm(path)
        key = self._norm_key(norm)
        existing_map = {self._norm_key(p): p for p in self.config.tracked_files}

        if tracked:
            if key not in existing_map:
                self.config.tracked_files.append(norm)
            self.config.excluded_files = [
                p for p in self.config.excluded_files if self._norm_key(p) != key
            ]
            if baseline_now or key not in self.state["baselines"]:
                self.rebaseline_file(norm, silent=True)
        else:
            self.config.tracked_files = [
                p for p in self.config.tracked_files if self._norm_key(p) != key
            ]
            excluded_keys = {self._norm_key(p) for p in self.config.excluded_files}
            if key not in excluded_keys:
                self.config.excluded_files.append(norm)
            self._remove_pending_for_file(key)
            self._unsettled.pop(key, None)
            self.state["file_meta"].pop(key, None)

        self._known_files.add(key)
        self.save_config()
        self._persist_state()

    def seed_known_files(self, folders: Optional[List[str]] = None) -> int:
        """Record existing supported files so only genuinely new files trigger mostly-ticked auto-tracking."""
        targets = folders if folders is not None else list(self.config.root_folders)
        added = 0
        for folder in targets:
            for fpath in self.scan_folder(folder):
                key = self._norm_key(str(fpath))
                if key not in self._known_files:
                    self._known_files.add(key)
                    added += 1
        if added:
            self._persist_state()
        return added

    def _closest_folder_rule(self, path_key: str) -> Optional[bool]:
        """S4: let the closest matching tracked or excluded folder decide (True/False/None)."""
        best_len = -1
        result: Optional[bool] = None
        for d in self.config.tracked_folders:
            dk = self._norm_key(d)
            prefix = dk.rstrip(os.sep) + os.sep
            if path_key == dk or path_key.startswith(prefix):
                if len(dk) > best_len:
                    best_len = len(dk)
                    result = True
        for d in self.config.excluded_folders:
            dk = self._norm_key(d)
            prefix = dk.rstrip(os.sep) + os.sep
            if path_key == dk or path_key.startswith(prefix):
                if len(dk) > best_len:
                    best_len = len(dk)
                    result = False
        return result

    def _is_folder_mostly_ticked(
        self,
        folder_path: Path,
        tracked_keys: Set[str],
        known_keys: Set[str],
        stop_root: Optional[Path] = None,
    ) -> bool:
        """Return True if strictly more than half (>50%) of known existing files in the folder
        (or closest non-empty ancestor up to stop_root) are tracked."""
        cur = folder_path
        stop_key = self._norm_key(str(stop_root)) if stop_root is not None else None
        while True:
            try:
                entries = list(cur.iterdir())
            except OSError:
                return False
            existing = 0
            tracked = 0
            for entry in entries:
                if not entry.is_file():
                    continue
                if self.is_ignored_name(entry.name) or not self.is_supported_file(entry):
                    continue
                ek = self._norm_key(str(entry))
                # Only count previously-known files so multiple new files created together don't dilute the ratio
                if ek not in known_keys:
                    continue
                existing += 1
                if ek in tracked_keys:
                    tracked += 1
            if existing > 0:
                return tracked * 2 > existing
            if stop_key is not None and self._norm_key(str(cur)) == stop_key:
                return False
            if cur.parent == cur:
                return False
            cur = cur.parent

    def set_folder_tracked(self, folder_path: str, tracked: bool, child_files: List[str]) -> None:
        """Mark a folder as tracked/untracked so newly created files inside it are auto-discovered (M1, R1, S4)."""
        norm_dir = self._norm(folder_path)
        dir_key = self._norm_key(norm_dir)
        prefix = dir_key.rstrip(os.sep) + os.sep

        if tracked:
            if dir_key not in {self._norm_key(d) for d in self.config.tracked_folders}:
                self.config.tracked_folders.append(norm_dir)
            # Clear explicit exclusions under this folder
            self.config.excluded_folders = [
                d for d in self.config.excluded_folders
                if not (self._norm_key(d) == dir_key or self._norm_key(d).startswith(prefix))
            ]
            self.config.excluded_files = [
                p for p in self.config.excluded_files
                if not (self._norm_key(p) == dir_key or self._norm_key(p).startswith(prefix))
            ]
        else:
            self.config.tracked_folders = [
                d for d in self.config.tracked_folders
                if not (self._norm_key(d) == dir_key or self._norm_key(d).startswith(prefix))
            ]
            # R1: remember unticked subfolders so parent folder discovery never re-ticks them
            if dir_key not in {self._norm_key(d) for d in self.config.excluded_folders}:
                self.config.excluded_folders.append(norm_dir)
            self.config.excluded_files = [
                p for p in self.config.excluded_files
                if not (self._norm_key(p) == dir_key or self._norm_key(p).startswith(prefix))
            ]

        self.set_files_tracked_bulk(child_files, tracked)

    def discover_new_files(self) -> int:
        """Scan attached/ticked folders and auto-track new files in ticked or mostly-ticked folders."""
        scan_roots: List[str] = []
        seen_roots: Set[str] = set()
        for folder in list(self.config.root_folders) + list(self.config.tracked_folders):
            fk = self._norm_key(folder)
            if fk not in seen_roots:
                seen_roots.add(fk)
                scan_roots.append(folder)
        if not scan_roots:
            return 0

        tracked_keys = self.tracked_file_set()
        excluded_keys = {self._norm_key(p) for p in self.config.excluded_files}
        # Snapshot known files before scanning so multiple newly created files don't dilute the >50% check
        pre_known = set(self._known_files)
        added = 0
        known_changed = False

        for folder in scan_roots:
            root_path = Path(folder)
            for fpath in self.scan_folder(folder):
                norm = self._norm(str(fpath))
                key = self._norm_key(norm)
                is_brand_new = key not in pre_known
                if key not in self._known_files:
                    self._known_files.add(key)
                    known_changed = True

                if key in tracked_keys or key in excluded_keys:
                    continue

                folder_rule = self._closest_folder_rule(key)
                if folder_rule is False:
                    continue
                if folder_rule is None:
                    # Only auto-track genuinely new files when relying on the mostly-ticked folder heuristic
                    if not is_brand_new or not self._is_folder_mostly_ticked(
                        fpath.parent, tracked_keys, pre_known, stop_root=root_path
                    ):
                        continue

                self.config.tracked_files.append(norm)
                tracked_keys.add(key)
                metrics = self._measure_file(norm)
                if metrics is not None:
                    # R8: always start at current count safely and ask the user whether to count existing words
                    self.state["baselines"][key] = metrics
                    if any(metrics.get(m, 0) > 0 for m in self.config.enabled_measures if m != "time"):
                        self.newly_discovered.append((norm, dict(metrics)))
                st = self._file_stat(norm)
                if st is not None:
                    self.state["file_meta"][key] = {"mtime": st[0], "size": st[1]}
                self._emit("info", f"Auto-discovered new file: {fpath.name}")
                added += 1

        if added:
            self.save_config()
            self._persist_state()
        elif known_changed:
            self._persist_state()
        return added

    def count_existing_for_new_file(self, path: str, metrics: Dict[str, int]) -> None:
        """R8: user opted to count the words already inside a newly discovered file."""
        tally_date = self.today_fn()
        for measure in self.config.enabled_measures:
            if measure == "time":
                continue
            val = metrics.get(measure, 0)
            if val > 0:
                self._add_pending(path, tally_date, measure, val)
        self._persist_state()
        self._emit("info", f"Queued existing content for {Path(path).name} ({metrics.get('word', 0)} words).")

    def set_files_tracked_bulk(self, paths: List[str], tracked: bool) -> None:
        """Enable or disable tracking for many files, writing state.json once at the end (L6)."""
        existing_map = {self._norm_key(p): p for p in self.config.tracked_files}
        changed = 0
        for path in paths:
            norm = self._norm(path)
            key = self._norm_key(norm)
            if tracked:
                if key not in existing_map:
                    self.config.tracked_files.append(norm)
                    existing_map[key] = norm
                    metrics = self._measure_file(norm)
                    if metrics is not None:
                        self.state["baselines"][key] = metrics
                        st = self._file_stat(norm)
                        if st is not None:
                            self.state["file_meta"][key] = {"mtime": st[0], "size": st[1]}
                    changed += 1
            else:
                if key in existing_map:
                    existing_map.pop(key)
                    self._remove_pending_for_file(key)
                    self._unsettled.pop(key, None)
                    self.state["file_meta"].pop(key, None)
                    changed += 1
        if not tracked:
            self.config.tracked_files = list(existing_map.values())
        self.save_config()
        self._persist_state()
        if changed:
            action = "Enabled tracking" if tracked else "Disabled tracking"
            self._emit("info", f"{action} for {changed} file(s).")

    def remove_root_folder(self, root_path: str) -> None:
        """Remove a root folder and untrack all files under it by path prefix (M6)."""
        root_key = self._norm_key(root_path)
        prefix = root_key.rstrip(os.sep) + os.sep
        removed = 0
        kept: List[str] = []
        for p in self.config.tracked_files:
            pk = self._norm_key(p)
            if pk == root_key or pk.startswith(prefix):
                self._remove_pending_for_file(pk)
                self._unsettled.pop(pk, None)
                self.state["file_meta"].pop(pk, None)
                removed += 1
            else:
                kept.append(p)
        self.config.tracked_files = kept
        self.config.root_folders = [
            r for r in self.config.root_folders if self._norm_key(r) != root_key
        ]
        self.config.tracked_folders = [
            d for d in self.config.tracked_folders
            if not (self._norm_key(d) == root_key or self._norm_key(d).startswith(prefix))
        ]
        self.config.excluded_folders = [
            d for d in self.config.excluded_folders
            if not (self._norm_key(d) == root_key or self._norm_key(d).startswith(prefix))
        ]
        self.config.excluded_files = [
            p for p in self.config.excluded_files
            if not (self._norm_key(p) == root_key or self._norm_key(p).startswith(prefix))
        ]
        self._known_files = {
            k for k in self._known_files if not (k == root_key or k.startswith(prefix))
        }
        self.save_config()
        self._persist_state()
        self._emit("info", f"Removed folder {root_path} ({removed} file(s) untracked).")

    def rebaseline_file(self, path: str, *, silent: bool = False) -> Optional[Dict[str, int]]:
        """Update baseline to current content and discard any unsent pending counts for this file (H1, H2)."""
        norm = self._norm(path)
        key = self._norm_key(norm)
        metrics = self._measure_file(norm)
        if metrics is None:
            if not silent:
                self._emit("error", f"Could not read {Path(norm).name}; keeping previous baseline.")
            return None

        self.state["baselines"][key] = metrics
        st = self._file_stat(norm)
        if st is not None:
            self.state["file_meta"][key] = {"mtime": st[0], "size": st[1]}
        self._unsettled.pop(key, None)
        dropped = self._remove_pending_for_file(key)
        self._persist_state()
        if not silent:
            extra = f" (cleared {dropped} pending change(s))" if dropped else ""
            self._emit("info", f"Re-baselined {Path(norm).name} ({metrics.get('word', 0)} words){extra}.")
        return metrics

    def rebaseline_all(self, *, silent: bool = False, clear_pending: bool = False) -> int:
        """Re-baseline every tracked file in one state write.

        By default keeps pending counts intact and marks unreadable files so their next
        successful read only resets their baseline instead of logging a false delta (H7, R7, L6).
        """
        count = 0
        for path in list(self.config.tracked_files):
            norm = self._norm(path)
            key = self._norm_key(norm)
            metrics = self._measure_file(norm)
            if metrics is None:
                self._needs_rebaseline.add(key)
                continue
            self.state["baselines"][key] = metrics
            self._needs_rebaseline.discard(key)
            st = self._file_stat(norm)
            if st is not None:
                self.state["file_meta"][key] = {"mtime": st[0], "size": st[1]}
            self._unsettled.pop(key, None)
            if clear_pending:
                self._remove_pending_for_file(key)
            count += 1
        self.state["counter_version"] = COUNTER_VERSION
        self._persist_state()
        if not silent:
            self._emit("info", f"Re-baselined {count} tracked file(s).")
        return count

    def set_paused(self, paused: bool) -> None:
        """Toggle pause state and persist it (R11). On resume, re-baseline edited files (H2)."""
        if self.paused == paused:
            return
        self.paused = paused
        if paused:
            self._unsettled.clear()
            self._persist_state()
            self._emit("info", "Tracking paused.")
            return

        # Resuming: silently re-baseline any tracked file that changed while paused
        rebaselined = 0
        for p in list(self.config.tracked_files):
            norm = self._norm(p)
            key = self._norm_key(norm)
            st = self._file_stat(norm)
            if st is None:
                self._needs_rebaseline.add(key)
                continue
            # S7: as soon as a file that needed re-baselining is readable again, reset its baseline
            # right away without waiting for another save so the next edit IS counted
            if key in self._needs_rebaseline:
                metrics = self._measure_file(norm)
                if metrics is not None:
                    self.state["baselines"][key] = metrics
                    self.state["file_meta"][key] = {"mtime": st[0], "size": st[1]}
                    self._needs_rebaseline.discard(key)
                    self._persist_state()
                    self._emit("info", f"Re-baselined {Path(norm).name} now that it is readable again.")
                continue

            prev = self.state["file_meta"].get(key)
            if prev is None or prev.get("mtime") != st[0] or prev.get("size") != st[1]:
                metrics = self._measure_file(norm)
                if metrics is not None:
                    self.state["baselines"][key] = metrics
                    self.state["file_meta"][key] = {"mtime": st[0], "size": st[1]}
                    self._needs_rebaseline.discard(key)
                    rebaselined += 1
                else:
                    self._needs_rebaseline.add(key)
        self._persist_state()
        if rebaselined:
            self._emit("info", f"Tracking resumed ({rebaselined} file(s) changed while paused were re-baselined).")
        else:
            self._emit("info", "Tracking resumed.")

    def get_baseline(self, path: str) -> Optional[Dict[str, int]]:
        return self.state["baselines"].get(self._norm_key(path))

    # ── Change detection & hybrid throttle ────────────────────────────────────

    def check_for_changes(self, *, require_settle: bool = True) -> int:
        """Scan tracked files for (mtime, size) changes using != (M9) and optional 1-tick settle (H1)."""
        if self.paused:
            return 0
        changed_count = 0
        for p in list(self.config.tracked_files):
            norm = self._norm(p)
            key = self._norm_key(norm)
            # Respect updated ignore patterns / extensions immediately (M6)
            if self.is_path_ignored(norm) or not self.is_supported_file(norm):
                continue
            st = self._file_stat(norm)
            if st is None:
                continue

            # S7: as soon as a file that needed re-baselining is readable again, reset its baseline
            # right away without waiting for another save so the next edit IS counted
            if key in self._needs_rebaseline:
                metrics = self._measure_file(norm)
                if metrics is not None:
                    self.state["baselines"][key] = metrics
                    self.state["file_meta"][key] = {"mtime": st[0], "size": st[1]}
                    self._needs_rebaseline.discard(key)
                    self._persist_state()
                    self._emit("info", f"Re-baselined {Path(norm).name} now that it is readable again.")
                continue

            prev = self.state["file_meta"].get(key)
            if prev is None:
                # First observation: record metadata without spuriously logging
                self.state["file_meta"][key] = {"mtime": st[0], "size": st[1]}
                continue

            if prev.get("mtime") == st[0] and prev.get("size") == st[1]:
                self._unsettled.pop(key, None)
                continue

            if require_settle:
                pending_st = self._unsettled.get(key)
                if pending_st != st:
                    # Wait one tick to ensure editor finished writing the file
                    self._unsettled[key] = st
                    continue
                self._unsettled.pop(key, None)

            if self.handle_file_saved(norm):
                changed_count += 1
        return changed_count

    def _add_pending(self, file_path: str, tally_date: str, measure: str, delta: int) -> None:
        if delta == 0:
            return
        fkey = self._norm_key(file_path)
        for entry in self._pending:
            if self._norm_key(entry.file) == fkey and entry.date == tally_date and entry.measure == measure:
                entry.count += delta
                if entry.count == 0:
                    self._pending.remove(entry)
                return
        self._pending.append(
            PendingEntry(file=self._norm(file_path), date=tally_date, measure=measure, count=delta)
        )

    def handle_file_saved(self, path: str) -> bool:
        """Process a save event for a tracked file. Returns True if any delta queued."""
        if self.paused:
            return False
        norm = self._norm(path)
        key = self._norm_key(norm)
        if key not in self.tracked_file_set():
            return False
        if self.is_path_ignored(norm) or not self.is_supported_file(norm):
            return False

        new_metrics = self._measure_file(norm)
        if new_metrics is None:
            # Unreadable/locked file: keep old baseline & old file_meta so next tick retries (H1)
            self._warn_once(f"read:{key}", f"Could not read {Path(norm).name}; will retry on next check.")
            return False
        self._clear_warning(f"read:{key}")

        st = self._file_stat(norm)
        if st is not None:
            self.state["file_meta"][key] = {"mtime": st[0], "size": st[1]}

        prev_metrics = self.state["baselines"].get(key)
        if prev_metrics is None or key in self._needs_rebaseline:
            self.state["baselines"][key] = new_metrics
            self._needs_rebaseline.discard(key)
            self._persist_state()
            self._emit("info", f"Set initial baseline for {Path(norm).name} ({new_metrics.get('word', 0)} words).")
            return False

        now = self.clock()
        tally_date = self.today_fn()
        deltas: Dict[str, int] = {}

        for measure in self.config.enabled_measures:
            if measure == "time":
                continue
            delta = new_metrics.get(measure, 0) - prev_metrics.get(measure, 0)
            if delta != 0:
                deltas[measure] = delta

        # H5 & R3: accumulate active writing time in seconds and carry sub-minute remainders
        rule = self.config.get_rule_for_path(norm)
        bkey = self._bucket_key(rule.work_id)
        if "time" in self.config.enabled_measures:
            prev_save = self._last_save_ts.get(bkey)
            if prev_save is None:
                add_min = 1
                self._time_remainder_sec[bkey] = 0.0
            else:
                elapsed_sec = max(0.0, now - prev_save)
                capped_sec = min(elapsed_sec, max(60.0, self.config.interval_minutes * 60.0))
                total_sec = self._time_remainder_sec.get(bkey, 0.0) + capped_sec
                add_min = int(total_sec // 60)
                self._time_remainder_sec[bkey] = total_sec % 60
            self._last_save_ts[bkey] = now
            if add_min > 0:
                deltas["time"] = add_min

        # Always advance baseline so subsequent saves compute incremental deltas
        self.state["baselines"][key] = new_metrics

        if not deltas:
            self._persist_state()
            return False

        for measure, delta in deltas.items():
            self._add_pending(norm, tally_date, measure, delta)
        if deltas.get("word", 0) != 0:
            self._last_word_activity_ts = now

        summary = ", ".join(f"{c:+d} {m}" for m, c in deltas.items())
        self._emit("save", f"Saved {Path(norm).name}: {summary}")

        self._persist_state()
        # S1: never send synchronously from handle_file_saved; tick/background worker handles sending
        return True

    def _group_pending_by_work(self) -> Dict[str, Tuple[Optional[int], List[PendingEntry]]]:
        """Resolve each pending entry's TrackBear project dynamically at flush time (H6)."""
        grouped: Dict[str, Tuple[Optional[int], List[PendingEntry]]] = {}
        for entry in self._pending:
            if entry.count == 0:
                continue
            rule = self.config.get_rule_for_path(entry.file)
            bkey = self._bucket_key(rule.work_id)
            if bkey not in grouped:
                grouped[bkey] = (rule.work_id, [])
            grouped[bkey][1].append(entry)
        return grouped

    def tick(self) -> List[str]:
        """Run periodic check: discover new files (every 10s), detect saves, retry inflight, and flush due buckets."""
        now = self.clock()
        if not self.paused and (now - self._last_folder_scan_ts) >= 10.0:
            self._last_folder_scan_ts = now
            self.discover_new_files()
        self.check_for_changes(require_settle=True)
        flushed: List[str] = []
        interval_sec = max(60, self.config.interval_minutes * 60)

        if self._inflight and "inflight" not in self._permanent_error_keys:
            if now >= self._retry_after_ts.get("inflight", 0.0):
                if self._drain_inflight():
                    flushed.append("inflight")

        grouped = self._group_pending_by_work()
        for bkey in list(grouped.keys()):
            if bkey in self._permanent_error_keys:
                continue
            if now < self._retry_after_ts.get(bkey, 0.0):
                continue
            last_ts = self._last_log_ts.get(bkey)
            if last_ts is None or (now - last_ts) >= interval_sec:
                if self.flush_bucket(bkey):
                    flushed.append(bkey)
        return flushed

    def flush_all(self, *, check_first: bool = False) -> int:
        """Immediately flush all inflight and pending buckets regardless of interval timer."""
        if check_first:
            self.check_for_changes(require_settle=False)
        count = 0
        if self._inflight:
            if self._drain_inflight():
                count += 1
        grouped = self._group_pending_by_work()
        for bkey in list(grouped.keys()):
            if self.flush_bucket(bkey, force=True):
                count += 1
        return count

    def _build_note(self, file_names: Set[str], send_id: str) -> str:
        if self.config.include_filenames_in_notes and file_names:
            ordered = sorted(file_names)
            preview = ", ".join(ordered[:4])
            if len(ordered) > 4:
                preview += f" (+{len(ordered) - 4} more)"
            return f"Auto-logged: {preview} {SEND_ID_PREFIX}{send_id}]"
        return f"Auto-logged by TrackBear Watcher {SEND_ID_PREFIX}{send_id}]"

    def promote_due_to_inflight(self, *, force: bool = False) -> bool:
        """Promote any due pending buckets into persisted inflight tallies WITHOUT doing network I/O (R5)."""
        now = self.clock()
        interval_sec = max(60, self.config.interval_minutes * 60)
        if force:
            self._permanent_error_keys.clear()
            self._retry_after_ts.clear()
        elif "inflight" in self._permanent_error_keys or now < self._retry_after_ts.get("inflight", 0.0):
            return False

        grouped = self._group_pending_by_work()
        promoted_any = False
        for bkey, (work_id, entries) in list(grouped.items()):
            if not force:
                if bkey in self._permanent_error_keys or now < self._retry_after_ts.get(bkey, 0.0):
                    continue
                last_ts = self._last_log_ts.get(bkey)
                if last_ts is not None and (now - last_ts) < interval_sec:
                    continue
            if work_id is None:
                self._warn_once(
                    "no_project",
                    "Pending changes waiting: assign a TrackBear project in Settings or the Inspector.",
                )
                continue
            self._clear_warning("no_project")
            if not self.config.api_token.strip():
                self._warn_once(
                    "no_token",
                    "Cannot log pending changes: no TrackBear API key configured in Settings.",
                )
                continue
            self._clear_warning("no_token")

            agg: Dict[Tuple[str, str], int] = {}
            files_map: Dict[Tuple[str, str], Set[str]] = {}
            tags_map: Dict[Tuple[str, str], Set[str]] = {}
            sources_map: Dict[Tuple[str, str], List[dict]] = {}
            for entry in entries:
                dm = (entry.date, entry.measure)
                agg[dm] = agg.get(dm, 0) + entry.count
                files_map.setdefault(dm, set()).add(Path(entry.file).name)
                rule = self.config.get_rule_for_path(entry.file)
                tags_map.setdefault(dm, set()).update(rule.tags)
                sources_map.setdefault(dm, []).append(
                    {"file": entry.file, "date": entry.date, "measure": entry.measure, "count": entry.count}
                )

            promoted_ids = {id(e) for e in entries}
            self._pending = [e for e in self._pending if id(e) not in promoted_ids]
            for (tally_date, measure), total in agg.items():
                if total == 0:
                    continue
                send_id = uuid.uuid4().hex[:8]
                note = self._build_note(files_map[(tally_date, measure)], send_id)
                self._inflight.append(
                    InflightTally(
                        send_id=send_id,
                        work_id=work_id,
                        date=tally_date,
                        measure=measure,
                        count=total,
                        note=note,
                        tags=sorted(tags_map[(tally_date, measure)]),
                        needs_verify=False,
                        sources=sources_map[(tally_date, measure)],
                    )
                )
            promoted_any = True

        if promoted_any:
            self._persist_state()
        return bool(self._inflight)

    def snapshot_inflight(self) -> List[InflightTally]:
        """Return a shallow copy of current inflight tallies for a background HTTP worker (R5)."""
        return [
            InflightTally(
                send_id=t.send_id,
                work_id=t.work_id,
                date=t.date,
                measure=t.measure,
                count=t.count,
                note=t.note,
                tags=list(t.tags),
                needs_verify=t.needs_verify,
                sources=list(t.sources),
            )
            for t in self._inflight
        ]

    def execute_inflight_batch(self, batch: List[InflightTally]) -> dict:
        """Pure network step safe to run on a worker thread (R5, S6, S8, S9). Does not mutate engine state."""
        completed_ids: Set[str] = set()
        verified_ids: Set[str] = set()
        return_to_pending_ids: Set[str] = set()
        ambiguous_ids: Set[str] = set()
        stored_ids: Set[str] = set()
        logs: List[Tuple[str, str]] = []
        failed_err: Optional[TrackBearAPIError] = None
        current_send_id: Optional[str] = None

        try:
            client = self.client_factory(self.config)
            for tally in batch:
                current_send_id = tally.send_id
                marker = f"{SEND_ID_PREFIX}{tally.send_id}]"
                if tally.needs_verify:
                    try:
                        existing = client.list_tallies(work_id=tally.work_id, tally_date=tally.date)
                        if any(marker in str(t.get("note") or "") for t in existing):
                            logs.append(("info", f"Verified tally {marker} already recorded on TrackBear."))
                            verified_ids.add(tally.send_id)
                            stored_ids.add(tally.send_id)
                            completed_ids.add(tally.send_id)
                            continue
                        if tally.sources:
                            return_to_pending_ids.add(tally.send_id)
                            completed_ids.add(tally.send_id)
                            continue
                    except TrackBearAPIError as exc:
                        failed_err = exc
                        break

                try:
                    client.create_tally(
                        measure=tally.measure,
                        count=tally.count,
                        work_id=tally.work_id,
                        tally_date=tally.date,
                        note=tally.note,
                        tags=tally.tags,
                        set_total=False,
                    )
                    stored_ids.add(tally.send_id)
                    completed_ids.add(tally.send_id)
                    logs.append(
                        ("sync", f"Logged {tally.count:+d} {tally.measure} to project #{tally.work_id} ({tally.date})")
                    )
                except TrackBearAPIError as exc:
                    if exc.is_ambiguous:
                        ambiguous_ids.add(tally.send_id)
                    elif tally.sources:
                        # S6: definitely nothing stored (400/401/403/429/ConnectTimeout) -> return to pending
                        # so changing project redirects those unsent words cleanly
                        return_to_pending_ids.add(tally.send_id)
                        completed_ids.add(tally.send_id)
                    failed_err = exc
                    break
        except Exception as exc:
            # S9: never let an unexpected exception escape the worker thread; mark current tally ambiguous
            if current_send_id is not None:
                ambiguous_ids.add(current_send_id)
            failed_err = TrackBearAPIError(f"Unexpected error while sending: {exc}", is_ambiguous=True)

        return {
            "completed_ids": completed_ids,
            "verified_ids": verified_ids,
            "return_to_pending_ids": return_to_pending_ids,
            "ambiguous_ids": ambiguous_ids,
            "stored_ids": stored_ids,
            "logs": logs,
            "failed_err": failed_err,
        }

    def apply_inflight_result(self, result: dict) -> bool:
        """Apply worker-thread results strictly on the main thread (R5, S6, S8)."""
        now = self.clock()
        completed_ids: Set[str] = result["completed_ids"]
        return_to_pending_ids: Set[str] = result["return_to_pending_ids"]
        ambiguous_ids: Set[str] = result["ambiguous_ids"]
        stored_ids: Set[str] = result.get("stored_ids", set())
        failed_err: Optional[TrackBearAPIError] = result["failed_err"]

        for level, msg in result["logs"]:
            self._emit(level, msg)

        stored_any = False
        remaining: List[InflightTally] = []
        for tally in self._inflight:
            if tally.send_id in ambiguous_ids:
                tally.needs_verify = True
            if tally.send_id in completed_ids:
                if tally.send_id in return_to_pending_ids and tally.sources:
                    for src in tally.sources:
                        self._add_pending(
                            str(src["file"]),
                            str(src.get("date") or tally.date),
                            str(src.get("measure") or tally.measure),
                            int(src.get("count", 0)),
                        )
                elif tally.send_id in stored_ids:
                    stored_any = True
                    self._last_log_ts[self._bucket_key(tally.work_id)] = now
                    if tally.measure == "word" and tally.count != 0:
                        by_date = self.state.setdefault("logged_words_by_date", {})
                        by_date[tally.date] = int(by_date.get(tally.date, 0)) + tally.count
            else:
                remaining.append(tally)

        self._inflight = remaining
        # S8: only reset backoff when a tally was actually stored (or verified stored)
        if stored_any:
            self._permanent_error_keys.discard("inflight")
            self._retry_backoff_sec.pop("inflight", None)
            self._retry_after_ts.pop("inflight", None)
        if failed_err is not None:
            self._handle_send_error("inflight", failed_err, now)
        self._persist_state()
        return stored_any

    def _drain_inflight(self) -> bool:
        """Synchronous wrapper around execute_inflight_batch for tests & clean shutdown."""
        if not self._inflight:
            return False
        if not self.config.api_token.strip():
            self._warn_once("no_token", "Cannot log pending changes: no TrackBear API key configured in Settings.")
            return False
        self._clear_warning("no_token")
        result = self.execute_inflight_batch(self.snapshot_inflight())
        return self.apply_inflight_result(result)

    def _handle_send_error(self, key: str, exc: TrackBearAPIError, now: float) -> None:
        self._emit("error", f"Failed to log: {exc}")
        if exc.is_permanent:
            self._permanent_error_keys.add(key)
            self._emit("warn", "Auto-retry paused for this error until you update Settings or click Log Now.")
            return
        if exc.retry_after is not None:
            self._retry_after_ts[key] = now + max(10.0, exc.retry_after)
            return
        prev = self._retry_backoff_sec.get(key, 30.0)
        delay = min(prev * 2, 900.0)
        self._retry_backoff_sec[key] = delay
        self._retry_after_ts[key] = now + prev

    def flush_bucket(self, bkey: str, *, force: bool = False) -> bool:
        """Thin wrapper around promote_due_to_inflight + _drain_inflight (single code path)."""
        if not self.promote_due_to_inflight(force=force):
            return False
        return self._drain_inflight()

    # ── Status helpers for UI ─────────────────────────────────────────────────

    def get_pending_summary(self) -> Tuple[Dict[str, int], Optional[int]]:
        """Return aggregated pending + inflight counts and seconds until next auto-flush."""
        totals: Dict[str, int] = {}
        for entry in self._pending:
            if entry.count != 0:
                totals[entry.measure] = totals.get(entry.measure, 0) + entry.count
        for tally in self._inflight:
            if tally.count != 0:
                totals[tally.measure] = totals.get(tally.measure, 0) + tally.count

        if not totals:
            return {}, None

        soonest_remaining: Optional[int] = None
        now = self.clock()
        interval_sec = max(60, self.config.interval_minutes * 60)

        for bkey in self._group_pending_by_work().keys():
            last_ts = self._last_log_ts.get(bkey)
            rem = 0 if last_ts is None else max(0, int(interval_sec - (now - last_ts)))
            if soonest_remaining is None or rem < soonest_remaining:
                soonest_remaining = rem

        if self._inflight:
            retry_rem = max(0, int(self._retry_after_ts.get("inflight", 0.0) - now))
            if soonest_remaining is None or retry_rem < soonest_remaining:
                soonest_remaining = retry_rem

        return totals, soonest_remaining

    def get_today_word_counts(self) -> Tuple[int, int]:
        """Return (logged_today_words, pending_today_words) for the OLED desk display."""
        today = self.today_fn()
        logged = int(self.state.get("logged_words_by_date", {}).get(today, 0))
        pending = sum(
            e.count for e in self._pending if e.measure == "word" and e.date == today
        ) + sum(
            t.count for t in self._inflight if t.measure == "word" and t.date == today
        )
        return logged, pending

    def record_logged_words(self, tally_date: str, count: int) -> None:
        """U6: record Quick Log word tallies into the display's daily total."""
        if count == 0:
            return
        by_date = self.state.setdefault("logged_words_by_date", {})
        by_date[tally_date] = int(by_date.get(tally_date, 0)) + int(count)
        if tally_date == self.today_fn():
            self._last_word_activity_ts = self.clock()
        self._persist_state()

    def get_display_mode(self) -> str:
        """Return effective OLED display mode ('stats' or 'clock')."""
        override = getattr(self.config, "display_mode_override", "auto")
        if override in ("stats", "clock"):
            return override
        idle_sec = max(60, int(self.config.display_idle_minutes) * 60)
        if (self.clock() - self._last_word_activity_ts) >= idle_sec:
            return "clock"
        return "stats"

    def consume_goal_celebration(self) -> bool:
        """Return True once per day the first time today's total reaches daily_word_goal."""
        today = self.today_fn()
        if self.state.get("celebrated_date") == today:
            return False
        logged, pending = self.get_today_word_counts()
        goal = max(1, int(self.config.daily_word_goal))
        if (logged + pending) >= goal:
            self.state["celebrated_date"] = today
            self._persist_state()
            return True
        return False

    def get_project_title(self, work_id: Optional[int]) -> str:
        if work_id is None:
            return "(Unassigned)"
        for proj in self.config.cached_projects:
            if proj.get("id") == work_id:
                return str(proj.get("title") or f"Project #{work_id}")
        return f"Project #{work_id} (not found)"
