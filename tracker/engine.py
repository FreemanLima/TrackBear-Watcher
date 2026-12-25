"""Core tracking engine: file scanning, baseline management, and hybrid save+timer flushing."""

from __future__ import annotations

import fnmatch
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from tracker.config import AppConfig, ConfigStore
from tracker.counters import count_file_metrics
from tracker.trackbear_api import TrackBearAPIError, TrackBearClient


@dataclass
class PendingBucket:
    """Accumulated unsent deltas for a single TrackBear project."""

    work_id: Optional[int]
    counts: Dict[str, int] = field(default_factory=dict)
    files: Set[str] = field(default_factory=set)
    tags: Set[str] = field(default_factory=set)
    first_change_ts: Optional[float] = None


class TrackerEngine:
    def __init__(
        self,
        store: ConfigStore,
        on_log: Optional[Callable[[str, str], None]] = None,
        client_factory: Optional[Callable[[AppConfig], TrackBearClient]] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.config: AppConfig = store.load_config()
        self.state: dict = store.load_state()
        self.on_log = on_log or (lambda level, msg: None)
        self.client_factory = client_factory or (
            lambda cfg: TrackBearClient(cfg.api_token, cfg.api_base_url)
        )
        self.clock = clock
        self.paused = False

        # In-memory cache of last known mtimes for change detection
        self._mtimes: Dict[str, float] = {}
        # Pending buckets keyed by stringified work_id ("none" if unset)
        self._pending: Dict[str, PendingBucket] = {}
        self._last_log_ts: Dict[str, float] = {}
        self._retry_after_ts: Dict[str, float] = {}
        self._restore_runtime_state()
        self._refresh_mtimes()

    def _emit(self, level: str, message: str) -> None:
        self.on_log(level, message)

    @staticmethod
    def _bucket_key(work_id: Optional[int]) -> str:
        return str(work_id) if work_id is not None else "none"

    @staticmethod
    def _norm(path: str) -> str:
        return os.path.normpath(path)

    def _norm_key(self, path: str) -> str:
        return os.path.normcase(os.path.normpath(path))

    def _restore_runtime_state(self) -> None:
        for k, v in self.state.get("last_log_ts", {}).items():
            try:
                self._last_log_ts[str(k)] = float(v)
            except (TypeError, ValueError):
                pass
        for k, raw in self.state.get("pending", {}).items():
            if not isinstance(raw, dict):
                continue
            counts = {m: int(c) for m, c in raw.get("counts", {}).items() if int(c) != 0}
            if not counts:
                continue
            wid = raw.get("work_id")
            self._pending[str(k)] = PendingBucket(
                work_id=int(wid) if wid is not None else None,
                counts=counts,
                files=set(raw.get("files", [])),
                tags=set(raw.get("tags", [])),
                first_change_ts=raw.get("first_change_ts"),
            )

    def _persist_state(self) -> None:
        self.state["last_log_ts"] = dict(self._last_log_ts)
        self.state["pending"] = {
            k: {
                "work_id": b.work_id,
                "counts": dict(b.counts),
                "files": sorted(b.files),
                "tags": sorted(b.tags),
                "first_change_ts": b.first_change_ts,
            }
            for k, b in self._pending.items()
            if any(v != 0 for v in b.counts.values())
        }
        self.store.save_state(self.state)

    def save_config(self) -> None:
        self.store.save_config(self.config)

    # ── Ignore / extension helpers ────────────────────────────────────────────

    def is_ignored_name(self, name: str) -> bool:
        return any(fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(name.lower(), pat.lower()) for pat in self.config.ignore_patterns)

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

    def _measure_file(self, path: str) -> Dict[str, int]:
        return count_file_metrics(
            path,
            strip_latex_commands=self.config.strip_latex_commands,
            strip_latex_math=self.config.strip_latex_math,
        )

    def set_file_tracked(self, path: str, tracked: bool, *, baseline_now: bool = True) -> None:
        norm = self._norm(path)
        key = self._norm_key(norm)
        existing_map = {self._norm_key(p): p for p in self.config.tracked_files}

        if tracked:
            if key not in existing_map:
                self.config.tracked_files.append(norm)
            if baseline_now or key not in self.state["baselines"]:
                self.rebaseline_file(norm, silent=True)
        else:
            self.config.tracked_files = [
                p for p in self.config.tracked_files if self._norm_key(p) != key
            ]
            self._mtimes.pop(key, None)

        self.save_config()
        self._persist_state()

    def set_files_tracked_bulk(self, paths: List[str], tracked: bool) -> None:
        existing_map = {self._norm_key(p): p for p in self.config.tracked_files}
        changed = 0
        for path in paths:
            norm = self._norm(path)
            key = self._norm_key(norm)
            if tracked:
                if key not in existing_map:
                    self.config.tracked_files.append(norm)
                    existing_map[key] = norm
                    self.rebaseline_file(norm, silent=True)
                    changed += 1
            else:
                if key in existing_map:
                    existing_map.pop(key)
                    self._mtimes.pop(key, None)
                    changed += 1
        if not tracked:
            self.config.tracked_files = list(existing_map.values())
        self.save_config()
        self._persist_state()
        if changed:
            action = "Enabled tracking" if tracked else "Disabled tracking"
            self._emit("info", f"{action} for {changed} file(s).")

    def rebaseline_file(self, path: str, *, silent: bool = False) -> Dict[str, int]:
        norm = self._norm(path)
        key = self._norm_key(norm)
        metrics = self._measure_file(norm)
        self.state["baselines"][key] = metrics
        try:
            self._mtimes[key] = os.path.getmtime(norm)
        except OSError:
            pass
        self._persist_state()
        if not silent:
            self._emit("info", f"Re-baselined {Path(norm).name} ({metrics.get('word', 0)} words).")
        return metrics

    def get_baseline(self, path: str) -> Optional[Dict[str, int]]:
        return self.state["baselines"].get(self._norm_key(path))

    def _refresh_mtimes(self) -> None:
        for p in self.config.tracked_files:
            key = self._norm_key(p)
            try:
                self._mtimes[key] = os.path.getmtime(p)
            except OSError:
                pass

    # ── Change detection & hybrid throttle ────────────────────────────────────

    def check_for_changes(self) -> int:
        """Scan tracked files for mtime changes and process any saved files."""
        if self.paused:
            return 0
        changed_count = 0
        for p in list(self.config.tracked_files):
            norm = self._norm(p)
            key = self._norm_key(norm)
            try:
                mtime = os.path.getmtime(norm)
            except OSError:
                continue
            prev_mtime = self._mtimes.get(key)
            if prev_mtime is None:
                self._mtimes[key] = mtime
                continue
            if mtime > prev_mtime:
                self._mtimes[key] = mtime
                if self.handle_file_saved(norm):
                    changed_count += 1
        return changed_count

    def handle_file_saved(self, path: str) -> bool:
        """Process a save event for a tracked file. Returns True if any delta queued."""
        if self.paused:
            return False
        norm = self._norm(path)
        key = self._norm_key(norm)
        if key not in self.tracked_file_set():
            return False

        new_metrics = self._measure_file(norm)
        prev_metrics = self.state["baselines"].get(key)
        if prev_metrics is None:
            # First time seeing this file: set baseline instead of logging everything
            self.state["baselines"][key] = new_metrics
            self._persist_state()
            self._emit("info", f"Set initial baseline for {Path(norm).name} ({new_metrics.get('word', 0)} words).")
            return False

        # Compute deltas for enabled document-based measures
        deltas: Dict[str, int] = {}
        for measure in self.config.enabled_measures:
            if measure == "time":
                continue
            delta = new_metrics.get(measure, 0) - prev_metrics.get(measure, 0)
            if delta != 0:
                deltas[measure] = delta

        # Always advance baseline so subsequent saves are accurate
        self.state["baselines"][key] = new_metrics

        if not deltas:
            self._persist_state()
            return False

        rule = self.config.get_rule_for_path(norm)
        bkey = self._bucket_key(rule.work_id)
        now = self.clock()

        bucket = self._pending.get(bkey)
        if bucket is None:
            bucket = PendingBucket(work_id=rule.work_id, first_change_ts=now)
            self._pending[bkey] = bucket
        elif bucket.first_change_ts is None:
            bucket.first_change_ts = now

        for measure, delta in deltas.items():
            bucket.counts[measure] = bucket.counts.get(measure, 0) + delta
        bucket.files.add(Path(norm).name)
        bucket.tags.update(rule.tags)

        # Clean up zeroed-out measures (e.g., user typed 10 words then deleted them)
        bucket.counts = {m: c for m, c in bucket.counts.items() if c != 0}
        if not bucket.counts:
            self._pending.pop(bkey, None)
            self._persist_state()
            return False

        summary = ", ".join(f"{c:+d} {m}" for m, c in deltas.items())
        self._emit("save", f"Saved {Path(norm).name}: {summary}")

        interval_sec = max(60, self.config.interval_minutes * 60)
        last_ts = self._last_log_ts.get(bkey)

        if last_ts is None or (now - last_ts) >= interval_sec:
            self._persist_state()
            self.flush_bucket(bkey)
        else:
            self._persist_state()
        return True

    def tick(self) -> List[str]:
        """Run periodic check: detect saves and flush any buckets past the interval mark."""
        self.check_for_changes()
        flushed: List[str] = []
        now = self.clock()
        interval_sec = max(60, self.config.interval_minutes * 60)

        for bkey in list(self._pending.keys()):
            retry_at = self._retry_after_ts.get(bkey, 0.0)
            if now < retry_at:
                continue
            last_ts = self._last_log_ts.get(bkey)
            if last_ts is None or (now - last_ts) >= interval_sec:
                if self.flush_bucket(bkey):
                    flushed.append(bkey)
        return flushed

    def flush_all(self) -> int:
        """Immediately flush all pending buckets regardless of timer."""
        count = 0
        for bkey in list(self._pending.keys()):
            if self.flush_bucket(bkey):
                count += 1
        return count

    def flush_bucket(self, bkey: str) -> bool:
        """Send all pending metrics for a single project bucket to TrackBear."""
        bucket = self._pending.get(bkey)
        if not bucket or not any(v != 0 for v in bucket.counts.values()):
            self._pending.pop(bkey, None)
            self._persist_state()
            return False

        if bucket.work_id is None:
            self._emit(
                "warn",
                "Cannot log pending changes: no TrackBear project assigned. Set one in Settings or the Inspector.",
            )
            return False

        if not self.config.api_token.strip():
            self._emit(
                "warn",
                "Cannot log pending changes: no TrackBear API key configured in Settings.",
            )
            return False

        client = self.client_factory(self.config)
        now = self.clock()

        to_send: Dict[str, int] = dict(bucket.counts)
        if "time" in self.config.enabled_measures and bucket.first_change_ts is not None:
            elapsed_min = max(1, round((now - bucket.first_change_ts) / 60))
            to_send["time"] = elapsed_min

        file_list = sorted(bucket.files)
        note_files = ", ".join(file_list[:4])
        if len(file_list) > 4:
            note_files += f" (+{len(file_list) - 4} more)"
        note = f"Auto-logged: {note_files}" if note_files else "Auto-logged by TrackBear Watcher"
        tags = sorted(bucket.tags)

        sent_any = False
        remaining: Dict[str, int] = {}

        for measure, value in to_send.items():
            if value == 0:
                continue
            try:
                client.create_tally(
                    measure=measure,
                    count=value,
                    work_id=bucket.work_id,
                    note=note,
                    tags=tags,
                    set_total=False,
                )
                sent_any = True
                self._emit("sync", f"Logged {value:+d} {measure} to project #{bucket.work_id} ({note_files})")
            except TrackBearAPIError as exc:
                self._emit("error", f"Failed to log {measure}: {exc}")
                if measure != "time":
                    remaining[measure] = value

        if remaining:
            bucket.counts = remaining
            self._pending[bkey] = bucket
            # Back off 60s before auto-retrying so we don't spam the API on errors
            self._retry_after_ts[bkey] = now + 60.0
        else:
            self._pending.pop(bkey, None)
            self._retry_after_ts.pop(bkey, None)

        if sent_any:
            self._last_log_ts[bkey] = now

        self._persist_state()
        return sent_any

    # ── Status helpers for UI ─────────────────────────────────────────────────

    def get_pending_summary(self) -> Tuple[Dict[str, int], Optional[int]]:
        """Return aggregated pending counts and seconds until the next auto-flush."""
        totals: Dict[str, int] = {}
        soonest_remaining: Optional[int] = None
        now = self.clock()
        interval_sec = max(60, self.config.interval_minutes * 60)

        for bkey, bucket in self._pending.items():
            for m, c in bucket.counts.items():
                if c != 0:
                    totals[m] = totals.get(m, 0) + c
            last_ts = self._last_log_ts.get(bkey)
            if last_ts is None:
                rem = 0
            else:
                rem = max(0, int(interval_sec - (now - last_ts)))
            if soonest_remaining is None or rem < soonest_remaining:
                soonest_remaining = rem

        return totals, soonest_remaining

    def get_project_title(self, work_id: Optional[int]) -> str:
        if work_id is None:
            return "(Unassigned)"
        for proj in self.config.cached_projects:
            if proj.get("id") == work_id:
                return str(proj.get("title") or f"Project #{work_id}")
        return f"Project #{work_id}"
