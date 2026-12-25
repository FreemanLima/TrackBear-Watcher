"""Reusable non-intrusive inline help banner for app tabs."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton


class HelpBanner(QFrame):
    """Subtle, dismissible inline tip card that sits cleanly at the top of a tab."""

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("HelpBanner")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 10, 8)
        layout.setSpacing(10)

        self.label = QLabel(text)
        self.label.setObjectName("HelpText")
        self.label.setWordWrap(True)
        layout.addWidget(self.label, 1)

        self.close_btn = QPushButton("Hide")
        self.close_btn.setFixedWidth(56)
        self.close_btn.clicked.connect(self.hide)
        layout.addWidget(self.close_btn)
