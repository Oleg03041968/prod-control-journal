from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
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
    JournalPageCounts,
    PrintError,
    default_printer,
    excel_journal_page_counts,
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
        self.resize(620, 540)
        self.total_pages: int | None = None
        self.counts: JournalPageCounts | None = None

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
        self.pages_caption = QLabel("Листов журнала:")
        form.addRow(self.pages_caption, self.pages_label)
        layout.addLayout(form)

        self.composition_group = QGroupBox("Состав печати журнала")
        v_comp = QVBoxLayout(self.composition_group)
        self.include_title_cb = QCheckBox("С титульным листом")
        self.include_title_cb.setChecked(bool(self.settings.journal_print_include_title))
        self.include_acts_cb = QCheckBox(
            "С нормативной базой (лист «Нормативные акты»)"
        )
        self.include_acts_cb.setChecked(bool(self.settings.journal_print_include_acts))
        v_comp.addWidget(self.include_title_cb)
        v_comp.addWidget(self.include_acts_cb)
        self.composition_info_label = QLabel()
        self.composition_info_label.setObjectName("hint")
        self.composition_info_label.setWordWrap(True)
        v_comp.addWidget(self.composition_info_label)
        layout.addWidget(self.composition_group)

        g = QGroupBox("Диапазон печати журнала")
        v = QVBoxLayout(g)
        self.all_radio = QRadioButton("Все листы журнала")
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

        self.include_title_cb.toggled.connect(self._update_composition_info)
        self.include_acts_cb.toggled.connect(self._update_composition_info)
        self.from_spin.valueChanged.connect(self._update_composition_info)
        self.to_spin.valueChanged.connect(self._update_composition_info)
        self.range_radio.toggled.connect(self._update_composition_info)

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
        if hasattr(self, "composition_info_label"):
            self._update_composition_info()

    def _update_composition_info(self) -> None:
        if self.doc_combo.currentData() != "journal" or self.counts is None:
            self.composition_info_label.setText("")
            return
        counts = self.counts
        if self.range_radio.isChecked():
            start = int(self.from_spin.value())
            end = int(self.to_spin.value())
            journal_pages = max(0, end - start + 1)
        else:
            start, end = 1, counts.journal
            journal_pages = counts.journal
        title_pages = counts.title if self.include_title_cb.isChecked() else 0
        acts_pages = counts.acts if self.include_acts_cb.isChecked() else 0
        include_any = bool(title_pages or acts_pages)
        if not include_any:
            if self.range_radio.isChecked():
                text = (
                    "Без титульного листа и нормативной базы: печатаются только листы "
                    f"журнала с {start} по {end} ({journal_pages} л.)."
                )
            else:
                text = (
                    "Без титульного листа и нормативной базы: печатается только журнал "
                    f"({journal_pages} л.)."
                )
        else:
            parts = []
            parts.append(f"титульный лист — {title_pages}" if title_pages else "титульный лист — нет")
            parts.append(f"нормативная база — {acts_pages}" if acts_pages else "нормативная база — нет")
            parts.append(f"журнал — {journal_pages}")
            text = (
                f"К печати всего: {title_pages + acts_pages + journal_pages} л. "
                f"({'; '.join(parts)})."
            )
        self.composition_info_label.setText(text)

    def _current_path(self) -> Path:
        if self.doc_combo.currentData() == "journal":
            return journal_path(self.settings, date.today().year)
        from ..program import program_path

        return program_path(self.settings)

    def _on_doc_changed(self, reset_range: bool = True) -> None:
        path = self._current_path()
        is_journal = self.doc_combo.currentData() == "journal"
        self.file_label.setText(str(path))
        self.pages_label.setText("определяется…")
        self.total_pages = None
        self.counts = None
        self.range_info_label.setText("")
        self.composition_group.setVisible(is_journal)
        self.pages_caption.setText("Листов журнала:" if is_journal else "Всего листов:")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if path.exists():
                if is_journal:
                    self.counts = excel_journal_page_counts(
                        path, printer_name=self.printer.currentText().strip()
                    )
                    self.total_pages = self.counts.journal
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
            if is_journal and self.total_pages is not None:
                self._apply_journal_print_settings()
            else:
                self.all_radio.setChecked(True)
                self.range_info_label.setText("")
        self._update_composition_info()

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
                    include_title=self.include_title_cb.isChecked(),
                    include_acts=self.include_acts_cb.isChecked(),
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
            page_from = page_to = None
            if self.range_radio.isChecked():
                page_from = int(self.from_spin.value())
                page_to = int(self.to_spin.value())
                if page_from > page_to:
                    QMessageBox.warning(self, "Печать", "Начальный лист больше конечного.")
                    return
                if self.total_pages is not None and page_to > self.total_pages:
                    QMessageBox.warning(
                        self,
                        "Печать",
                        f"В журнале всего {self.total_pages} лист(ов). Укажите корректный диапазон.",
                    )
                    return
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                dialog = JournalPreviewDialog(
                    path,
                    printer_name=printer,
                    initial_page=1,
                    parent=self,
                    include_title=self.include_title_cb.isChecked(),
                    include_acts=self.include_acts_cb.isChecked(),
                    page_from=page_from,
                    page_to=page_to,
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
