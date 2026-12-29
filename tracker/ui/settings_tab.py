"""One-time setup & customization Settings tab."""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from tracker.config import ALL_MEASURES, MEASURE_LABELS
from tracker.engine import TrackerEngine
from tracker.http_display import get_local_ip
from tracker.serial_display import list_serial_ports, pyserial_available
from tracker.startup import is_startup_enabled, is_startup_supported, set_startup_enabled
from tracker.trackbear_api import TrackBearAPIError
from tracker.ui.help_banner import HelpBanner


class _ConnectWorker(QObject):
    finished = Signal(bool, str, list, list)

    def __init__(self, client_factory, config) -> None:
        super().__init__()
        self._client_factory = client_factory
        self._config = config

    def run(self) -> None:
        try:
            client = self._client_factory(self._config)
            ok, msg = client.ping_token()
            if not ok:
                self.finished.emit(False, msg, [], [])
                return
            projects = client.list_projects()
            tags: list = []
            try:
                tags = client.list_tags()
            except TrackBearAPIError:
                pass
            self.finished.emit(True, msg, projects, tags)
        except TrackBearAPIError as exc:
            self.finished.emit(False, str(exc), [], [])
        except Exception as exc:
            # S9: always emit finished even on unexpected errors (e.g. non-Latin-1 chars in token)
            self.finished.emit(False, f"Unexpected error: {exc}", [], [])


class SettingsTab(QWidget):
    settings_saved = Signal()
    theme_changed = Signal(str)

    def __init__(self, engine: TrackerEngine, parent=None) -> None:
        super().__init__(parent)
        self.engine = engine
        self._measure_boxes: dict[str, QCheckBox] = {}
        self._connect_thread: QThread | None = None
        self._connect_worker: _ConnectWorker | None = None
        self._build_ui()
        self.load_from_config()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setSpacing(12)
        layout.setContentsMargins(4, 4, 12, 12)

        self.help_banner = HelpBanner(
            "<b>First-time setup:</b> 1) Paste your TrackBear API key (from your TrackBear account menu → API Keys) "
            "and click <b>Test &amp; Refresh Projects</b>. "
            "2) Choose a <b>Default Project</b> (<b>Tags are optional</b>). "
            "3) Pick your interval &amp; measures, then click <b>Save Settings</b>."
        )
        layout.addWidget(self.help_banner)

        # ── TrackBear Connection ──────────────────────────────────────────────
        conn_group = QGroupBox("TrackBear Connection")
        conn_form = QFormLayout(conn_group)
        conn_form.setSpacing(10)

        token_row = QHBoxLayout()
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("Paste your TrackBear API key")
        self.show_token_btn = QPushButton("Show")
        self.show_token_btn.setCheckable(True)
        self.show_token_btn.toggled.connect(
            lambda checked: self.token_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        token_row.addWidget(self.token_edit, 1)
        token_row.addWidget(self.show_token_btn)

        self.test_btn = QPushButton("Test && Refresh Projects")
        self.test_btn.clicked.connect(self._test_and_refresh)
        self.conn_status = QLabel("Not tested yet.")
        self.conn_status.setObjectName("Muted")

        status_row = QHBoxLayout()
        status_row.addWidget(self.test_btn)
        status_row.addWidget(self.conn_status, 1)

        self.default_project_combo = QComboBox()
        self.default_project_combo.setToolTip(
            "Fallback TrackBear project used when a folder or file doesn't have its own rule."
        )
        self.default_tags_edit = QLineEdit()
        self.default_tags_edit.setPlaceholderText("Optional — e.g. thesis, auto")
        self.default_tags_edit.setToolTip(
            "Optional comma-separated labels sent with every tally (leave blank if you don't use tags)."
        )

        conn_form.addRow("API Key:", token_row)
        conn_form.addRow("", status_row)
        conn_form.addRow("Default Project:", self.default_project_combo)
        conn_form.addRow("Default Tags:", self.default_tags_edit)

        layout.addWidget(conn_group)

        # ── Logging Behavior ──────────────────────────────────────────────────
        log_group = QGroupBox("Logging && Timing")
        log_form = QFormLayout(log_group)
        log_form.setSpacing(10)

        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 120)
        self.interval_spin.setSuffix(" minutes")
        self.interval_spin.setToolTip(
            "Saves are logged immediately if this many minutes have passed since the last log, "
            "or queued and automatically flushed right at the mark."
        )

        self.auto_flush_exit_cb = QCheckBox("Automatically log pending changes when exiting the app")
        self.minimize_tray_cb = QCheckBox("Minimize to system tray when closing window (keeps watching)")
        self.launch_startup_cb = QCheckBox("Launch automatically on Windows startup (starts in tray)")
        self.launch_startup_cb.setEnabled(is_startup_supported())

        log_form.addRow("Log interval:", self.interval_spin)
        log_form.addRow("", self.minimize_tray_cb)
        log_form.addRow("", self.launch_startup_cb)
        log_form.addRow("", self.auto_flush_exit_cb)

        layout.addWidget(log_group)

        # ── Measures ──────────────────────────────────────────────────────────
        meas_group = QGroupBox("What to Track (TrackBear Measures)")
        meas_layout = QVBoxLayout(meas_group)
        hint = QLabel(
            "Words is recommended for most writing. Time tracks active minutes between saves. "
            "Chapters & scenes count \\chapter / \\section (LaTeX) or # / ## / ### headings (Markdown)."
        )
        hint.setWordWrap(True)
        hint.setObjectName("Muted")
        meas_layout.addWidget(hint)

        grid = QGridLayout()
        for i, measure in enumerate(ALL_MEASURES):
            cb = QCheckBox(MEASURE_LABELS[measure])
            self._measure_boxes[measure] = cb
            grid.addWidget(cb, i // 3, i % 3)
        meas_layout.addLayout(grid)

        layout.addWidget(meas_group)

        # ── File Scanning & Appearance ────────────────────────────────────────
        files_group = QGroupBox("Files && Parsing")
        files_form = QFormLayout(files_group)
        files_form.setSpacing(10)

        self.extensions_edit = QLineEdit()
        self.extensions_edit.setPlaceholderText(".tex, .md, .txt")
        self.ignores_edit = QLineEdit()
        self.ignores_edit.setPlaceholderText(".git, .obsidian, build, *.aux, *.log")
        self.strip_latex_cb = QCheckBox("Strip LaTeX commands when counting words (comments are always ignored)")
        self.strip_math_cb = QCheckBox("Exclude LaTeX math equations from word count")
        self.include_filenames_cb = QCheckBox("Include file names in TrackBear tally notes")
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Dark (default)", "dark")
        self.theme_combo.addItem("Light", "light")

        files_form.addRow("Extensions:", self.extensions_edit)
        files_form.addRow("Ignore patterns:", self.ignores_edit)
        files_form.addRow("", self.strip_latex_cb)
        files_form.addRow("", self.strip_math_cb)
        files_form.addRow("", self.include_filenames_cb)
        files_form.addRow("Theme:", self.theme_combo)

        layout.addWidget(files_group)

        # ── Optional USB Desk Display (ESP32-C3 OLED) ─────────────────────────
        oled_group = QGroupBox("Desk Display (ESP32-C3 OLED, optional)")
        oled_form = QFormLayout(oled_group)
        oled_form.setSpacing(10)

        self.serial_enable_cb = QCheckBox("Send today's words && goal over USB Serial")
        if not pyserial_available():
            self.serial_enable_cb.setEnabled(False)
            self.serial_enable_cb.setText("Send today's words && goal over USB Serial (pyserial missing)")
            self.serial_enable_cb.setToolTip("Install pyserial (`pip install pyserial`) to enable USB display output.")

        oled_hint = QLabel("Display tracks the Word measure (automatic + Quick Log).")
        oled_hint.setObjectName("Muted")
        oled_form.addRow("", oled_hint)

        port_row = QHBoxLayout()
        self.serial_port_combo = QComboBox()
        self.serial_port_combo.setEditable(True)
        self.serial_refresh_btn = QPushButton("Refresh")
        self.serial_refresh_btn.clicked.connect(self._refresh_serial_ports)
        port_row.addWidget(self.serial_port_combo, 1)
        port_row.addWidget(self.serial_refresh_btn)

        self.daily_goal_spin = QSpinBox()
        self.daily_goal_spin.setRange(10, 100_000)
        self.daily_goal_spin.setSingleStep(50)
        self.daily_goal_spin.setSuffix(" words")

        self.brightness_spin = QSpinBox()
        self.brightness_spin.setRange(10, 100)
        self.brightness_spin.setSingleStep(10)
        self.brightness_spin.setSuffix("%")
        self.brightness_spin.setToolTip("OLED panel brightness (10% dim at night to 100% full).")

        self.idle_clock_spin = QSpinBox()
        self.idle_clock_spin.setRange(1, 120)
        self.idle_clock_spin.setSuffix(" minutes")
        self.idle_clock_spin.setToolTip(
            "Switch the OLED to a 24-hour clock after this many minutes with no writing."
        )

        self.wifi_enable_cb = QCheckBox("Serve read-only stats over local Wi-Fi (no API key exposed)")
        self.wifi_port_spin = QSpinBox()
        self.wifi_port_spin.setRange(1024, 65535)
        self.wifi_port_spin.setValue(8765)
        self.wifi_url_label = QLabel()
        self.wifi_url_label.setObjectName("Muted")
        self.wifi_url_label.setTextInteractionFlags(
            self.wifi_url_label.textInteractionFlags()
        )
        self.wifi_port_spin.valueChanged.connect(self._update_wifi_url_label)
        self._update_wifi_url_label()

        oled_form.addRow("", self.serial_enable_cb)
        oled_form.addRow("COM Port:", port_row)
        oled_form.addRow("Daily goal:", self.daily_goal_spin)
        oled_form.addRow("Brightness:", self.brightness_spin)
        oled_form.addRow("Idle clock after:", self.idle_clock_spin)
        oled_form.addRow("", self.wifi_enable_cb)
        oled_form.addRow("Wi-Fi port:", self.wifi_port_spin)
        oled_form.addRow("Endpoint URL:", self.wifi_url_label)

        layout.addWidget(oled_group)

        # ── Save Bar ──────────────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.save_btn = QPushButton("Save Settings")
        self.save_btn.setObjectName("Primary")
        self.save_btn.clicked.connect(self.save_to_config)
        btn_row.addWidget(self.save_btn)
        layout.addLayout(btn_row)
        layout.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)

    def refresh_project_dropdown(self) -> None:
        current_id = self.default_project_combo.currentData()
        if current_id is None:
            current_id = self.engine.config.default_work_id
        self.default_project_combo.clear()
        self.default_project_combo.addItem("(None)", None)
        known_ids = set()
        for proj in self.engine.config.cached_projects:
            pid = proj.get("id")
            known_ids.add(pid)
            self.default_project_combo.addItem(f"{proj.get('title')} (#{pid})", pid)
        # Preserve an unknown project ID so saving settings never silently clears it (M8)
        if current_id is not None and current_id not in known_ids:
            self.default_project_combo.addItem(f"Project #{current_id} (not found)", current_id)
        if current_id is not None:
            idx = self.default_project_combo.findData(current_id)
            if idx >= 0:
                self.default_project_combo.setCurrentIndex(idx)

    def load_from_config(self) -> None:
        cfg = self.engine.config
        self.token_edit.setText(cfg.api_token)
        self.refresh_project_dropdown()
        self.default_tags_edit.setText(", ".join(cfg.default_tags))
        self.interval_spin.setValue(cfg.interval_minutes)
        self.minimize_tray_cb.setChecked(cfg.minimize_to_tray)
        self.launch_startup_cb.setChecked(is_startup_enabled())
        self.auto_flush_exit_cb.setChecked(cfg.auto_flush_on_exit)
        for m, cb in self._measure_boxes.items():
            cb.setChecked(m in cfg.enabled_measures)
        self.extensions_edit.setText(", ".join(cfg.extensions))
        self.ignores_edit.setText(", ".join(cfg.ignore_patterns))
        self.strip_latex_cb.setChecked(cfg.strip_latex_commands)
        self.strip_math_cb.setChecked(cfg.strip_latex_math)
        self.include_filenames_cb.setChecked(cfg.include_filenames_in_notes)
        idx = self.theme_combo.findData(cfg.theme)
        self.theme_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.serial_enable_cb.setChecked(cfg.serial_enabled)
        self._refresh_serial_ports()
        if cfg.serial_port:
            pidx = self.serial_port_combo.findData(cfg.serial_port)
            if pidx >= 0:
                self.serial_port_combo.setCurrentIndex(pidx)
            else:
                self.serial_port_combo.setCurrentText(cfg.serial_port)
        self.daily_goal_spin.setValue(cfg.daily_word_goal)
        self.brightness_spin.setValue(cfg.display_brightness)
        self.idle_clock_spin.setValue(cfg.display_idle_minutes)
        self.wifi_enable_cb.setChecked(cfg.wifi_display_enabled)
        self.wifi_port_spin.setValue(cfg.wifi_display_port)
        self._update_wifi_url_label()

    def _update_wifi_url_label(self) -> None:
        self.wifi_url_label.setText(f"http://{get_local_ip()}:{self.wifi_port_spin.value()}/stats")

    def _selected_port(self) -> str:
        """V1: return itemData for a listed port, or the raw typed text (never None)."""
        combo = self.serial_port_combo
        text = combo.currentText().strip()
        idx = combo.findText(text)
        data = combo.itemData(idx) if idx >= 0 else None
        return str(data or text)

    def _refresh_serial_ports(self) -> None:
        current = self._selected_port()
        self.serial_port_combo.clear()
        for dev, desc in list_serial_ports():
            self.serial_port_combo.addItem(f"{dev} — {desc}", dev)
        if current:
            idx = self.serial_port_combo.findData(current)
            if idx >= 0:
                self.serial_port_combo.setCurrentIndex(idx)
            else:
                self.serial_port_combo.setCurrentText(current)

    def _test_and_refresh(self) -> None:
        token = self.token_edit.text().strip()
        if not token:
            self.conn_status.setText("Please enter your API key first.")
            return
        if self._connect_thread is not None and self._connect_thread.isRunning():
            return

        self.engine.config.api_token = token
        self.engine.save_config()

        self.test_btn.setEnabled(False)
        self.conn_status.setText("Connecting to TrackBear…")

        # M3: run API connection test off the UI thread so the window never freezes
        thread = QThread(self)
        worker = _ConnectWorker(self.engine.client_factory, self.engine.config)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_connect_finished)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_connect_thread)

        self._connect_thread = thread
        self._connect_worker = worker
        thread.start()

    def _clear_connect_thread(self) -> None:
        self._connect_thread = None
        self._connect_worker = None

    def _on_connect_finished(self, ok: bool, msg: str, projects: list, tags: list) -> None:
        self.test_btn.setEnabled(True)
        if not ok:
            self.conn_status.setText(msg)
            QMessageBox.warning(self, "Connection Failed", msg)
            return

        self.engine.config.cached_projects = projects
        if tags:
            self.engine.config.cached_tags = tags
        self.engine.save_config()
        self.engine.reset_error_state()
        self.refresh_project_dropdown()
        self.conn_status.setText(f"{msg} ({len(projects)} projects loaded)")
        self.engine.on_log("sync", f"Connected to TrackBear ({len(projects)} projects loaded).")
        self.settings_saved.emit()

    def save_to_config(self) -> None:
        # Validate BEFORE mutating engine.config (M8)
        selected_measures = [m for m, cb in self._measure_boxes.items() if cb.isChecked()]
        if not selected_measures:
            QMessageBox.warning(self, "No Measures", "Select at least one measure to track.")
            return

        exts = []
        for raw in self.extensions_edit.text().split(","):
            e = raw.strip().lower()
            if e:
                if not e.startswith("."):
                    e = "." + e
                exts.append(e)

        cfg = self.engine.config
        old_token = cfg.api_token
        old_theme = cfg.theme
        old_strip_cmds = cfg.strip_latex_commands
        old_strip_math = cfg.strip_latex_math

        new_token = self.token_edit.text().strip()
        cfg.api_token = new_token
        cfg.default_work_id = self.default_project_combo.currentData()
        cfg.default_tags = [t.strip() for t in self.default_tags_edit.text().split(",") if t.strip()]
        cfg.interval_minutes = self.interval_spin.value()
        cfg.minimize_to_tray = self.minimize_tray_cb.isChecked()
        cfg.auto_flush_on_exit = self.auto_flush_exit_cb.isChecked()
        cfg.enabled_measures = selected_measures
        cfg.extensions = exts or [".tex", ".md", ".txt"]
        cfg.ignore_patterns = [p.strip() for p in self.ignores_edit.text().split(",") if p.strip()]
        cfg.strip_latex_commands = self.strip_latex_cb.isChecked()
        cfg.strip_latex_math = self.strip_math_cb.isChecked()
        cfg.include_filenames_in_notes = self.include_filenames_cb.isChecked()
        cfg.theme = self.theme_combo.currentData() or "dark"
        cfg.serial_enabled = self.serial_enable_cb.isChecked()
        cfg.serial_port = self._selected_port()
        cfg.daily_word_goal = self.daily_goal_spin.value()
        cfg.display_brightness = self.brightness_spin.value()
        cfg.display_idle_minutes = self.idle_clock_spin.value()
        cfg.wifi_display_enabled = self.wifi_enable_cb.isChecked()
        cfg.wifi_display_port = self.wifi_port_spin.value()

        # S3: only delete the OS keyring entry when the user intentionally cleared a saved key
        clear_token = bool(old_token and not new_token)
        self.engine.store.save_config(cfg, clear_token=clear_token)
        self.engine.reset_error_state()

        # H7: changing counting rules must re-baseline tracked files so no false jump is logged
        if (
            cfg.strip_latex_commands != old_strip_cmds
            or cfg.strip_latex_math != old_strip_math
        ) and cfg.tracked_files:
            self.engine.rebaseline_all(silent=True)
            self.engine.on_log("info", "Counting options changed: re-baselined tracked files cleanly.")

        if is_startup_supported():
            desired = self.launch_startup_cb.isChecked()
            if desired != is_startup_enabled():
                ok, msg = set_startup_enabled(desired)
                self.engine.on_log("info" if ok else "error", msg)
                if not ok:
                    QMessageBox.warning(self, "Startup Setting", msg)
        self.engine.on_log("info", "Settings saved.")
        if cfg.theme != old_theme:
            self.theme_changed.emit(cfg.theme)
        self.settings_saved.emit()
