from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from ..models import (
    MONTH_NAMES,
    WEEKDAY_NAMES,
    CampShift,
    Settings,
    parse_iso_date,
)
from ..printing import default_printer, list_printers, open_printer_preferences


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки приложения")
        self.resize(860, 680)
        self._source = settings
        self.settings = Settings.from_dict(settings.to_dict())

        root = QVBoxLayout(self)
        tabs = QTabWidget()
        root.addWidget(tabs)

        tabs.addTab(self._build_institution_tab(), "Учреждение")
        tabs.addTab(self._build_schedule_tab(), "Режим работы")
        tabs.addTab(self._build_camp_tab(), "Лагерь")
        tabs.addTab(self._build_folder_print_tab(), "Папка и печать")
        tabs.addTab(self._build_monitor_tab(), "Мониторинг НПА")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # --------------------------------------------------------------- helpers
    @staticmethod
    def _weekday_checks(selected: list[int]) -> dict[int, QCheckBox]:
        result: dict[int, QCheckBox] = {}
        for i, name in enumerate(WEEKDAY_NAMES):
            cb = QCheckBox(name)
            cb.setChecked(i in selected)
            result[i] = cb
        return result

    @staticmethod
    def _time_edit(value: str) -> QTimeEdit:
        edit = QTimeEdit()
        edit.setDisplayFormat("HH:mm")
        parts = (value or "08:00").split(":")
        try:
            h, m = int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
        except (ValueError, IndexError):
            h, m = 8, 0
        edit.setTime(QTime(max(0, min(23, h)), max(0, min(59, m))))
        return edit

    # ------------------------------------------------------------- institution
    def _build_institution_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        s = self.settings

        g1 = QGroupBox("Учреждение")
        f1 = QFormLayout(g1)
        self.institution_name = QLineEdit(s.institution_name)
        self.institution_name.setPlaceholderText("Например: МБУ ДО «Дом детского творчества»")
        self.city = QLineEdit(s.city)
        self.city.setPlaceholderText("Населённый пункт")
        self.buildings_count = QSpinBox()
        self.buildings_count.setRange(1, 100)
        self.buildings_count.setValue(s.buildings_count)
        self.floors_count = QSpinBox()
        self.floors_count.setRange(1, 100)
        self.floors_count.setValue(s.floors_count)
        self.territory_area = QDoubleSpinBox()
        self.territory_area.setRange(0, 1_000_000)
        self.territory_area.setDecimals(1)
        self.territory_area.setSuffix(" м²")
        self.territory_area.setValue(s.territory_area_m2)
        f1.addRow("Наименование учреждения:", self.institution_name)
        f1.addRow("Город:", self.city)
        f1.addRow("Количество зданий:", self.buildings_count)
        f1.addRow("Этажность:", self.floors_count)
        f1.addRow("Площадь прилегающей территории:", self.territory_area)
        layout.addWidget(g1)

        g2 = QGroupBox("Руководитель учреждения")
        f2 = QFormLayout(g2)
        self.head_position = QLineEdit(s.head_position)
        self.head_name = QLineEdit(s.head_name)
        self.head_name.setPlaceholderText("Фамилия И.О.")
        f2.addRow("Должность:", self.head_position)
        f2.addRow("Ф.И.О.:", self.head_name)
        layout.addWidget(g2)

        g3 = QGroupBox("Ответственное лицо учреждения")
        f3 = QFormLayout(g3)
        self.responsible_position = QLineEdit(s.responsible_position)
        self.responsible_name = QLineEdit(s.responsible_name)
        self.responsible_name.setPlaceholderText("Фамилия И.О.")
        f3.addRow("Должность:", self.responsible_position)
        f3.addRow("Ф.И.О.:", self.responsible_name)
        layout.addWidget(g3)

        hint = QLabel(
            "Ф.И.О. руководителя и ответственного лица включаются в программу, журнал и "
            "гриф утверждения."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return w

    # ---------------------------------------------------------------- schedule
    def _build_schedule_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        ws = self.settings.work_schedule
        self.ws_enabled = QCheckBox("Учитывать режим работы учреждения при формировании журнала")
        self.ws_enabled.setChecked(ws.enabled)
        layout.addWidget(self.ws_enabled)

        g = QGroupBox("Период работы учреждения")
        grid = QGridLayout(g)
        self.month_from = QComboBox()
        for i in range(1, 13):
            self.month_from.addItem(MONTH_NAMES[i], i)
        self.month_from.setCurrentIndex(max(0, min(11, ws.month_from - 1)))
        self.year_from = QSpinBox()
        self.year_from.setRange(2000, 2100)
        self.year_from.setValue(ws.year_from)
        self.month_to = QComboBox()
        for i in range(1, 13):
            self.month_to.addItem(MONTH_NAMES[i], i)
        self.month_to.setCurrentIndex(max(0, min(11, ws.month_to - 1)))
        self.year_to = QSpinBox()
        self.year_to.setRange(2000, 2100)
        self.year_to.setValue(ws.year_to)
        grid.addWidget(QLabel("С:"), 0, 0)
        grid.addWidget(self.month_from, 0, 1)
        grid.addWidget(self.year_from, 0, 2)
        grid.addWidget(QLabel("По:"), 1, 0)
        grid.addWidget(self.month_to, 1, 1)
        grid.addWidget(self.year_to, 1, 2)
        grid.setColumnStretch(3, 1)
        layout.addWidget(g)

        g2 = QGroupBox("Дни недели")
        days_layout = QGridLayout(g2)
        self.ws_weekdays = self._weekday_checks(ws.weekdays)
        for i, cb in self.ws_weekdays.items():
            days_layout.addWidget(cb, i // 4, i % 4)
        layout.addWidget(g2)

        g3 = QGroupBox("Время работы")
        h = QHBoxLayout(g3)
        self.ws_time_from = self._time_edit(ws.time_from)
        self.ws_time_to = self._time_edit(ws.time_to)
        h.addWidget(QLabel("С:"))
        h.addWidget(self.ws_time_from)
        h.addWidget(QLabel("По:"))
        h.addWidget(self.ws_time_to)
        h.addStretch(1)
        layout.addWidget(g3)

        hint = QLabel(
            "Режим работы учреждения используется для ежедневных и периодических проверок "
            "основной деятельности. Для лагеря дневного пребывания режим учреждения не "
            "применяется — используются даты смен и режим лагеря на вкладке «Лагерь»."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return w

    # -------------------------------------------------------------------- camp
    def _build_camp_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        camp = self.settings.camp

        self.camp_enabled = QCheckBox("Организуется лагерь дневного пребывания на базе учреждения")
        self.camp_enabled.setChecked(camp.enabled)
        layout.addWidget(self.camp_enabled)

        g = QGroupBox("Смены лагеря")
        v = QVBoxLayout(g)
        self.shifts_table = QTableWidget(0, 3)
        self.shifts_table.setHorizontalHeaderLabels(["Название смены", "Дата начала", "Дата окончания"])
        self.shifts_table.horizontalHeader().setStretchLastSection(True)
        self.shifts_table.setColumnWidth(0, 220)
        self.shifts_table.setColumnWidth(1, 150)
        self.shifts_table.setColumnWidth(2, 150)
        self.shifts_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        v.addWidget(self.shifts_table)
        btns = QHBoxLayout()
        self.add_shift_btn = QPushButton("Добавить смену")
        self.add_shift_btn.clicked.connect(self._add_shift_row)
        self.remove_shift_btn = QPushButton("Удалить выбранную смену")
        self.remove_shift_btn.clicked.connect(self._remove_shift_row)
        btns.addWidget(self.add_shift_btn)
        btns.addWidget(self.remove_shift_btn)
        btns.addStretch(1)
        v.addLayout(btns)
        for shift in camp.shifts:
            self._add_shift_row(shift)
        layout.addWidget(g)

        g2 = QGroupBox("Режим работы лагеря")
        grid = QGridLayout(g2)
        self.camp_weekdays = self._weekday_checks(camp.weekdays)
        for i, cb in self.camp_weekdays.items():
            grid.addWidget(cb, i // 4, i % 4)
        grid.addWidget(QLabel("Время работы:"), 2, 0)
        self.camp_time_from = self._time_edit(camp.time_from)
        self.camp_time_to = self._time_edit(camp.time_to)
        grid.addWidget(self.camp_time_from, 2, 1)
        grid.addWidget(QLabel("—"), 2, 2)
        grid.addWidget(self.camp_time_to, 2, 3)
        self.camp_meals = QCheckBox("Организуется питание детей")
        self.camp_meals.setChecked(camp.meals)
        self.camp_sleep = QCheckBox("Организуется дневной сон")
        self.camp_sleep.setChecked(camp.daytime_sleep)
        grid.addWidget(self.camp_meals, 3, 0, 1, 2)
        grid.addWidget(self.camp_sleep, 4, 0, 1, 2)
        layout.addWidget(g2)

        hint = QLabel(
            "Даты смен используются для сменных мероприятий: уведомление Роспотребнадзора, "
            "проверка готовности, приём детей, ежедневные проверки в период смены. "
            "В период смены общесанитарные ежедневные проверки также формируются по времени лагеря."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return w

    def _add_shift_row(self, shift: CampShift | None = None) -> None:
        row = self.shifts_table.rowCount()
        self.shifts_table.insertRow(row)
        name = shift.name if shift else f"{row + 1} смена"
        self.shifts_table.setItem(row, 0, QTableWidgetItem(name))
        start_default = date.today() + timedelta(days=30)
        end_default = start_default + timedelta(days=20)
        start = shift.start() if shift and shift.start() else start_default
        end = shift.end() if shift and shift.end() else end_default
        start_edit = QDateEdit()
        start_edit.setCalendarPopup(True)
        start_edit.setDisplayFormat("dd.MM.yyyy")
        start_edit.setDate(QDate(start.year, start.month, start.day))
        end_edit = QDateEdit()
        end_edit.setCalendarPopup(True)
        end_edit.setDisplayFormat("dd.MM.yyyy")
        end_edit.setDate(QDate(end.year, end.month, end.day))
        self.shifts_table.setCellWidget(row, 1, start_edit)
        self.shifts_table.setCellWidget(row, 2, end_edit)

    def _remove_shift_row(self) -> None:
        rows = sorted({i.row() for i in self.shifts_table.selectedIndexes()}, reverse=True)
        if not rows and self.shifts_table.rowCount():
            rows = [self.shifts_table.rowCount() - 1]
        for row in rows:
            self.shifts_table.removeRow(row)

    # ---------------------------------------------------------- folder/print
    def _build_folder_print_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        s = self.settings
        g = QGroupBox("Папка сохранения журнала и программы")
        h = QHBoxLayout(g)
        self.save_folder = QLineEdit(s.save_folder)
        browse = QPushButton("Выбрать…")
        browse.clicked.connect(self._browse_folder)
        h.addWidget(self.save_folder, 1)
        h.addWidget(browse)
        layout.addWidget(g)

        g2 = QGroupBox("Печать")
        f = QFormLayout(g2)
        self.printer = QComboBox()
        printers = list_printers()
        current = s.printer_name or default_printer()
        if current and current not in printers:
            printers.insert(0, current)
        self.printer.addItems(printers)
        if current:
            self.printer.setCurrentText(current)
        printer_row = QHBoxLayout()
        printer_row.addWidget(self.printer, 1)
        pref_btn = QPushButton("Настройка принтера…")
        pref_btn.clicked.connect(self._open_printer_settings)
        printer_row.addWidget(pref_btn)
        f.addRow("Устройство вывода печати:", printer_row)

        self.paper_size = QComboBox()
        self.paper_size.addItems(["A4", "A3", "Letter"])
        idx = self.paper_size.findText(s.paper_size or "A4")
        self.paper_size.setCurrentIndex(idx if idx >= 0 else 0)
        f.addRow("Формат бумаги для журнала:", self.paper_size)

        self.autostart = QCheckBox("Запускать приложение при входе в Windows (свёрнутым в трей)")
        self.autostart.setChecked(bool(s.autostart))
        f.addRow(self.autostart)
        layout.addWidget(g2)

        g3 = QGroupBox("Печать журнала")
        v3 = QVBoxLayout(g3)
        self.include_title_cb = QCheckBox("С титульным листом")
        self.include_title_cb.setChecked(bool(s.journal_print_include_title))
        self.include_acts_cb = QCheckBox(
            "С нормативной базой (лист «Нормативные акты»)"
        )
        self.include_acts_cb.setChecked(bool(s.journal_print_include_acts))
        v3.addWidget(self.include_title_cb)
        v3.addWidget(self.include_acts_cb)
        self.print_all_radio = QRadioButton("Весь журнал (с первой страницы)")
        self.print_date_radio = QRadioButton("С даты:")
        date_row = QHBoxLayout()
        date_row.addWidget(self.print_date_radio)
        self.print_start_date = QDateEdit()
        self.print_start_date.setCalendarPopup(True)
        self.print_start_date.setDisplayFormat("dd.MM.yyyy")
        start_date = parse_iso_date(s.journal_print_start_date) or date.today()
        self.print_start_date.setDate(
            QDate(start_date.year, start_date.month, start_date.day)
        )
        date_row.addWidget(self.print_start_date)
        date_row.addStretch(1)
        v3.addWidget(self.print_all_radio)
        v3.addLayout(date_row)

        page_row = QHBoxLayout()
        self.print_page_radio = QRadioButton("Со страницы №:")
        self.print_start_page = QSpinBox()
        self.print_start_page.setRange(1, 9999)
        self.print_start_page.setValue(max(1, int(s.journal_print_start_page)))
        page_row.addWidget(self.print_page_radio)
        page_row.addWidget(self.print_start_page)
        page_row.addStretch(1)
        v3.addLayout(page_row)
        if s.journal_print_mode == "date":
            self.print_date_radio.setChecked(True)
        elif s.journal_print_mode == "page":
            self.print_page_radio.setChecked(True)
        else:
            self.print_all_radio.setChecked(True)
        self.print_date_radio.toggled.connect(self._update_print_start_enabled)
        self.print_page_radio.toggled.connect(self._update_print_start_enabled)
        self._update_print_start_enabled()
        layout.addWidget(g3)

        hint = QLabel(
            "Журнал формируется в одном файле на год и перезаписывается без создания копий. "
            "В составе печати можно включить титульный лист и лист «Нормативные акты»; если оба "
            "флажка сняты, печатается только выбранный диапазон листов таблицы журнала. "
            "Начало печати задаётся с даты или с номера листа; диапазон можно изменить в окне печати. "
            "Предварительный просмотр показывает страницы в том виде, как они будут выведены на печать."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return w

    def _update_print_start_enabled(self) -> None:
        self.print_start_date.setEnabled(self.print_date_radio.isChecked())
        self.print_start_page.setEnabled(self.print_page_radio.isChecked())

    def _browse_folder(self) -> None:
        start = self.save_folder.text().strip() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Папка сохранения журнала", start)
        if folder:
            self.save_folder.setText(folder)

    def _open_printer_settings(self) -> None:
        name = self.printer.currentText().strip()
        if not name:
            QMessageBox.information(self, "Принтер", "Сначала выберите принтер в списке.")
            return
        try:
            open_printer_preferences(name)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Принтер", f"Не удалось открыть настройки принтера: {exc}")

    # --------------------------------------------------------------- monitoring
    def _build_monitor_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        s = self.settings
        self.monitor_enabled = QCheckBox("Периодически проверять изменения НПА в Интернете")
        self.monitor_enabled.setChecked(s.monitor_enabled)
        layout.addWidget(self.monitor_enabled)

        g = QGroupBox("Периодичность и источники")
        f = QFormLayout(g)
        self.monitor_interval = QSpinBox()
        self.monitor_interval.setRange(1, 168)
        self.monitor_interval.setSuffix(" ч")
        self.monitor_interval.setValue(s.monitor_interval_hours)
        f.addRow("Интервал проверки:", self.monitor_interval)
        self.monitor_sources = QPlainTextEdit("\n".join(s.monitor_sources))
        self.monitor_sources.setPlaceholderText("По одному адресу в строке")
        self.monitor_sources.setFixedHeight(120)
        f.addRow("Источники в Интернете:", self.monitor_sources)
        layout.addWidget(g)

        hint = QLabel(
            "При обнаружении упоминания об изменении нормативного акта приложение предложит "
            "подключить флешку КонсультантПлюс. После подключения флешки документ будет найден, "
            "скопирован в папку журнала и после подтверждения применён: обновятся лист "
            "нормативных актов, программа (дата утверждения — дата вступления в силу) и журнал "
            "с даты вступления изменения в силу."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return w

    # ------------------------------------------------------------------ accept
    def _collect(self) -> Settings:
        s = Settings.from_dict(self._source.to_dict())
        s.institution_name = self.institution_name.text().strip()
        s.city = self.city.text().strip()
        s.head_position = self.head_position.text().strip()
        s.head_name = self.head_name.text().strip()
        s.responsible_position = self.responsible_position.text().strip()
        s.responsible_name = self.responsible_name.text().strip()
        s.buildings_count = int(self.buildings_count.value())
        s.floors_count = int(self.floors_count.value())
        s.territory_area_m2 = float(self.territory_area.value())

        ws = s.work_schedule
        ws.enabled = self.ws_enabled.isChecked()
        ws.month_from = int(self.month_from.currentData())
        ws.year_from = int(self.year_from.value())
        ws.month_to = int(self.month_to.currentData())
        ws.year_to = int(self.year_to.value())
        ws.weekdays = sorted(i for i, cb in self.ws_weekdays.items() if cb.isChecked())
        ws.time_from = self.ws_time_from.time().toString("HH:mm")
        ws.time_to = self.ws_time_to.time().toString("HH:mm")

        camp = s.camp
        camp.enabled = self.camp_enabled.isChecked()
        camp.weekdays = sorted(i for i, cb in self.camp_weekdays.items() if cb.isChecked())
        camp.time_from = self.camp_time_from.time().toString("HH:mm")
        camp.time_to = self.camp_time_to.time().toString("HH:mm")
        camp.meals = self.camp_meals.isChecked()
        camp.daytime_sleep = self.camp_sleep.isChecked()
        shifts: list[CampShift] = []
        for row in range(self.shifts_table.rowCount()):
            item = self.shifts_table.item(row, 0)
            name = item.text().strip() if item else f"{row + 1} смена"
            start_w = self.shifts_table.cellWidget(row, 1)
            end_w = self.shifts_table.cellWidget(row, 2)
            if isinstance(start_w, QDateEdit) and isinstance(end_w, QDateEdit):
                shifts.append(
                    CampShift(
                        name=name or f"{row + 1} смена",
                        start_date=start_w.date().toString("yyyy-MM-dd"),
                        end_date=end_w.date().toString("yyyy-MM-dd"),
                    )
                )
        camp.shifts = shifts

        s.save_folder = self.save_folder.text().strip()
        s.printer_name = self.printer.currentText().strip()
        s.paper_size = self.paper_size.currentText()
        if self.print_date_radio.isChecked():
            s.journal_print_mode = "date"
        elif self.print_page_radio.isChecked():
            s.journal_print_mode = "page"
        else:
            s.journal_print_mode = "all"
        s.journal_print_start_date = self.print_start_date.date().toString("yyyy-MM-dd")
        s.journal_print_start_page = int(self.print_start_page.value())
        s.journal_print_include_title = self.include_title_cb.isChecked()
        s.journal_print_include_acts = self.include_acts_cb.isChecked()
        s.autostart = self.autostart.isChecked()
        s.monitor_enabled = self.monitor_enabled.isChecked()
        s.monitor_interval_hours = int(self.monitor_interval.value())
        s.monitor_sources = [
            line.strip() for line in self.monitor_sources.toPlainText().splitlines() if line.strip()
        ]
        return s

    def _on_accept(self) -> None:
        s = self._collect()
        errors = s.validation_errors()
        ws = s.work_schedule
        if ws.enabled:
            try:
                start = date(ws.year_from, ws.month_from, 1)
                end = date(ws.year_to, ws.month_to, 1)
                if start > end:
                    errors.append("Дата начала периода работы учреждения позже даты окончания.")
            except ValueError:
                errors.append("Некорректный период работы учреждения.")
            if not ws.weekdays:
                errors.append("Не выбран ни один день недели режима работы учреждения.")
        if s.camp.enabled:
            if not s.camp.shifts:
                errors.append("Для лагеря добавьте хотя бы одну смену с датами.")
            if not s.camp.weekdays:
                errors.append("Для лагеря не выбран ни один день недели.")
        if errors:
            QMessageBox.warning(self, "Проверьте настройки", "\n".join(f"• {e}" for e in errors))
            return
        try:
            Path(s.save_folder).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "Папка сохранения", f"Не удалось создать папку: {exc}")
            return
        s.configured = True
        s.lab_plan_enabled = True
        self.settings = s
        self.accept()
