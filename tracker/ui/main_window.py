"""Main TrackBear Watcher window with tri-state folder tree and live status bar."""

from __future__ import annotations

from datetime import datetime
import logging
from pathlib import Path
from typing import Dict, List, Optional, Set

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QSystemTrayIcon,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from tracker import APP_NAME
from tracker.config import get_resource_path
from tracker.engine import TrackerEngine
from tracker.http_display import HttpDisplayServer
from tracker.serial_display import SerialDisplaySender
from tracker.ui.help_banner import HelpBanner
from tracker.ui.quick_log import QuickLogDialog
from tracker.ui.settings_tab import SettingsTab
from tracker.ui.theme import get_stylesheet

ROLE_PATH = Qt.ItemDataRole.UserRole
ROLE_IS_DIR = Qt.ItemDataRole.UserRole + 1


class _FlushWorker(QObject):
    finished = Signal(dict)

    def __init__(self, engine: TrackerEngine, batch: list) -> None:
        super().__init__()
        self._engine = engine
        self._batch = batch
        self.last_result: Optional[dict] = None

    def run(self) -> None:
        try:
            result = self._engine.execute_inflight_batch(self._batch)
        except Exception as exc:
            from tracker.trackbear_api import TrackBearAPIError

            # S9: always emit finished even on unexpected exceptions
            result = {
                "completed_ids": set(),
                "verified_ids": set(),
                "return_to_pending_ids": set(),
                "ambiguous_ids": {t.send_id for t in self._batch},
                "stored_ids": set(),
                "logs": [],
                "failed_err": TrackBearAPIError(f"Unexpected worker error: {exc}", is_ambiguous=True),
            }
        self.last_result = result
        self.finished.emit(result)


class _NewFilesDialog(QDialog):
    """S5: single batch dialog listing all newly discovered files with checkboxes."""

    def __init__(self, items: List[tuple[str, dict]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Files Found")
        self.setMinimumWidth(460)
        self._items = items

        layout = QVBoxLayout(self)
        intro = QLabel(
            f"Found {len(items)} new non-empty file(s) inside tracked folders.\n"
            "Check any files whose existing words should be counted as newly written "
            "(leave unchecked if pasted or imported):"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.list_widget = QListWidget()
        for path, metrics in items:
            words = metrics.get("word", 0)
            li = QListWidgetItem(f"{Path(path).name} ({words} words)  —  {Path(path).parent}")
            li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            li.setCheckState(Qt.CheckState.Unchecked)
            self.list_widget.addItem(li)
        layout.addWidget(self.list_widget)

        btn_row = QHBoxLayout()
        sel_all = QPushButton("Select All")
        sel_none = QPushButton("Select None")
        sel_all.clicked.connect(lambda: self._set_all(Qt.CheckState.Checked))
        sel_none.clicked.connect(lambda: self._set_all(Qt.CheckState.Unchecked))
        btn_row.addWidget(sel_all)
        btn_row.addWidget(sel_none)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Apply")
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    def _set_all(self, state: Qt.CheckState) -> None:
        for i in range(self.list_widget.count()):
            self.list_widget.item(i).setCheckState(state)

    def selected_items(self) -> List[tuple[str, dict]]:
        return [
            self._items[i]
            for i in range(self.list_widget.count())
            if self.list_widget.item(i).checkState() == Qt.CheckState.Checked
        ]


class MainWindow(QMainWindow):
    def __init__(self, engine: TrackerEngine, logger: Optional[logging.Logger] = None) -> None:
        super().__init__()
        self.engine = engine
        self._logger = logger
        self._updating_tree = False
        self._selected_path: Optional[str] = None
        self._selected_is_dir = False
        self._quitting = False
        self._flushed_on_exit = False
        self._shown_tray_notice = False
        self._app_icon: Optional[QIcon] = None
        self._flush_thread: Optional[QThread] = None
        self._flush_worker: Optional[_FlushWorker] = None
        self._serial_display = SerialDisplaySender(on_log=self.append_log)
        self._http_display = HttpDisplayServer(self._get_display_stats)

        self.setWindowTitle(APP_NAME)
        self.resize(980, 660)
        self.setMinimumSize(780, 520)

        icon_path = get_resource_path("assets/bear_logo.ico")
        if not icon_path.exists():
            icon_path = get_resource_path("assets/bear_logo.png")
        if icon_path.exists():
            self._app_icon = QIcon(str(icon_path))
            self.setWindowIcon(self._app_icon)

        self._build_ui()
        self._setup_tray()
        self._apply_theme(self.engine.config.theme)
        self.rebuild_tree()
        self._refresh_status_bar()

        # Connect engine logs to UI activity pane
        self.engine.on_log = self.append_log
        # R10: surface any config/state load warning once the UI log is connected
        if self.engine.store.load_warning:
            self.append_log("warn", self.engine.store.load_warning)
        if self.engine.paused:
            self._sync_paused_ui()
        self._sync_oled_ui()
        self._sync_http_display()
        self.append_log("info", "TrackBear Watcher ready. Add a folder and check files to start tracking.")

        # 2-second lightweight tick for save detection + auto-flush countdown
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # ── Top Status Bar Card ───────────────────────────────────────────────
        status_card = QFrame()
        status_card.setObjectName("Card")
        sc_layout = QHBoxLayout(status_card)
        sc_layout.setContentsMargins(14, 10, 14, 10)
        sc_layout.setSpacing(12)

        logo_lbl = QLabel()
        logo_path = get_resource_path("assets/bear_logo.png")
        if logo_path.exists():
            pm = QPixmap(str(logo_path)).scaled(
                38, 38, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            logo_lbl.setPixmap(pm)
            logo_lbl.setFixedSize(40, 40)
            sc_layout.addWidget(logo_lbl)

        left_status = QVBoxLayout()
        left_status.setSpacing(2)
        title_row = QHBoxLayout()
        title_lbl = QLabel(APP_NAME)
        title_lbl.setObjectName("Title")
        self.status_badge = QLabel("● Watching")
        self.status_badge.setObjectName("StatusWatching")
        title_row.addWidget(title_lbl)
        title_row.addWidget(self.status_badge)
        title_row.addStretch(1)

        self.pending_label = QLabel("No pending changes.")
        self.pending_label.setObjectName("Muted")
        left_status.addLayout(title_row)
        left_status.addWidget(self.pending_label)

        sc_layout.addLayout(left_status, 1)

        self.help_btn = QPushButton("? Tips")
        self.help_btn.setToolTip("Show or hide the inline setup tips on each tab")
        self.help_btn.clicked.connect(self._show_all_tips)
        self.oled_btn = QPushButton("OLED: On")
        self.oled_btn.setToolTip("Turn the ESP32-C3 OLED screen on or off")
        self.oled_btn.clicked.connect(self._toggle_oled_screen)
        self.oled_mode_btn = QPushButton("Mode: Auto")
        self.oled_mode_btn.setToolTip("Cycle OLED mode: Auto (stats/15m idle cat) → Stats → Clock/Cat")
        self.oled_mode_btn.clicked.connect(self._cycle_oled_mode)
        self.quick_log_btn = QPushButton("+ Quick Log")
        self.quick_log_btn.clicked.connect(self._open_quick_log)
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.flush_btn = QPushButton("Log Now")
        self.flush_btn.setObjectName("Primary")
        self.flush_btn.clicked.connect(self._manual_flush)

        sc_layout.addWidget(self.help_btn)
        sc_layout.addWidget(self.oled_btn)
        sc_layout.addWidget(self.oled_mode_btn)
        sc_layout.addWidget(self.quick_log_btn)
        sc_layout.addWidget(self.pause_btn)
        sc_layout.addWidget(self.flush_btn)

        root.addWidget(status_card)

        # ── Tabs ──────────────────────────────────────────────────────────────
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_files_tab(), "Files")
        self.tabs.addTab(self._build_activity_tab(), "Activity")
        self.settings_tab = SettingsTab(self.engine)
        self.settings_tab.settings_saved.connect(self._on_settings_saved)
        self.settings_tab.theme_changed.connect(self._apply_theme)
        self.tabs.addTab(self.settings_tab, "Settings")

        root.addWidget(self.tabs, 1)

    def _build_files_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(10)

        self.files_help_banner = HelpBanner(
            "<b>How tracking works:</b> Click <b>+ Add Folder</b> to attach your thesis or Obsidian folder, "
            "then check the files/folders you want tracked. Existing files start at their current word count "
            "as a <b>baseline</b> so nothing old gets logged. Select any item to assign a TrackBear project "
            "or optional tags, or click <b>Re-baseline Selected</b> after pasting text you didn't write."
        )
        layout.addWidget(self.files_help_banner)

        # Toolbar
        toolbar = QHBoxLayout()
        self.add_folder_btn = QPushButton("+ Add Folder")
        self.add_folder_btn.setObjectName("Primary")
        self.add_folder_btn.clicked.connect(self._add_folder)
        self.remove_folder_btn = QPushButton("Remove Root Folder")
        self.remove_folder_btn.clicked.connect(self._remove_selected_root)
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.rebuild_tree)
        self.tracked_count_lbl = QLabel("0 tracked")
        self.tracked_count_lbl.setObjectName("Muted")

        toolbar.addWidget(self.add_folder_btn)
        toolbar.addWidget(self.remove_folder_btn)
        toolbar.addWidget(self.refresh_btn)
        toolbar.addStretch(1)
        toolbar.addWidget(self.tracked_count_lbl)
        layout.addLayout(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Tree view
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["File / Folder", "Project", "Baseline Words"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(self._on_tree_item_changed)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection_changed)
        splitter.addWidget(self.tree)

        # Inspector Card
        self.inspector = QFrame()
        self.inspector.setObjectName("Card")
        self.inspector.setMinimumWidth(250)
        self.inspector.setMaximumWidth(320)
        insp_layout = QVBoxLayout(self.inspector)
        insp_layout.setContentsMargins(14, 14, 14, 14)
        insp_layout.setSpacing(10)

        insp_title = QLabel("Selection")
        insp_title.setStyleSheet("font-weight: 600; font-size: 14px;")
        self.insp_path_lbl = QLabel("Select a folder or file to assign a TrackBear project or tags.")
        self.insp_path_lbl.setWordWrap(True)
        self.insp_path_lbl.setObjectName("Muted")

        form = QFormLayout()
        form.setSpacing(8)
        self.insp_project_combo = QComboBox()
        self.insp_tags_edit = QLineEdit()
        self.insp_tags_edit.setPlaceholderText("inherit default")
        form.addRow("Project:", self.insp_project_combo)
        form.addRow("Tags:", self.insp_tags_edit)

        self.apply_rule_btn = QPushButton("Apply Rule")
        self.apply_rule_btn.clicked.connect(self._apply_inspector_rule)
        self.rebaseline_btn = QPushButton("Re-baseline Selected")
        self.rebaseline_btn.setToolTip(
            "Reset the saved baseline to the current word count (useful after pasting or importing text)."
        )
        self.rebaseline_btn.clicked.connect(self._rebaseline_selected)

        insp_layout.addWidget(insp_title)
        insp_layout.addWidget(self.insp_path_lbl)
        insp_layout.addLayout(form)
        insp_layout.addWidget(self.apply_rule_btn)
        insp_layout.addWidget(self.rebaseline_btn)
        insp_layout.addStretch(1)

        hint = QLabel(
            "Tip: Check or uncheck a folder to enable or ignore everything inside it. "
            "Existing files start from their current word count as baseline."
        )
        hint.setWordWrap(True)
        hint.setObjectName("Muted")
        insp_layout.addWidget(hint)

        splitter.addWidget(self.inspector)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, 1)

        self._refresh_inspector_projects()
        return tab

    def _build_activity_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)

        self.activity_help_banner = HelpBanner(
            "<b>Activity log:</b> Every detected save, auto-logged tally, and error appears here. "
            "Saves made within your log interval are grouped under <b>Pending</b> in the top bar "
            "and automatically sent once the timer expires (or immediately when you click <b>Log Now</b>)."
        )
        layout.addWidget(self.activity_help_banner)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Recent Saves & TrackBear Syncs"))
        bar.addStretch(1)
        clear_btn = QPushButton("Clear Log")
        clear_btn.clicked.connect(lambda: self.log_view.clear())
        bar.addWidget(clear_btn)
        layout.addLayout(bar)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(1000)
        layout.addWidget(self.log_view, 1)
        return tab

    # ── Theme & Logging ───────────────────────────────────────────────────────

    def _apply_theme(self, theme: str) -> None:
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_stylesheet(theme))

    def append_log(self, level: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        tag = level.upper()
        self.log_view.appendPlainText(f"[{ts}] [{tag}] {message}")
        if self._logger is not None:
            log_fn = self._logger.error if level == "error" else (
                self._logger.warning if level == "warn" else self._logger.info
            )
            log_fn("[%s] %s", tag, message)

    # ── Timer & Actions ───────────────────────────────────────────────────────

    def _start_async_flush(self, *, force: bool = False) -> bool:
        """R5: run TrackBear HTTP calls on a worker thread so the window never freezes."""
        if self._flush_thread is not None and self._flush_thread.isRunning():
            return False
        if not self.engine.promote_due_to_inflight(force=force):
            return False
        batch = self.engine.snapshot_inflight()
        if not batch or not self.engine.config.api_token.strip():
            return False

        thread = QThread(self)
        worker = _FlushWorker(self.engine, batch)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_async_flush_finished)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_flush_thread)
        self._flush_thread = thread
        self._flush_worker = worker
        thread.start()
        return True

    def _clear_flush_thread(self) -> None:
        self._flush_thread = None
        self._flush_worker = None

    def _on_async_flush_finished(self, result: dict) -> None:
        self.engine.apply_inflight_result(result)
        self._refresh_status_bar()
        self._push_serial_display()
        self.rebuild_tree()

    def _push_serial_display(self, *, force: bool = False) -> None:
        cfg = self.engine.config
        logged_today, pending_today = self.engine.get_today_word_counts()
        celebrate = self.engine.consume_goal_celebration() if cfg.serial_enabled else False
        self._serial_display.send(
            enabled=cfg.serial_enabled,
            port=cfg.serial_port,
            today_words=logged_today + pending_today,
            pending_words=pending_today,
            daily_goal=cfg.daily_word_goal,
            paused=self.engine.paused,
            screen_on=cfg.display_screen_on,
            brightness_pct=cfg.display_brightness,
            mode=self.engine.get_display_mode(),
            celebrate=celebrate,
            force=force,
        )

    def _sync_oled_ui(self) -> None:
        cfg = self.engine.config
        show = bool(cfg.serial_enabled)
        is_on = bool(cfg.display_screen_on)
        mode_ov = getattr(cfg, "display_mode_override", "auto")
        mode_label = mode_ov.capitalize()
        self.oled_btn.setVisible(show)
        self.oled_btn.setText("OLED: On" if is_on else "OLED: Off")
        self.oled_mode_btn.setVisible(show)
        self.oled_mode_btn.setText(f"Mode: {mode_label}")
        if self._tray_oled_action is not None:
            self._tray_oled_action.setVisible(show)
            self._tray_oled_action.setText("Turn OLED Off" if is_on else "Turn OLED On")
        if self._tray_oled_mode_action is not None:
            self._tray_oled_mode_action.setVisible(show)
            self._tray_oled_mode_action.setText(f"OLED Mode: {mode_label}")

    def _toggle_oled_screen(self) -> None:
        cfg = self.engine.config
        cfg.display_screen_on = not cfg.display_screen_on
        self.engine.save_config()
        self._sync_oled_ui()
        self._push_serial_display(force=True)
        self.append_log("info", f"OLED screen turned {'ON' if cfg.display_screen_on else 'OFF'}.")

    def _cycle_oled_mode(self) -> None:
        order = ("auto", "stats", "clock")
        cfg = self.engine.config
        cur = getattr(cfg, "display_mode_override", "auto")
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "auto"
        cfg.display_mode_override = nxt
        self.engine.save_config()
        self._sync_oled_ui()
        self._push_serial_display(force=True)
        self.append_log("info", f"OLED display mode set to {nxt.capitalize()}.")

    def _prompt_newly_discovered(self) -> None:
        if not self.engine.newly_discovered:
            return
        batch = list(self.engine.newly_discovered)
        self.engine.newly_discovered.clear()
        dlg = _NewFilesDialog(batch, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            for path, metrics in dlg.selected_items():
                self.engine.count_existing_for_new_file(path, metrics)

    def _on_tick(self) -> None:
        now = self.engine.clock()
        if not self.engine.paused and (now - self.engine._last_folder_scan_ts) >= 10.0:
            self.engine._last_folder_scan_ts = now
            added = self.engine.discover_new_files()
            if added:
                self.rebuild_tree()
            if self.engine.newly_discovered:
                self._prompt_newly_discovered()
        self.engine.check_for_changes(require_settle=True)
        self._start_async_flush(force=False)
        self._refresh_status_bar()
        self._push_serial_display()

    def _sync_paused_ui(self) -> None:
        if self.engine.paused:
            self.status_badge.setText("● Paused")
            self.status_badge.setObjectName("StatusPaused")
            self.pause_btn.setText("Resume")
            if self._tray_pause_action is not None:
                self._tray_pause_action.setText("Resume Tracking")
        else:
            self.status_badge.setText("● Watching")
            self.status_badge.setObjectName("StatusWatching")
            self.pause_btn.setText("Pause")
            if self._tray_pause_action is not None:
                self._tray_pause_action.setText("Pause Tracking")
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)
        self._update_tray_tooltip()

    def _toggle_pause(self) -> None:
        self.engine.set_paused(not self.engine.paused)
        self._sync_paused_ui()
        self._push_serial_display()
        self.rebuild_tree()

    def _manual_flush(self) -> None:
        self.engine.check_for_changes(require_settle=False)
        started = self._start_async_flush(force=True)
        if not started:
            totals, _ = self.engine.get_pending_summary()
            if not totals:
                self.append_log("info", "Nothing pending to log right now.")
        self._refresh_status_bar()
        self.rebuild_tree()

    def _show_all_tips(self) -> None:
        banners = [
            self.files_help_banner,
            self.activity_help_banner,
            self.settings_tab.help_banner,
        ]
        show = any(b.isHidden() for b in banners)
        for b in banners:
            b.setVisible(show)

    def _open_quick_log(self) -> None:
        dlg = QuickLogDialog(self.engine, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._push_serial_display(force=True)

    def _get_display_stats(self) -> dict:
        logged_today, pending_today = self.engine.get_today_word_counts()
        return {
            "today": max(0, logged_today + pending_today),
            "pending": int(pending_today),
            "goal": max(1, int(self.engine.config.daily_word_goal)),
            "paused": bool(self.engine.paused),
        }

    def _sync_http_display(self) -> None:
        cfg = self.engine.config
        if cfg.wifi_display_enabled:
            ok, msg = self._http_display.start(cfg.wifi_display_port)
            self.append_log("info" if ok else "warn", msg)
        else:
            self._http_display.stop()

    def _on_settings_saved(self) -> None:
        self._refresh_inspector_projects()
        self.rebuild_tree()
        self._refresh_status_bar()
        self._sync_oled_ui()
        self._sync_http_display()
        self._push_serial_display(force=True)

    def _refresh_status_bar(self) -> None:
        totals, rem = self.engine.get_pending_summary()
        if not totals:
            self.pending_label.setText(
                f"No pending changes • Auto-logs every {self.engine.config.interval_minutes} min on save"
            )
            self._update_tray_tooltip()
            return
        parts = ", ".join(f"{c:+d} {m}" for m, c in sorted(totals.items()))
        if rem is None or rem <= 0:
            timer_txt = "ready to log"
        else:
            mins, secs = divmod(rem, 60)
            timer_txt = f"auto-logs in {mins}:{secs:02d}"
        self.pending_label.setText(f"Pending: {parts} • {timer_txt}")
        self._update_tray_tooltip()

    # ── Folder Tree Management ────────────────────────────────────────────────

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Writing Folder")
        if not folder:
            return
        norm = str(Path(folder))
        if norm not in self.engine.config.root_folders:
            self.engine.config.root_folders.append(norm)
            self.engine.save_config()
            self.engine.seed_known_files([norm])
            self.append_log("info", f"Attached folder: {norm}")
        self.rebuild_tree()

    def _remove_selected_root(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            return
        while item.parent() is not None:
            item = item.parent()
        root_path = item.data(0, ROLE_PATH)
        if root_path in self.engine.config.root_folders:
            self.engine.remove_root_folder(root_path)
            self.rebuild_tree()

    def _collect_expanded_paths(self, item: QTreeWidgetItem, out: Set[str]) -> None:
        if item.isExpanded():
            p = item.data(0, ROLE_PATH)
            if p:
                out.add(str(p))
        for i in range(item.childCount()):
            self._collect_expanded_paths(item.child(i), out)

    def _restore_expanded_and_selection(
        self, item: QTreeWidgetItem, expanded: Set[str], selected: Optional[str]
    ) -> None:
        p = item.data(0, ROLE_PATH)
        p_str = str(p) if p else ""
        if p_str in expanded:
            item.setExpanded(True)
        if selected and p_str == selected:
            self.tree.setCurrentItem(item)
        for i in range(item.childCount()):
            self._restore_expanded_and_selection(item.child(i), expanded, selected)

    def rebuild_tree(self) -> None:
        # L5: preserve expanded folders and selection across tree refreshes
        expanded_paths: Set[str] = set()
        for i in range(self.tree.topLevelItemCount()):
            self._collect_expanded_paths(self.tree.topLevelItem(i), expanded_paths)
        cur_item = self.tree.currentItem()
        selected_path = str(cur_item.data(0, ROLE_PATH)) if cur_item is not None else self._selected_path
        first_load = self.tree.topLevelItemCount() == 0

        self._updating_tree = True
        self.tree.clear()

        tracked = self.engine.tracked_file_set()
        for root_path in self.engine.config.root_folders:
            root = Path(root_path)
            root_item = QTreeWidgetItem([root.name or root_path, "", ""])
            root_item.setToolTip(0, root_path)
            root_item.setData(0, ROLE_PATH, root_path)
            root_item.setData(0, ROLE_IS_DIR, True)
            root_item.setFlags(root_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)

            rule = self.engine.config.get_rule_for_path(root_path)
            root_item.setText(1, self.engine.get_project_title(rule.work_id))

            files = self.engine.scan_folder(root_path)
            dir_items: Dict[Path, QTreeWidgetItem] = {root: root_item}

            for fpath in files:
                # Ensure parent dir nodes exist
                rel_parts = fpath.relative_to(root).parts[:-1]
                cur_dir = root
                parent_item = root_item
                for part in rel_parts:
                    cur_dir = cur_dir / part
                    if cur_dir not in dir_items:
                        d_item = QTreeWidgetItem([part, "", ""])
                        d_item.setData(0, ROLE_PATH, str(cur_dir))
                        d_item.setData(0, ROLE_IS_DIR, True)
                        d_item.setFlags(d_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        d_rule = self.engine.config.get_rule_for_path(str(cur_dir))
                        d_item.setText(1, self.engine.get_project_title(d_rule.work_id))
                        parent_item.addChild(d_item)
                        dir_items[cur_dir] = d_item
                    parent_item = dir_items[cur_dir]

                f_item = QTreeWidgetItem([fpath.name, "", ""])
                f_item.setToolTip(0, str(fpath))
                f_item.setData(0, ROLE_PATH, str(fpath))
                f_item.setData(0, ROLE_IS_DIR, False)
                f_item.setFlags(f_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                is_tr = self.engine._norm_key(str(fpath)) in tracked
                f_item.setCheckState(0, Qt.CheckState.Checked if is_tr else Qt.CheckState.Unchecked)

                f_rule = self.engine.config.get_rule_for_path(str(fpath))
                f_item.setText(1, self.engine.get_project_title(f_rule.work_id))

                baseline = self.engine.get_baseline(str(fpath))
                if baseline is not None:
                    f_item.setText(2, str(baseline.get("word", 0)))
                else:
                    f_item.setText(2, "—")

                parent_item.addChild(f_item)

            self._sync_dir_check_states(root_item)
            self.tree.addTopLevelItem(root_item)
            if first_load or root_path in expanded_paths:
                root_item.setExpanded(True)
            if expanded_paths or selected_path:
                self._restore_expanded_and_selection(root_item, expanded_paths, selected_path)

        self.tracked_count_lbl.setText(f"{len(self.engine.config.tracked_files)} tracked")
        self._updating_tree = False

    def _sync_dir_check_states(self, item: QTreeWidgetItem) -> Qt.CheckState:
        if not item.data(0, ROLE_IS_DIR):
            return item.checkState(0)
        child_count = item.childCount()
        if child_count == 0:
            item.setCheckState(0, Qt.CheckState.Unchecked)
            return Qt.CheckState.Unchecked
        checked = 0
        partial = 0
        for i in range(child_count):
            st = self._sync_dir_check_states(item.child(i))
            if st == Qt.CheckState.Checked:
                checked += 1
            elif st == Qt.CheckState.PartiallyChecked:
                partial += 1
        if checked == child_count:
            state = Qt.CheckState.Checked
        elif checked == 0 and partial == 0:
            state = Qt.CheckState.Unchecked
        else:
            state = Qt.CheckState.PartiallyChecked
        item.setCheckState(0, state)
        return state

    def _collect_child_files(self, item: QTreeWidgetItem) -> List[str]:
        if not item.data(0, ROLE_IS_DIR):
            return [str(item.data(0, ROLE_PATH))]
        out: List[str] = []
        for i in range(item.childCount()):
            out.extend(self._collect_child_files(item.child(i)))
        return out

    def _on_tree_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._updating_tree or column != 0:
            return
        self._updating_tree = True
        new_state = item.checkState(0)
        checked = new_state == Qt.CheckState.Checked
        is_dir = bool(item.data(0, ROLE_IS_DIR))
        files = self._collect_child_files(item)

        if is_dir:
            self._set_descendant_checks(item, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.engine.set_folder_tracked(str(item.data(0, ROLE_PATH)), checked, files)
        else:
            self.engine.set_file_tracked(files[0], checked, baseline_now=True)
            baseline = self.engine.get_baseline(files[0])
            item.setText(2, str(baseline.get("word", 0)) if baseline else "—")

        # Update parent tri-state checkboxes
        parent = item.parent()
        while parent is not None:
            self._sync_dir_check_states(parent)
            parent = parent.parent()

        # Refresh baseline labels for newly checked folders
        if is_dir and checked:
            self._refresh_baseline_labels(item)

        self.tracked_count_lbl.setText(f"{len(self.engine.config.tracked_files)} tracked")
        self._updating_tree = False

    def _set_descendant_checks(self, item: QTreeWidgetItem, state: Qt.CheckState) -> None:
        for i in range(item.childCount()):
            child = item.child(i)
            child.setCheckState(0, state)
            if child.data(0, ROLE_IS_DIR):
                self._set_descendant_checks(child, state)

    def _refresh_baseline_labels(self, item: QTreeWidgetItem) -> None:
        if not item.data(0, ROLE_IS_DIR):
            b = self.engine.get_baseline(str(item.data(0, ROLE_PATH)))
            item.setText(2, str(b.get("word", 0)) if b else "—")
            return
        for i in range(item.childCount()):
            self._refresh_baseline_labels(item.child(i))

    # ── Inspector ─────────────────────────────────────────────────────────────

    def _refresh_inspector_projects(self) -> None:
        self.insp_project_combo.clear()
        self.insp_project_combo.addItem("(Inherit default)", None)
        for proj in self.engine.config.cached_projects:
            self.insp_project_combo.addItem(f"{proj.get('title')} (#{proj.get('id')})", proj.get("id"))

    def _on_tree_selection_changed(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            self._selected_path = None
            self.insp_path_lbl.setText("Select a folder or file to assign a TrackBear project or tags.")
            return
        path = str(item.data(0, ROLE_PATH))
        self._selected_path = path
        self._selected_is_dir = bool(item.data(0, ROLE_IS_DIR))
        kind = "Folder" if self._selected_is_dir else "File"
        self.insp_path_lbl.setText(f"{kind}: {Path(path).name}\n{path}")

        rule = self.engine.config.path_rules.get(path, {})
        wid = rule.get("work_id")
        idx = self.insp_project_combo.findData(wid) if wid is not None else 0
        self.insp_project_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.insp_tags_edit.setText(", ".join(rule.get("tags", [])))

    def _apply_inspector_rule(self) -> None:
        if not self._selected_path:
            return
        wid = self.insp_project_combo.currentData()
        tags = [t.strip() for t in self.insp_tags_edit.text().split(",") if t.strip()]
        self.engine.config.set_rule(self._selected_path, wid, tags)
        self.engine.save_config()
        self.append_log("info", f"Updated rule for {Path(self._selected_path).name}.")
        self.rebuild_tree()

    def _rebaseline_selected(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            return
        files = self._collect_child_files(item)
        if not files:
            return
        for f in files:
            if self.engine.is_file_tracked(f):
                self.engine.rebaseline_file(f, silent=True)
        self.append_log("info", f"Re-baselined tracked file(s) under {Path(str(item.data(0, ROLE_PATH))).name}.")
        self.rebuild_tree()

    # ── System Tray & Close Behavior ──────────────────────────────────────────

    def _setup_tray(self) -> None:
        self._tray: Optional[QSystemTrayIcon] = None
        self._tray_pause_action: Optional[QAction] = None
        self._tray_oled_action: Optional[QAction] = None
        self._tray_oled_mode_action: Optional[QAction] = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        tray = QSystemTrayIcon(self)
        if self._app_icon is not None:
            tray.setIcon(self._app_icon)
        else:
            tray.setIcon(self.windowIcon())

        menu = QMenu(self)
        open_act = QAction("Open TrackBear Watcher", self)
        open_act.triggered.connect(self._restore_from_tray)
        menu.addAction(open_act)

        log_now_act = QAction("Log Now", self)
        log_now_act.triggered.connect(self._manual_flush)
        menu.addAction(log_now_act)

        self._tray_pause_action = QAction("Pause Tracking", self)
        self._tray_pause_action.triggered.connect(self._toggle_pause)
        menu.addAction(self._tray_pause_action)

        self._tray_oled_action = QAction("Turn OLED Off", self)
        self._tray_oled_action.triggered.connect(self._toggle_oled_screen)
        menu.addAction(self._tray_oled_action)

        self._tray_oled_mode_action = QAction("OLED Mode: Auto", self)
        self._tray_oled_mode_action.triggered.connect(self._cycle_oled_mode)
        menu.addAction(self._tray_oled_mode_action)

        menu.addSeparator()

        quit_act = QAction("Quit", self)
        quit_act.triggered.connect(self._quit_app)
        menu.addAction(quit_act)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray
        self._update_tray_tooltip()

    def _update_tray_tooltip(self) -> None:
        if self._tray is None:
            return
        state = "Paused" if self.engine.paused else "Watching"
        totals, _ = self.engine.get_pending_summary()
        if totals:
            parts = ", ".join(f"{c:+d} {m}" for m, c in sorted(totals.items()))
            self._tray.setToolTip(f"{APP_NAME} ({state})\nPending: {parts}")
        else:
            self._tray.setToolTip(f"{APP_NAME} ({state})")

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _flush_once_on_exit(self) -> None:
        if self._flushed_on_exit:
            return
        self._flushed_on_exit = True
        self._serial_display.close()
        self._http_display.stop()
        # S1, T2 & U7: hide the window and wait for any active send thread so QThread is never destroyed while running
        if self._flush_thread is not None and self._flush_thread.isRunning():
            self.hide()
            worker = self._flush_worker
            self._flush_thread.quit()
            finished = self._flush_thread.wait(20000)
            if not finished:
                # Wait until the worker finishes cleanly (avoids QThread crash on exit)
                self._flush_thread.wait()
                return
            if worker is not None and worker.last_result is not None:
                self.engine.apply_inflight_result(worker.last_result)
        if self.engine.config.auto_flush_on_exit:
            self.engine.flush_all(check_first=True)

    def _quit_app(self) -> None:
        self._quitting = True
        self._flush_once_on_exit()
        if self._tray is not None:
            self._tray.hide()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if (
            not self._quitting
            and self.engine.config.minimize_to_tray
            and self._tray is not None
            and self._tray.isVisible()
        ):
            event.ignore()
            self.hide()
            if not self._shown_tray_notice:
                self._shown_tray_notice = True
                self._tray.showMessage(
                    APP_NAME,
                    "Still watching in the background. Click the bear icon to reopen or right-click to Quit.",
                    QSystemTrayIcon.MessageIcon.Information,
                    3000,
                )
            return

        self._flush_once_on_exit()
        if self._tray is not None:
            self._tray.hide()
        event.accept()
