from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from prodkontrol.flash import FlashCandidate
from prodkontrol.models import Settings
from prodkontrol.service import AppService
from prodkontrol.storage import ConfigStore, Database
from prodkontrol.ui.change_dialogs import (
    ActConfirmDialog,
    FlashCandidatesDialog,
)
from prodkontrol.ui.main_window import MainWindow
from prodkontrol.ui.print_dialog import PrintDialog
from prodkontrol.ui.settings_dialog import SettingsDialog


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


class _Tray:
    def isVisible(self):
        return False


class _StubController:
    def __init__(self):
        self.tray = _Tray()
        self.tray_hint_shown = False
        self.allow_close = True
        self.app = QApplication.instance()

    def open_settings_dialog(self):
        pass

    def generate_journal(self, show_message=True):
        pass

    def open_journal(self):
        pass

    def open_print_dialog(self):
        pass

    def generate_program(self, show_message=True):
        pass

    def open_program(self):
        pass

    def open_folder(self):
        pass

    def check_monitor_now(self, manual=True):
        pass

    def import_from_flash_now(self):
        pass

    def process_pending_change(self, item):
        pass


def test_settings_dialog_collect(tmp_path, settings, qapp):
    dialog = SettingsDialog(settings)
    dialog.institution_name.setText("Новое учреждение")
    dialog.city.setText("Калуга")
    dialog.buildings_count.setValue(3)
    dialog.floors_count.setValue(4)
    dialog.territory_area.setValue(1250.5)
    dialog.ws_month_from = dialog.month_from
    dialog.camp_meals.setChecked(False)
    dialog.camp_sleep.setChecked(False)
    dialog._add_shift_row()
    assert dialog.shifts_table.rowCount() == 2
    collected = dialog._collect()
    assert collected.institution_name == "Новое учреждение"
    assert collected.city == "Калуга"
    assert collected.buildings_count == 3
    assert collected.floors_count == 4
    assert collected.territory_area_m2 == pytest.approx(1250.5)
    assert collected.camp.meals is False
    assert collected.camp.daytime_sleep is False
    assert len(collected.camp.shifts) == 2
    # Настройка начала печати журнала
    assert collected.journal_print_mode == "all"
    dialog.print_date_radio.setChecked(True)
    collected_date = dialog._collect()
    assert collected_date.journal_print_mode == "date"
    assert collected_date.journal_print_start_date
    dialog.print_page_radio.setChecked(True)
    dialog.print_start_page.setValue(15)
    dialog.include_title_cb.setChecked(False)
    dialog.include_acts_cb.setChecked(False)
    collected_page = dialog._collect()
    assert collected_page.journal_print_mode == "page"
    assert collected_page.journal_print_start_page == 15
    assert collected_page.journal_print_include_title is False
    assert collected_page.journal_print_include_acts is False


def test_main_window_refresh(tmp_path, settings, qapp):
    config = ConfigStore(tmp_path / "s.json")
    config.save(settings)
    service = AppService(config, Database(tmp_path / "db.sqlite"))
    try:
        service.settings = settings
        window = MainWindow(service, _StubController())
        window.refresh_status()
        assert "Настройки" not in window.subtitle.text() or settings.institution_name in window.subtitle.text()
        assert settings.institution_name in window.subtitle.text()
        assert window.card_journal.text()
    finally:
        service.db.close()


def test_act_confirm_dialog_validation(tmp_path, qapp):
    p = tmp_path / "act.txt"
    p.write_text("текст", encoding="utf-8")
    dialog = ActConfirmDialog(
        p,
        {
            "title": "Об утверждении изменений в СП 2.4.2.4283-26",
            "doc_type": "Постановление",
            "number": "12",
            "date": "01.09.2026",
            "effective_from": "01.10.2026",
            "preview": "фрагмент",
        },
    )
    assert dialog.title.text()
    dialog._on_accept()
    assert dialog.result_meta is not None
    assert dialog.result_meta["effective_from"] == "2026-10-01"
    assert dialog.result_meta["number"] == "12"


def test_flash_candidates_dialog(tmp_path, qapp):
    cands = [
        FlashCandidate(
            path=str(tmp_path / "a.txt"),
            drive="E:\\",
            name="a.txt",
            score=85,
            size=10,
            modified="01.10.2026 12:00",
            preview="СП 2.4.2.4283-26",
        )
    ]
    dialog = FlashCandidatesDialog(cands)
    dialog._choose()
    assert dialog.selected is not None
    assert dialog.selected.name == "a.txt"


def test_print_dialog_opens_without_file(tmp_path, settings, qapp):
    config = ConfigStore(tmp_path / "s.json")
    config.save(settings)
    service = AppService(config, Database(tmp_path / "db.sqlite"))
    try:
        service.settings = settings
        dialog = PrintDialog(service)
        assert "файл ещё не сформирован" in dialog.pages_label.text().lower()
    finally:
        service.db.close()
