"""Optional manual quick-log dialog for any TrackBear measure (non-blocking, T1)."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QVBoxLayout,
)

from tracker.config import ALL_MEASURES, MEASURE_LABELS
from tracker.engine import TrackerEngine
from tracker.trackbear_api import TrackBearAPIError


class _QuickLogWorker(QObject):
    finished = Signal(bool, str, bool)

    def __init__(self, client_factory, config, payload: dict) -> None:
        super().__init__()
        self._client_factory = client_factory
        self._config = config
        self._payload = payload

    def run(self) -> None:
        try:
            client = self._client_factory(self._config)
            client.create_tally(**self._payload)
            self.finished.emit(True, "", False)
        except TrackBearAPIError as exc:
            self.finished.emit(False, str(exc), exc.is_ambiguous)
        except Exception as exc:
            self.finished.emit(False, f"Unexpected error: {exc}", True)


class QuickLogDialog(QDialog):
    def __init__(self, engine: TrackerEngine, parent=None) -> None:
        super().__init__(parent)
        self.engine = engine
        self._thread: QThread | None = None
        self._worker: _QuickLogWorker | None = None
        self.setWindowTitle("Quick Log to TrackBear")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.project_combo = QComboBox()
        for proj in engine.config.cached_projects:
            self.project_combo.addItem(str(proj.get("title")), proj.get("id"))
        if engine.config.default_work_id is not None:
            idx = self.project_combo.findData(engine.config.default_work_id)
            if idx >= 0:
                self.project_combo.setCurrentIndex(idx)

        self.measure_combo = QComboBox()
        for m in ALL_MEASURES:
            self.measure_combo.addItem(MEASURE_LABELS[m], m)

        self.count_spin = QSpinBox()
        self.count_spin.setRange(-1_000_000, 1_000_000)
        self.count_spin.setValue(100)

        self.date_edit = QLineEdit(date.today().isoformat())
        self.tags_edit = QLineEdit(", ".join(engine.config.default_tags))
        self.tags_edit.setPlaceholderText("Optional — e.g. thesis, draft")
        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText("Optional note")
        self.set_total_cb = QCheckBox("Set as total for this date instead of adding")

        form.addRow("Project:", self.project_combo)
        form.addRow("Measure:", self.measure_combo)
        form.addRow("Count:", self.count_spin)
        form.addRow("Date:", self.date_edit)
        form.addRow("Tags:", self.tags_edit)
        form.addRow("Note:", self.note_edit)
        form.addRow("", self.set_total_cb)

        layout.addLayout(form)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_btn = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_btn.setText("Log Tally")
        self.ok_btn.setObjectName("Primary")
        self.buttons.accepted.connect(self._submit)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _submit(self) -> None:
        work_id = self.project_combo.currentData()
        if work_id is None:
            QMessageBox.warning(
                self,
                "No Project",
                "Please connect your TrackBear API key and refresh projects in Settings first.",
            )
            return
        if self._thread is not None and self._thread.isRunning():
            return

        tags = [t.strip() for t in self.tags_edit.text().split(",") if t.strip()]
        payload = {
            "measure": self.measure_combo.currentData(),
            "count": self.count_spin.value(),
            "work_id": int(work_id),
            "tally_date": self.date_edit.text().strip() or date.today().isoformat(),
            "note": self.note_edit.text().strip(),
            "tags": tags,
            "set_total": self.set_total_cb.isChecked(),
        }

        self.ok_btn.setEnabled(False)
        self.ok_btn.setText("Logging…")

        self._last_payload = payload
        thread = QThread(self)
        worker = _QuickLogWorker(self.engine.client_factory, self.engine.config, payload)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_finished)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_thread)
        self._thread = thread
        self._worker = worker
        thread.start()

    def _clear_thread(self) -> None:
        self._thread = None
        self._worker = None

    def reject(self) -> None:
        # V2: block Cancel while sending so the dialog cannot destroy a running QThread
        if self._thread is not None and self._thread.isRunning():
            return
        super().reject()

    def closeEvent(self, event) -> None:
        # U7: wait for any active Quick Log request before closing the dialog
        if self._thread is not None and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait()
        super().closeEvent(event)

    def _on_finished(self, ok: bool, err: str, is_ambiguous: bool) -> None:
        self.ok_btn.setEnabled(True)
        self.ok_btn.setText("Log Tally")
        if not ok:
            if is_ambiguous:
                err = f"{err}\n\nThis may already have been saved. Please check TrackBear before trying again."
            QMessageBox.critical(self, "Log Failed", err)
            return

        # U6: include Quick Log words in the display's daily total when not overwriting a total
        if (
            self._last_payload.get("measure") == "word"
            and not self._last_payload.get("set_total")
        ):
            self.engine.record_logged_words(
                str(self._last_payload.get("tally_date") or date.today().isoformat()),
                int(self._last_payload.get("count") or 0),
            )

        self.engine.on_log(
            "sync",
            f"Quick-logged {self.count_spin.value():+d} {self.measure_combo.currentData()} to {self.project_combo.currentText()}",
        )
        self.accept()
