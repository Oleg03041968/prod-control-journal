from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..flash import FlashCandidate, combine_title
from ..models import format_ru_date, parse_iso_date


class FlashRequestDialog(QDialog):
    ACTION_WAIT = 1
    ACTION_MANUAL = 2

    def __init__(self, mention: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Обнаружено изменение НПА")
        self.resize(640, 380)
        self.action = 0
        layout = QVBoxLayout(self)

        title = QLabel("В Интернете обнаружено упоминание об изменении нормативного акта")
        title.setWordWrap(True)
        title.setStyleSheet("font-size: 15px; font-weight: 700; color: #17324f;")
        layout.addWidget(title)

        form = QFormLayout()
        form.addRow("Источник:", QLabel(mention.get("source", "")))
        link = QLabel(mention.get("url", ""))
        link.setWordWrap(True)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        form.addRow("Ссылка:", link)
        headline = QLabel(mention.get("title", ""))
        headline.setWordWrap(True)
        form.addRow("Заголовок:", headline)
        snippet = QLabel(mention.get("snippet", ""))
        snippet.setWordWrap(True)
        snippet.setObjectName("hint")
        form.addRow("Фрагмент:", snippet)
        layout.addLayout(form)

        instruction = QLabel(
            "Подключите к компьютеру флешку с КонсультантПлюс. Приложение обнаружит съёмный "
            "диск, найдёт на нём нормативный акт и предложит перенести его в папку журнала. "
            "После подтверждения будут обновлены лист нормативных актов, программа и журнал."
        )
        instruction.setWordWrap(True)
        layout.addWidget(instruction)
        layout.addStretch(1)

        buttons = QHBoxLayout()
        later = QPushButton("Позже")
        manual = QPushButton("Выбрать файл вручную…")
        wait = QPushButton("Подключить флешку и искать")
        wait.setObjectName("primary")
        later.clicked.connect(self.reject)
        manual.clicked.connect(self._manual)
        wait.clicked.connect(self._wait)
        buttons.addWidget(later)
        buttons.addStretch(1)
        buttons.addWidget(manual)
        buttons.addWidget(wait)
        layout.addLayout(buttons)

    def _wait(self) -> None:
        self.action = self.ACTION_WAIT
        self.accept()

    def _manual(self) -> None:
        self.action = self.ACTION_MANUAL
        self.accept()


class FlashCandidatesDialog(QDialog):
    def __init__(self, candidates: list[FlashCandidate], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Документы на флешке КонсультантПлюс")
        self.resize(980, 520)
        self.selected: FlashCandidate | None = None
        self._candidates = candidates
        layout = QVBoxLayout(self)

        info = QLabel(
            "Найдены документы, относящиеся к производственному контролю. Выберите нужный акт."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        self.table = QTableWidget(len(candidates), 5)
        self.table.setHorizontalHeaderLabels(
            ["Файл", "Диск", "Соответствие", "Изменён", "Фрагмент"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 280)
        self.table.setColumnWidth(1, 70)
        self.table.setColumnWidth(2, 100)
        self.table.setColumnWidth(3, 130)
        for row, cand in enumerate(candidates):
            values = [
                cand.name,
                Path(cand.drive).name or cand.drive,
                str(cand.score),
                cand.modified,
                cand.preview,
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, item)
        if candidates:
            self.table.selectRow(0)
        self.table.doubleClicked.connect(lambda *_: self._choose())
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        cancel = QPushButton("Отмена")
        choose = QPushButton("Выбрать документ")
        choose.setObjectName("primary")
        cancel.clicked.connect(self.reject)
        choose.clicked.connect(self._choose)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(choose)
        layout.addLayout(buttons)

    def _choose(self) -> None:
        rows = {idx.row() for idx in self.table.selectedIndexes()}
        if not rows:
            QMessageBox.information(self, "Выбор документа", "Выберите документ в таблице.")
            return
        self.selected = self._candidates[min(rows)]
        self.accept()


class ActConfirmDialog(QDialog):
    def __init__(
        self,
        file_path: Path | str,
        meta: dict,
        *,
        mention_title: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Подтверждение переноса НПА")
        self.resize(760, 560)
        self.file_path = Path(file_path)
        self.meta = dict(meta)
        self.result_meta: dict | None = None

        layout = QVBoxLayout(self)
        if mention_title:
            m = QLabel(f"Упоминание в Интернете: {mention_title}")
            m.setWordWrap(True)
            m.setObjectName("hint")
            layout.addWidget(m)

        form = QFormLayout()
        path_label = QLabel(str(self.file_path))
        path_label.setWordWrap(True)
        form.addRow("Файл:", path_label)

        self.doc_type = QLineEdit(str(meta.get("doc_type", "Нормативный акт")))
        form.addRow("Вид акта:", self.doc_type)
        self.number = QLineEdit(str(meta.get("number", "")))
        form.addRow("Номер:", self.number)
        self.act_date = QLineEdit(self._format_date_for_edit(meta.get("date", "")))
        self.act_date.setPlaceholderText("дд.мм.гггг")
        form.addRow("Дата акта:", self.act_date)
        self.effective_from = QLineEdit(self._format_date_for_edit(meta.get("effective_from", "")))
        self.effective_from.setPlaceholderText("дд.мм.гггг")
        form.addRow("Дата вступления в силу:", self.effective_from)
        title_value = combine_title(meta) if meta.get("title") else ""
        self.title = QLineEdit(title_value)
        self.title.setPlaceholderText("Полное наименование акта")
        form.addRow("Наименование:", self.title)
        self.notes = QLineEdit(str(meta.get("notes", "")))
        self.notes.setPlaceholderText("Например: изменение СП 2.4.2.4283-26")
        form.addRow("Примечание:", self.notes)
        layout.addLayout(form)

        preview_label = QLabel("Фрагмент текста документа:")
        layout.addWidget(preview_label)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlainText(str(meta.get("preview", "")) or "Текст не извлечён.")
        layout.addWidget(self.preview, 1)

        note = QLabel(
            "После применения акт будет сохранён в папке журнала, добавлен на лист "
            "«Нормативные акты», сформирована новая редакция программы с датой утверждения, "
            "равной дате вступления в силу, и пересчитан журнал с этой даты."
        )
        note.setWordWrap(True)
        note.setObjectName("hint")
        layout.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Применить и обновить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _format_date_for_edit(value: str) -> str:
        d = parse_iso_date(value)
        return d.strftime("%d.%m.%Y") if d else ""

    def _on_accept(self) -> None:
        title = self.title.text().strip()
        if not title:
            QMessageBox.warning(self, "Проверка", "Укажите наименование нормативного акта.")
            return
        effective = parse_iso_date(self.effective_from.text().strip())
        if effective is None:
            QMessageBox.warning(
                self, "Проверка", "Укажите дату вступления в силу в формате дд.мм.гггг."
            )
            return
        act_date = self.act_date.text().strip()
        if act_date and parse_iso_date(act_date) is None:
            QMessageBox.warning(self, "Проверка", "Дата акта должна быть в формате дд.мм.гггг.")
            return
        self.result_meta = {
            "title": title,
            "doc_type": self.doc_type.text().strip() or "Нормативный акт",
            "number": self.number.text().strip(),
            "date": act_date,
            "effective_from": effective.isoformat(),
            "notes": self.notes.text().strip(),
            "file_path": str(self.file_path),
        }
        self.accept()
