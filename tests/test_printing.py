from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from prodkontrol.printing import JournalPageCounts, find_journal_row_for_date


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_find_journal_row_for_date_by_planned_date():
    sample = Path(__file__).resolve().parents[1] / "samples" / "Журнал производственного контроля_2026.xlsx"
    assert find_journal_row_for_date(sample, date(2026, 9, 1)) == 3
    row_oct = find_journal_row_for_date(sample, date(2026, 10, 1))
    assert row_oct is not None and row_oct > 3
    assert find_journal_row_for_date(sample, date(2026, 12, 1)) > row_oct
    assert find_journal_row_for_date(sample, date(2027, 1, 1)) is None


def test_print_dialog_applies_start_page_and_date(monkeypatch, tmp_path, settings, qapp):
    from prodkontrol.service import AppService
    from prodkontrol.storage import ConfigStore, Database
    from prodkontrol.ui.print_dialog import PrintDialog

    sample = Path(__file__).resolve().parents[1] / "samples" / "Журнал производственного контроля_2026.xlsx"
    monkeypatch.setattr("prodkontrol.ui.print_dialog.journal_path", lambda s, y: sample)
    monkeypatch.setattr(
        "prodkontrol.ui.print_dialog.excel_journal_page_counts",
        lambda *a, **k: JournalPageCounts(title=1, acts=1, journal=65),
    )
    monkeypatch.setattr(
        "prodkontrol.ui.print_dialog.journal_start_page_for_date", lambda *a, **k: 17
    )
    config = ConfigStore(tmp_path / "s.json")
    config.save(settings)
    service = AppService(config, Database(tmp_path / "db.sqlite"))
    try:
        service.settings = settings
        settings.journal_print_mode = "page"
        settings.journal_print_start_page = 12
        dialog = PrintDialog(service)
        assert dialog.range_radio.isChecked()
        assert dialog.from_spin.value() == 12
        assert dialog.to_spin.value() == 65
        assert "титульный лист — 1" in dialog.composition_info_label.text()
        assert "нормативная база — 1" in dialog.composition_info_label.text()
        assert "К печати всего: 56 л." in dialog.composition_info_label.text()
        dialog.close()

        settings.journal_print_mode = "date"
        settings.journal_print_start_date = "2026-10-01"
        dialog = PrintDialog(service)
        assert dialog.range_radio.isChecked()
        assert dialog.from_spin.value() == 17
        assert dialog.to_spin.value() == 65
        assert "01.10.2026" in dialog.range_info_label.text()
        dialog.close()

        settings.journal_print_mode = "all"
        dialog = PrintDialog(service)
        assert dialog.all_radio.isChecked()
        assert dialog.composition_info_label.text().startswith("К печати всего: 67 л.")
        # Без титульного листа и нормативной базы — только выбранный диапазон журнала
        dialog.range_radio.setChecked(True)
        dialog.from_spin.setValue(10)
        dialog.to_spin.setValue(20)
        dialog.include_title_cb.setChecked(False)
        dialog.include_acts_cb.setChecked(False)
        assert "только листы журнала с 10 по 20" in dialog.composition_info_label.text()
        dialog.close()
    finally:
        service.db.close()
