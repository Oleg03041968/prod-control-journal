from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..models import format_ru_date
from ..service import AppService
from .icons import make_app_icon


class MainWindow(QMainWindow):
    def __init__(self, service: AppService, controller):
        super().__init__()
        self.service = service
        self.controller = controller
        self.setWindowTitle("Журнал производственного контроля")
        self.setWindowIcon(make_app_icon())
        self.resize(980, 760)
        self.setMinimumSize(840, 640)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 18, 18, 14)
        root.setSpacing(12)

        # Заголовок
        header = QFrame()
        header.setObjectName("headerWidget")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(20, 16, 16, 16)
        titles = QVBoxLayout()
        title = QLabel("Журнал производственного контроля")
        title.setObjectName("appTitle")
        self.subtitle = QLabel("Электронный журнал и программа производственного контроля")
        self.subtitle.setObjectName("appSubtitle")
        self.subtitle.setWordWrap(True)
        titles.addWidget(title)
        titles.addWidget(self.subtitle)
        h_layout.addLayout(titles, 1)
        settings_btn = QPushButton("Настройки")
        settings_btn.clicked.connect(self.controller.open_settings_dialog)
        h_layout.addWidget(settings_btn)
        root.addWidget(header)

        # Карточки состояния
        cards = QGridLayout()
        cards.setHorizontalSpacing(10)
        self.card_journal = self._make_card()
        self.card_program = self._make_card()
        self.card_monitor = self._make_card()
        cards.addWidget(self.card_journal, 0, 0)
        cards.addWidget(self.card_program, 0, 1)
        cards.addWidget(self.card_monitor, 0, 2)
        root.addLayout(cards)

        # Действия
        actions = QGridLayout()
        actions.setHorizontalSpacing(10)
        actions.setVerticalSpacing(8)
        self.btn_generate_journal = QPushButton("Сформировать журнал")
        self.btn_generate_journal.setObjectName("primary")
        self.btn_open_journal = QPushButton("Открыть журнал")
        self.btn_print = QPushButton("Печать…")
        self.btn_generate_program = QPushButton("Сформировать программу")
        self.btn_open_program = QPushButton("Открыть программу")
        self.btn_open_folder = QPushButton("Открыть папку")
        self.btn_check_monitor = QPushButton("Проверить изменения НПА")
        self.btn_import_flash = QPushButton("Загрузить НПА с флешки")
        self.btn_generate_journal.clicked.connect(
            lambda: self.controller.generate_journal(show_message=True)
        )
        self.btn_open_journal.clicked.connect(self.controller.open_journal)
        self.btn_print.clicked.connect(self.controller.open_print_dialog)
        self.btn_generate_program.clicked.connect(
            lambda: self.controller.generate_program(show_message=True)
        )
        self.btn_open_program.clicked.connect(self.controller.open_program)
        self.btn_open_folder.clicked.connect(self.controller.open_folder)
        self.btn_check_monitor.clicked.connect(lambda: self.controller.check_monitor_now(manual=True))
        self.btn_import_flash.clicked.connect(self.controller.import_from_flash_now)
        actions.addWidget(self.btn_generate_journal, 0, 0)
        actions.addWidget(self.btn_open_journal, 0, 1)
        actions.addWidget(self.btn_print, 0, 2)
        actions.addWidget(self.btn_generate_program, 1, 0)
        actions.addWidget(self.btn_open_program, 1, 1)
        actions.addWidget(self.btn_open_folder, 1, 2)
        actions.addWidget(self.btn_check_monitor, 2, 0)
        actions.addWidget(self.btn_import_flash, 2, 1, 1, 2)
        root.addLayout(actions)

        # Ожидающие изменения НПА
        self.pending_group = QGroupBox("Обнаруженные изменения НПА")
        p_layout = QVBoxLayout(self.pending_group)
        self.pending_table = QTableWidget(0, 3)
        self.pending_table.setHorizontalHeaderLabels(["Заголовок", "Источник", "Статус"])
        self.pending_table.horizontalHeader().setStretchLastSection(True)
        self.pending_table.setColumnWidth(0, 500)
        self.pending_table.setColumnWidth(1, 240)
        self.pending_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.pending_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.pending_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.pending_table.setMaximumHeight(150)
        p_layout.addWidget(self.pending_table)
        p_buttons = QHBoxLayout()
        self.btn_pending_process = QPushButton("Подключить флешку / перенести акт")
        self.btn_pending_process.setObjectName("primary")
        self.btn_pending_dismiss = QPushButton("Отклонить")
        self.btn_pending_process.clicked.connect(self._process_selected_pending)
        self.btn_pending_dismiss.clicked.connect(self._dismiss_selected_pending)
        p_buttons.addWidget(self.btn_pending_process)
        p_buttons.addWidget(self.btn_pending_dismiss)
        p_buttons.addStretch(1)
        p_layout.addLayout(p_buttons)
        root.addWidget(self.pending_group)

        # Подсказка/статус
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setObjectName("hint")
        root.addWidget(self.status_label)
        root.addStretch(1)

        self.refresh_status()

    @staticmethod
    def _make_card() -> QLabel:
        label = QLabel()
        label.setObjectName("card")
        label.setWordWrap(True)
        label.setMinimumHeight(96)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        return label

    @staticmethod
    def _card_html(title: str, value: str, detail: str = "") -> str:
        detail_html = (
            f"<div style='color:#64748b;font-size:11px;font-weight:400;margin-top:4px;'>{detail}</div>"
            if detail
            else ""
        )
        return (
            f"<div style='color:#64748b;font-size:11px;font-weight:600;'>{title}</div>"
            f"<div style='color:#0f2a4a;font-size:15px;font-weight:700;margin-top:6px;'>{value}</div>"
            f"{detail_html}"
        )

    def refresh_status(self) -> None:
        s = self.service.settings
        st = self.service.status_summary()
        configured = bool(s.configured)

        if not configured:
            self.subtitle.setText("Приложение ещё не настроено — откройте «Настройки»")
            self.card_journal.setText(
                self._card_html("Журнал", "Требуется настройка", "Укажите учреждение и папку")
            )
            self.card_program.setText(self._card_html("Программа", "Требуется настройка"))
            self.card_monitor.setText(self._card_html("Мониторинг НПА", "Не запущен"))
            self.status_label.setText(
                "Заполните настройки: наименование учреждения, руководитель, ответственное лицо, "
                "папка сохранения, режим работы и при необходимости лагерь."
            )
            self.pending_group.setVisible(False)
            return

        inst = s.institution_name
        self.subtitle.setText(
            f"{inst} · {s.city}" if s.city else inst
        )

        journal_detail = Path(st["journal_path"]).name
        if st["journal_exists"]:
            import openpyxl

            rows_text = ""
            try:
                wb = openpyxl.load_workbook(st["journal_path"], read_only=True)
                if "Журнал" in wb.sheetnames:
                    ws = wb["Журнал"]
                    rows_text = f" · строк: {max(0, ws.max_row - 2)}"
                wb.close()
            except Exception:
                pass
            journal_value = f"Сформирован за {st['year']} год{rows_text}"
        else:
            journal_value = f"Не сформирован за {st['year']} год"
        self.card_journal.setText(
            self._card_html(f"Журнал · {st['year']} год", journal_value, journal_detail)
        )

        if st["program_exists"]:
            approval = st.get("program_approval_date")
            approval_text = f"Дата утверждения: {format_ru_date(approval)}" if approval else "Файл сформирован"
            program_value = "Сформирована"
        else:
            approval_text = "Файл ещё не сформирован"
            program_value = "Не сформирована"
        self.card_program.setText(
            self._card_html("Программа производственного контроля", program_value, approval_text)
        )

        pending = self.service.pending_changes(("need_flash", "flash_waiting", "document_found"))
        last = st.get("last_monitor_at") or ""
        last_text = "ещё не проверялся"
        if last:
            try:
                from datetime import datetime

                last_text = "последняя проверка: " + datetime.fromisoformat(last).strftime(
                    "%d.%m.%Y %H:%M"
                )
            except ValueError:
                last_text = f"последняя проверка: {last}"
        if pending:
            monitor_value = f"Есть изменения: {len(pending)}"
            monitor_detail = "Требуется флешка КонсультантПлюс"
        else:
            monitor_value = "Изменений не обнаружено"
            monitor_detail = last_text
        self.card_monitor.setText(
            self._card_html("Мониторинг НПА", monitor_value, monitor_detail)
        )

        self._refresh_pending_table(pending)
        self.pending_group.setVisible(bool(pending))

    def _refresh_pending_table(self, pending: list[dict]) -> None:
        self.pending_table.setRowCount(len(pending))
        status_labels = {
            "need_flash": "Ожидает флешку",
            "flash_waiting": "Ожидает подключения флешки",
            "document_found": "Документ найден",
        }
        for row, item in enumerate(pending):
            title = QTableWidgetItem(item.get("title", ""))
            title.setToolTip(item.get("url", ""))
            self.pending_table.setItem(row, 0, title)
            self.pending_table.setItem(row, 1, QTableWidgetItem(item.get("source", "")))
            self.pending_table.setItem(
                row, 2, QTableWidgetItem(status_labels.get(item.get("status", ""), item.get("status", "")))
            )
        if pending:
            self.pending_table.selectRow(0)

    def _selected_pending(self) -> dict | None:
        rows = {idx.row() for idx in self.pending_table.selectedIndexes()}
        pending = self.service.pending_changes(("need_flash", "flash_waiting", "document_found"))
        if not rows:
            return None
        row = min(rows)
        if 0 <= row < len(pending):
            return pending[row]
        return None

    def _process_selected_pending(self) -> None:
        item = self._selected_pending()
        if not item:
            self.status_label.setText("Выберите запись об изменении НПА в таблице.")
            return
        self.controller.process_pending_change(item)

    def _dismiss_selected_pending(self) -> None:
        item = self._selected_pending()
        if not item:
            return
        self.service.dismiss_pending(int(item["id"]))
        self.refresh_status()
        self.status_label.setText("Изменение отклонено.")

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.controller.allow_close:
            event.accept()
            return
        if self.controller.tray.isVisible():
            event.ignore()
            self.hide()
            if not self.controller.tray_hint_shown:
                self.controller.tray_hint_shown = True
                self.controller.tray.showMessage(
                    "Журнал производственного контроля",
                    "Приложение свёрнуто в трей. Для открытия дважды щёлкните по значку.",
                )
        else:
            event.accept()
            self.controller.allow_close = True
            self.controller.app.quit()
