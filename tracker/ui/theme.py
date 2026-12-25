"""Clean, easy-on-the-eyes Dark (default) and Light themes for PySide6."""

DARK_QSS = """
QWidget {
    background-color: #16181d;
    color: #e4e7ec;
    font-family: "Segoe UI", "Inter", system-ui, sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog {
    background-color: #16181d;
}

QFrame#Card {
    background-color: #1e2128;
    border: 1px solid #2b303a;
    border-radius: 10px;
}

QFrame#HelpBanner {
    background-color: #1b2432;
    border: 1px solid #2c3f5c;
    border-radius: 8px;
}

QLabel#HelpText {
    color: #cbd5e1;
    font-size: 12px;
    background: transparent;
}

QLabel#Title {
    font-size: 16px;
    font-weight: 600;
    color: #f3f5f8;
}

QLabel#Muted {
    color: #8f98a8;
    font-size: 12px;
}

QLabel#StatusWatching {
    background-color: #1b3629;
    color: #6ee7b7;
    border: 1px solid #24513c;
    border-radius: 11px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 12px;
}

QLabel#StatusPaused {
    background-color: #3a2d1b;
    color: #fbbf24;
    border: 1px solid #594323;
    border-radius: 11px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 12px;
}

QPushButton {
    background-color: #262b34;
    color: #e4e7ec;
    border: 1px solid #343b47;
    border-radius: 7px;
    padding: 6px 12px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #2f3541;
    border-color: #465063;
}

QPushButton:pressed {
    background-color: #20242c;
}

QPushButton#Primary {
    background-color: #3b82f6;
    color: #ffffff;
    border: 1px solid #3b82f6;
}

QPushButton#Primary:hover {
    background-color: #2563eb;
    border-color: #2563eb;
}

QPushButton#Danger {
    background-color: #342124;
    color: #fca5a5;
    border: 1px solid #542e34;
}

QPushButton#Danger:hover {
    background-color: #44272c;
}

QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
    background-color: #121418;
    color: #e4e7ec;
    border: 1px solid #2e3440;
    border-radius: 7px;
    padding: 5px 8px;
    min-height: 22px;
    selection-background-color: #2563eb;
}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border-color: #3b82f6;
}

QComboBox::drop-down {
    border: none;
    width: 22px;
}

QComboBox QAbstractItemView {
    background-color: #1e2128;
    color: #e4e7ec;
    border: 1px solid #343b47;
    selection-background-color: #2a3a58;
}

QTreeWidget {
    background-color: #121418;
    color: #e4e7ec;
    border: 1px solid #2b303a;
    border-radius: 8px;
    outline: 0;
    padding: 4px;
}

QTreeWidget::item {
    padding: 4px 6px;
    border-radius: 5px;
}

QTreeWidget::item:hover {
    background-color: #1f242d;
}

QTreeWidget::item:selected {
    background-color: #23324d;
    color: #f3f5f8;
}

QHeaderView::section {
    background-color: #1a1d24;
    color: #9aa4b4;
    border: none;
    border-bottom: 1px solid #2b303a;
    padding: 6px 8px;
    font-weight: 600;
    font-size: 12px;
}

QTabWidget::pane {
    border: none;
    background-color: transparent;
}

QTabBar::tab {
    background-color: transparent;
    color: #8f98a8;
    padding: 8px 16px;
    margin-right: 4px;
    border-bottom: 2px solid transparent;
    font-weight: 500;
}

QTabBar::tab:selected {
    color: #f3f5f8;
    border-bottom: 2px solid #3b82f6;
}

QTabBar::tab:hover:!selected {
    color: #cbd5e1;
}

QGroupBox {
    background-color: #1e2128;
    border: 1px solid #2b303a;
    border-radius: 10px;
    margin-top: 10px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #cbd5e1;
}

QCheckBox {
    spacing: 8px;
    color: #e4e7ec;
}

QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}

QScrollBar::handle:vertical {
    background: #343b47;
    border-radius: 4px;
    min-height: 24px;
}

QScrollBar::handle:vertical:hover {
    background: #475266;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QSplitter::handle {
    background-color: transparent;
    width: 8px;
}
"""

LIGHT_QSS = """
QWidget {
    background-color: #f5f7fa;
    color: #1f242d;
    font-family: "Segoe UI", "Inter", system-ui, sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog {
    background-color: #f5f7fa;
}

QFrame#Card {
    background-color: #ffffff;
    border: 1px solid #dce1e8;
    border-radius: 10px;
}

QFrame#HelpBanner {
    background-color: #eff6ff;
    border: 1px solid #bfdbfe;
    border-radius: 8px;
}

QLabel#HelpText {
    color: #1e3a8a;
    font-size: 12px;
    background: transparent;
}

QLabel#Title {
    font-size: 16px;
    font-weight: 600;
    color: #111827;
}

QLabel#Muted {
    color: #64748b;
    font-size: 12px;
}

QLabel#StatusWatching {
    background-color: #dcfce7;
    color: #166534;
    border: 1px solid #bbf7d0;
    border-radius: 11px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 12px;
}

QLabel#StatusPaused {
    background-color: #fef3c7;
    color: #92400e;
    border: 1px solid #fde68a;
    border-radius: 11px;
    padding: 4px 10px;
    font-weight: 600;
    font-size: 12px;
}

QPushButton {
    background-color: #eef1f5;
    color: #1f242d;
    border: 1px solid #cfd6e0;
    border-radius: 7px;
    padding: 6px 12px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #e3e8ef;
}

QPushButton#Primary {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #2563eb;
}

QPushButton#Primary:hover {
    background-color: #1d4ed8;
}

QPushButton#Danger {
    background-color: #fee2e2;
    color: #991b1b;
    border: 1px solid #fecaca;
}

QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
    background-color: #ffffff;
    color: #1f242d;
    border: 1px solid #cfd6e0;
    border-radius: 7px;
    padding: 5px 8px;
    min-height: 22px;
}

QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border-color: #2563eb;
}

QTreeWidget {
    background-color: #ffffff;
    color: #1f242d;
    border: 1px solid #dce1e8;
    border-radius: 8px;
    outline: 0;
    padding: 4px;
}

QTreeWidget::item {
    padding: 4px 6px;
    border-radius: 5px;
}

QTreeWidget::item:hover {
    background-color: #f1f5f9;
}

QTreeWidget::item:selected {
    background-color: #dbeafe;
    color: #111827;
}

QHeaderView::section {
    background-color: #f1f5f9;
    color: #475569;
    border: none;
    border-bottom: 1px solid #dce1e8;
    padding: 6px 8px;
    font-weight: 600;
    font-size: 12px;
}

QTabBar::tab {
    background-color: transparent;
    color: #64748b;
    padding: 8px 16px;
    margin-right: 4px;
    border-bottom: 2px solid transparent;
    font-weight: 500;
}

QTabBar::tab:selected {
    color: #111827;
    border-bottom: 2px solid #2563eb;
}

QGroupBox {
    background-color: #ffffff;
    border: 1px solid #dce1e8;
    border-radius: 10px;
    margin-top: 10px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #334155;
}
"""


def get_stylesheet(theme: str) -> str:
    return LIGHT_QSS if theme == "light" else DARK_QSS
