from __future__ import annotations

from prodkontrol.models import (
    CampSettings,
    CampShift,
    Settings,
    WorkSchedule,
    format_ru_date,
    parse_iso_date,
)


def test_settings_roundtrip():
    s = Settings(institution_name="Учреждение", city="Тула", head_name="Иванов И.И.")
    s.work_schedule = WorkSchedule(month_from=9, year_from=2026, month_to=5, year_to=2027)
    s.camp = CampSettings(
        enabled=True,
        shifts=[CampShift("1 смена", "2027-06-01", "2027-06-21")],
        meals=False,
    )
    restored = Settings.from_dict(s.to_dict())
    assert restored.institution_name == "Учреждение"
    assert restored.work_schedule.month_from == 9
    assert restored.work_schedule.year_to == 2027
    assert restored.camp.enabled is True
    assert restored.camp.shifts[0].start_date == "2027-06-01"
    assert restored.camp.meals is False


def test_validation_requires_core_fields(settings):
    assert settings.validation_errors() == []
    settings.institution_name = ""
    settings.head_name = ""
    errors = settings.validation_errors()
    assert any("наименование" in e.lower() for e in errors)
    assert any("руководителя" in e.lower() for e in errors)


def test_validation_camp_dates(settings):
    settings.camp.shifts = [CampShift("Смена", "2027-06-21", "2027-06-01")]
    errors = settings.validation_errors()
    assert any("раньше" in e for e in errors)


def test_date_helpers():
    assert parse_iso_date("01.09.2026").isoformat() == "2026-09-01"
    assert format_ru_date("2026-09-01") == "01.09.2026"
    assert format_ru_date("2026-09-01", "long") == "«01» сентября 2026 г."
    assert format_ru_date("", "long") == ""


def test_default_autostart_enabled():
    assert Settings().autostart is True


def test_journal_print_start_settings_roundtrip():
    s = Settings(
        journal_print_mode="date",
        journal_print_start_date="2026-10-01",
        journal_print_start_page=12,
        journal_print_include_title=False,
        journal_print_include_acts=False,
    )
    restored = Settings.from_dict(s.to_dict())
    assert restored.journal_print_mode == "date"
    assert restored.journal_print_start_date == "2026-10-01"
    assert restored.journal_print_start_page == 12
    assert restored.journal_print_include_title is False
    assert restored.journal_print_include_acts is False
    bad = Settings.from_dict(
        {
            "journal_print_mode": "unknown",
            "journal_print_start_date": "not-a-date",
            "journal_print_start_page": 0,
        }
    )
    assert bad.journal_print_mode == "all"
    assert bad.journal_print_start_date == ""
    assert bad.journal_print_start_page == 1
