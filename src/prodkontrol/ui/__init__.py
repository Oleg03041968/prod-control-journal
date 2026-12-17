from __future__ import annotations

STYLE = """
* {
    font-family: "Segoe UI", "Tahoma", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog {
    background: #f3f6fa;
}
QWidget#headerWidget {
    background: #1f5fa8;
    border-radius: 12px;
}
QLabel#appTitle {
    color: #ffffff;
    font-size: 22px;
    font-weight: 700;
}
QLabel#appSubtitle {
    color: #dbe8f8;
    font-size: 13px;
}
QLabel#card {
    background: #ffffff;
    border: 1px solid #dbe3ee;
    border-radius: 10px;
    padding: 14px;
}
QLabel#cardTitle {
    color: #64748b;
    font-size: 12px;
    font-weight: 600;
}
QLabel#cardValue {
    color: #0f2a4a;
    font-size: 15px;
    font-weight: 700;
}
QPushButton {
    background: #ffffff;
    border: 1px solid #c7d2e2;
    border-radius: 8px;
    padding: 8px 14px;
    color: #17324f;
    font-weight: 600;
}
QPushButton:hover {
    background: #edf4fd;
    border-color: #7da8dd;
}
QPushButton:pressed {
    background: #dce9f9;
}
QPushButton#primary {
    background: #1f5fa8;
    border: 1px solid #1f5fa8;
    color: #ffffff;
}
QPushButton#primary:hover {
    background: #184f8f;
}
QPushButton#danger {
    color: #a4262c;
}
QGroupBox {
    font-weight: 700;
    color: #17324f;
    border: 1px solid #dbe3ee;
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 10px;
    background: #ffffff;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTimeEdit, QTableWidget {
    background: #ffffff;
    border: 1px solid #c7d2e2;
    border-radius: 6px;
    padding: 5px 7px;
    selection-background-color: #bcd6f5;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus, QTimeEdit:focus {
    border: 1px solid #1f5fa8;
}
QTabWidget::pane {
    border: 1px solid #dbe3ee;
    border-radius: 8px;
    background: #ffffff;
    top: -1px;
}
QTabBar::tab {
    background: #e8eef7;
    color: #3a516b;
    padding: 8px 14px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    margin-right: 3px;
}
QTabBar::tab:selected {
    background: #ffffff;
    color: #1f5fa8;
    font-weight: 700;
}
QTableWidget {
    gridline-color: #e3e9f2;
}
QHeaderView::section {
    background: #e8eef7;
    color: #17324f;
    font-weight: 700;
    border: 0;
    padding: 6px;
}
QLabel#hint {
    color: #64748b;
    font-size: 12px;
}
QLabel#statusOk { color: #1c7c45; font-weight: 600; }
QLabel#statusWarn { color: #9a6700; font-weight: 600; }
QLabel#statusError { color: #a4262c; font-weight: 600; }
"""
