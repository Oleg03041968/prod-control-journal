from __future__ import annotations

from datetime import date

from prodkontrol.rules import (
    RULES,
    active_days,
    base_days,
    camp_days,
    generate_occurrences,
    lab_tests_for_settings,
)


def test_base_days_sep_2026(settings):
    days = base_days(2026, settings)
    assert date(2026, 8, 31) not in days
    assert date(2026, 9, 1) in days
    assert date(2026, 9, 5) not in days  # суббота
    assert days[date(2026, 9, 1)] == ("08:00", "18:00")


def test_camp_days_only_within_shift(settings):
    days = camp_days(2027, settings)
    assert date(2027, 6, 1) in days
    assert date(2027, 6, 5) not in days  # суббота
    assert date(2027, 6, 21) in days
    assert date(2027, 6, 22) not in days
    assert days[date(2027, 6, 1)] == ("08:30", "14:30")


def test_active_days_camp_overrides_time(settings):
    days = active_days(2027, settings)
    assert days[date(2027, 2, 1)] == ("08:00", "18:00")  # учреждение
    assert days[date(2027, 6, 1)] == ("08:30", "14:30")  # лагерь


def test_no_rules_before_sp_effective_date(settings):
    occ = generate_occurrences(2026, settings)
    assert occ
    assert min(o.date for o in occ) >= date(2026, 9, 1)


def test_per_building_rows(settings):
    occ = generate_occurrences(2026, settings)
    wet = [o for o in occ if o.rule_id == "wet_cleaning" and o.date == date(2026, 9, 1)]
    assert {o.building for o in wet} == {"здание 1", "здание 2"}
    assert len(wet) == 2
    assert all("500" in o.object for o in occ if o.rule_id == "territory_cleaning")


def test_monthly_general_cleaning_on_last_active_day(settings):
    occ = generate_occurrences(2026, settings)
    gc = [o for o in occ if o.rule_id == "general_cleaning" and o.date.year == 2026]
    assert gc
    sep = [o for o in gc if o.date.month == 9]
    assert sep
    assert {o.date for o in sep} == {date(2026, 9, 30)}
    assert "Сентябрь 2026" in sep[0].period_label


def test_camp_specific_rules(settings):
    occ = generate_occurrences(2027, settings)
    by_id = {}
    for o in occ:
        by_id.setdefault(o.rule_id, []).append(o)

    # Уведомление за 30 дней до смены
    assert by_id["camp_notification"][0].date == date(2027, 5, 2)
    assert by_id["camp_readiness"][0].date == date(2027, 5, 31)
    assert by_id["camp_admission"][0].date == date(2027, 6, 1)
    assert len(by_id["camp_air_disinfection"]) > 0
    assert all(o.date.month == 6 for o in by_id["camp_air_disinfection"])
    assert all(o.building in {"здание 1", "здание 2"} for o in by_id["camp_air_disinfection"])
    # Ежедневные общесанитарные проверки в период лагеря идут по времени лагеря
    wet_june = [o for o in occ if o.rule_id == "wet_cleaning" and o.date.month == 6]
    assert wet_june
    assert "08:30–14:30" in wet_june[0].period_label
    assert "лагерь" in wet_june[0].period_label


def test_camp_optional_conditions(settings):
    settings.camp.meals = False
    occ_no_meals = generate_occurrences(2027, settings)
    assert not any(o.rule_id == "camp_meals" for o in occ_no_meals)
    settings.camp.meals = True
    settings.camp.daytime_sleep = False
    occ_no_sleep = generate_occurrences(2027, settings)
    assert not any(o.rule_id == "camp_tick_check" for o in occ_no_sleep)


def test_camp_disabled_excludes_camp_rules(settings):
    settings.camp.enabled = False
    occ = generate_occurrences(2027, settings)
    assert not any(o.rule_id.startswith("camp_") for o in occ)
    assert all(o.date.month <= 5 for o in occ)


def test_rule_override_applies_from_effective_date(settings, db):
    db.add_rule_override(
        "wet_cleaning",
        "2026-11-01",
        {"requirement": "НОВОЕ ТРЕБОВАНИЕ ПОСЛЕ ИЗМЕНЕНИЯ"},
    )
    occ = generate_occurrences(2026, settings, overrides=db.rule_overrides())
    wet = [o for o in occ if o.rule_id == "wet_cleaning"]
    before = [o for o in wet if o.date < date(2026, 11, 1)]
    after = [o for o in wet if o.date >= date(2026, 11, 1)]
    assert before and after
    assert all(o.requirement != "НОВОЕ ТРЕБОВАНИЕ ПОСЛЕ ИЗМЕНЕНИЯ" for o in before)
    assert all(o.requirement == "НОВОЕ ТРЕБОВАНИЕ ПОСЛЕ ИЗМЕНЕНИЯ" for o in after)


def test_unique_rule_ids():
    ids = [r.id for r in RULES]
    assert len(ids) == len(set(ids))


def test_lab_plan_has_only_three_annual_items(settings):
    tests = lab_tests_for_settings(settings)
    assert len(tests) == 3
    assert [t.object for t in tests] == [
        "Питьевая вода (системы водоснабжения, бутилированная вода)",
        "Микроклимат помещений пребывания детей",
        "Искусственное освещение",
    ]
    assert all(t.periodicity == "1 раз в год" for t in tests)
