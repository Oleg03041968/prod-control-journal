from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
)

from ..journal import journal_path
from ..models import Settings
from ..printing import (
    PrintError,
    default_printer,
    excel_page_count,
    list_printers,
    print_excel,
    print_word,
    word_page_count,
)
from ..service import AppService


class PrintDialog(QDialog):
    def __init__(self, service: AppService, parent=None):
        super().__init__(parent)
        self.service = service
        self.settings: Settings = service.settings
        self.setWindowTitle("Печать документов")
        self.resize(560, 420)
        self.total_pages: int | None = None

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.doc_combo = QComboBox()
        self.doc_combo.addItem("Журнал производственного контроля (текущий год)", "journal")
        self.doc_combo.addItem("Программа производственного контроля", "program")
        self.doc_combo.currentIndexChanged.connect(self._on_doc_changed)
        form.addRow("Документ:", self.doc_combo)

        self.file_label = QLabel()
        self.file_label.setWordWrap(True)
        self.file_label.setObjectName("hint")
        form.addRow("Файл:", self.file_label)

        self.printer = QComboBox()
        printers = list_printers()
        current = self.settings.printer_name or default_printer()
        if current and current not in printers:
            printers.insert(0, current)
        self.printer.addItems(printers)
        if current:
            self.printer.setCurrentText(current)
        self.printer.currentIndexChanged.connect(self._on_doc_changed)
        form.addRow("Принтер:", self.printer)

        self.pages_label = QLabel()
        form.addRow("Всего листов:", self.pages_label)
        layout.addLayout(form)

        g = QGroupBox("Диапазон печати")
        v = QVBoxLayout(g)
        self.all_radio = QRadioButton("Все листы")
        self.range_radio = QRadioButton("С листа")
        self.all_radio.setChecked(True)
        row = QHBoxLayout()
        row.addWidget(self.range_radio)
        self.from_spin = QSpinBox()
        self.from_spin.setRange(1, 9999)
        self.from_spin.setValue(1)
        self.to_spin = QSpinBox()
        self.to_spin.setRange(1, 9999)
        self.to_spin.setValue(1)
        row.addWidget(self.from_spin)
        row.addWidget(QLabel("по лист"))
        row.addWidget(self.to_spin)
        row.addStretch(1)
        v.addWidget(self.all_radio)
        v.addLayout(row)
        layout.addWidget(g)

        note = QLabel(
            "Крайняя правая колонка «Отметка об исполнении» в журнале остаётся пустой — "
            "она заполняется ответственным лицом вручную после распечатки."
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)

        buttons = QHBoxLayout()
        self.preview_btn = QPushButton("Предварительный просмотр")
        self.print_btn = QPushButton("Печать")
        self.print_btn.setObjectName("primary")
        close_btn = QPushButton("Закрыть")
        self.preview_btn.clicked.connect(self._preview)
        self.print_btn.clicked.connect(self._print)
        close_btn.clicked.connect(self.reject)
        buttons.addWidget(self.preview_btn)
        buttons.addStretch(1)
        buttons.addWidget(close_btn)
        buttons.addWidget(self.print_btn)
        layout.addLayout(buttons)

        self._range_changed()
        self.range_radio.toggled.connect(self._range_changed)
        self._on_doc_changed()

    def _range_changed(self) -> None:
        enabled = self.range_radio.isChecked()
        self.from_spin.setEnabled(enabled)
        self.to_spin.setEnabled(enabled)

    def _current_path(self) -> Path:
        if self.doc_combo.currentData() == "journal":
            return journal_path(self.settings, date.today().year)
        from ..program import program_path

        return program_path(self.settings)

    def _on_doc_changed(self) -> None:
        path = self._current_path()
        self.file_label.setText(str(path))
        self.pages_label.setText("определяется…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if path.exists():
                if self.doc_combo.currentData() == "journal":
                    self.total_pages = excel_page_count(
                        path, printer_name=self.printer.currentText().strip()
                    )
                else:
                    self.total_pages = word_page_count(path)
                self.pages_label.setText(str(self.total_pages))
                self.to_spin.setMaximum(max(1, self.total_pages))
                self.from_spin.setMaximum(max(1, self.total_pages))
                self.to_spin.setValue(max(1, self.total_pages))
            else:
                self.total_pages = None
                self.pages_label.setText("файл ещё не сформирован")
        except PrintError as exc:
            self.total_pages = None
            self.pages_label.setText("не удалось определить (проверьте Microsoft Office)")
        finally:
            QApplication.restoreOverrideCursor()

    def _validate(self) -> tuple[Path, int | None, int | None] | None:
        path = self._current_path()
        if not path.exists():
            QMessageBox.warning(
                self,
                "Печать",
                "Документ ещё не сформирован. Сформируйте его в главном окне.",
            )
            return None
        page_from = page_to = None
        if self.range_radio.isChecked():
            page_from = int(self.from_spin.value())
            page_to = int(self.to_spin.value())
            if page_from > page_to:
                QMessageBox.warning(self, "Печать", "Начальный лист больше конечного.")
                return None
            if self.total_pages is not None and page_to > self.total_pages:
                QMessageBox.warning(
                    self,
                    "Печать",
                    f"В документе всего {self.total_pages} лист(ов). Укажите корректный диапазон.",
                )
                return None
        return path, page_from, page_to

    def _run(self, preview: bool) -> None:
        data = self._validate()
        if not data:
            return
        path, page_from, page_to = data
        printer = self.printer.currentText().strip()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if self.doc_combo.currentData() == "journal":
                print_excel(
                    path,
                    printer,
                    page_from,
                    page_to,
                    preview=preview,
                )
            else:
                print_word(
                    path,
                    printer,
                    page_from,
                    page_to,
                    preview=preview,
                )
        except PrintError as exc:
            QMessageBox.warning(self, "Печать", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Печать", f"Ошибка печати: {exc}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        if not preview:
            QMessageBox.information(self, "Печать", "Документ отправлен на печать.")

    def _print(self) -> None:
        self._run(preview=False)

    def _preview(self) -> None:
        self._run(preview=True)
