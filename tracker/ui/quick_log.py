"""Optional manual quick-log dialog for any TrackBear measure."""

from __future__ import annotations

from datetime import date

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


class QuickLogDialog(QDialog):
    def __init__(self, engine: TrackerEngine, parent=None) -> None:
        super().__init__(parent)
        self.engine = engine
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
        self.tags_edit.setPlaceholderText("e.g. thesis, draft")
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

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Log Tally")
        buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("Primary")
        buttons.accepted.connect(self._submit)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _submit(self) -> None:
        work_id = self.project_combo.currentData()
        if work_id is None:
            QMessageBox.warning(
                self,
                "No Project",
                "Please connect your TrackBear API key and refresh projects in Settings first.",
            )
            return

        tags = [t.strip() for t in self.tags_edit.text().split(",") if t.strip()]
        client = self.engine.client_factory(self.engine.config)
        try:
            client.create_tally(
                measure=self.measure_combo.currentData(),
                count=self.count_spin.value(),
                work_id=int(work_id),
                tally_date=self.date_edit.text().strip() or date.today().isoformat(),
                note=self.note_edit.text().strip(),
                tags=tags,
                set_total=self.set_total_cb.isChecked(),
            )
        except TrackBearAPIError as exc:
            QMessageBox.critical(self, "Log Failed", str(exc))
            return

        self.engine.on_log(
            "sync",
            f"Quick-logged {self.count_spin.value():+d} {self.measure_combo.currentData()} to {self.project_combo.currentText()}",
        )
        self.accept()
