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
from ..models import Settings, parse_iso_date
from ..printing import (
    PrintError,
    default_printer,
    excel_page_count,
    journal_start_page_for_date,
    list_printers,
    print_excel,
    print_word,
    word_page_count,
)
from ..service import AppService
from .preview_dialog import JournalPreviewDialog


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
        self.doc_combo.currentIndexChanged.connect(
            lambda *_: self._on_doc_changed(reset_range=True)
        )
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
        self.printer.currentIndexChanged.connect(
            lambda *_: self._on_doc_changed(reset_range=True)
        )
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

        self.range_info_label = QLabel()
        self.range_info_label.setObjectName("hint")
        self.range_info_label.setWordWrap(True)
        layout.addWidget(self.range_info_label)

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
        self._on_doc_changed(reset_range=True)

    def _range_changed(self) -> None:
        enabled = self.range_radio.isChecked()
        self.from_spin.setEnabled(enabled)
        self.to_spin.setEnabled(enabled)

    def _current_path(self) -> Path:
        if self.doc_combo.currentData() == "journal":
            return journal_path(self.settings, date.today().year)
        from ..program import program_path

        return program_path(self.settings)

    def _on_doc_changed(self, reset_range: bool = True) -> None:
        path = self._current_path()
        self.file_label.setText(str(path))
        self.pages_label.setText("определяется…")
        self.total_pages = None
        self.range_info_label.setText("")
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
                self.from_spin.setValue(1)
            else:
                self.pages_label.setText("файл ещё не сформирован")
        except PrintError:
            self.pages_label.setText("не удалось определить (проверьте Microsoft Office)")
        finally:
            QApplication.restoreOverrideCursor()

        if reset_range:
            if self.doc_combo.currentData() == "journal" and self.total_pages is not None:
                self._apply_journal_print_settings()
            else:
                self.all_radio.setChecked(True)
                self.range_info_label.setText("")

    def _apply_journal_print_settings(self) -> None:
        """Применяет настройку начала печати журнала: весь журнал, с даты или с листа."""
        if self.total_pages is None:
            return
        total = int(self.total_pages)
        path = self._current_path()
        printer = self.printer.currentText().strip()
        s = self.settings
        mode = s.journal_print_mode
        if mode == "page":
            page = min(max(1, int(s.journal_print_start_page)), total)
            self.range_radio.setChecked(True)
            self.from_spin.setValue(page)
            self.to_spin.setValue(total)
            self.range_info_label.setText(
                f"По настройкам: печать журнала с листа {page} по лист {total}."
            )
        elif mode == "date":
            start = parse_iso_date(s.journal_print_start_date)
            if start is None:
                self.all_radio.setChecked(True)
                self.range_info_label.setText(
                    "Дата начала печати не задана — печать с начала журнала."
                )
                return
            try:
                page = journal_start_page_for_date(path, start, printer_name=printer)
            except PrintError:
                page = None
            if page is None:
                self.all_radio.setChecked(True)
                self.range_info_label.setText(
                    f"С даты {start.strftime('%d.%m.%Y')} строк в журнале нет — "
                    "печать с начала журнала."
                )
            else:
                page = min(max(1, int(page)), total)
                self.range_radio.setChecked(True)
                self.from_spin.setValue(page)
                self.to_spin.setValue(total)
                self.range_info_label.setText(
                    f"По настройкам: печать с {start.strftime('%d.%m.%Y')} — "
                    f"с листа {page} по лист {total}."
                )
        else:
            self.all_radio.setChecked(True)
            self.range_info_label.setText("По настройкам: печать всего журнала.")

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
        if self.doc_combo.currentData() == "journal":
            path = self._current_path()
            if not path.exists():
                QMessageBox.warning(
                    self,
                    "Предварительный просмотр",
                    "Документ ещё не сформирован. Сформируйте его в главном окне.",
                )
                return
            printer = self.printer.currentText().strip()
            initial_page = int(self.from_spin.value()) if self.range_radio.isChecked() else 1
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                dialog = JournalPreviewDialog(
                    path,
                    printer_name=printer,
                    initial_page=initial_page,
                    parent=self,
                )
            except PrintError as exc:
                QMessageBox.warning(self, "Предварительный просмотр", str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(
                    self, "Предварительный просмотр", f"Ошибка предварительного просмотра: {exc}"
                )
                return
            finally:
                QApplication.restoreOverrideCursor()
            dialog.exec()
            return
        self._run(preview=True)
