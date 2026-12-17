from __future__ import annotations

import calendar
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, Iterator

from .models import (
    MONTH_NAMES,
    Settings,
    format_ru_date,
    parse_iso_date,
)

# СП 2.4.2.4283-26 применяются с 01.09.2026.
BASE_RULE_EFFECTIVE = date(2026, 9, 1)


@dataclass(frozen=True)
class Rule:
    id: str
    group: str
    object_template: str
    measure: str
    requirement: str
    periodicity: str
    basis: str
    schedule_type: str
    scope: str = "both"  # both | institution | camp
    per_building: bool = False
    condition: str | None = None
    responsible_role: str = "responsible"
    weekday: int | None = None
    days_before: int = 0
    effective_from: date = BASE_RULE_EFFECTIVE


@dataclass
class Occurrence:
    rule_id: str
    date: date
    period_label: str
    object: str
    measure: str
    requirement: str
    periodicity: str
    basis: str
    responsible: str
    building: str = ""
    end_date: date | None = None

    @property
    def sort_key(self) -> tuple:
        return (self.date, self.object, self.measure, self.building)


def _norm_time(value: str, default: str = "08:00") -> str:
    text = (value or "").strip().replace(".", ":").replace(",", ":")
    if not text:
        return default
    parts = text.split(":")
    try:
        h = int(parts[0])
        m = int(parts[1]) if len(parts) > 1 else 0
    except (ValueError, IndexError):
        return default
    h = max(0, min(23, h))
    m = max(0, min(59, m))
    return f"{h:02d}:{m:02d}"


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _iter_dates(start: date, end: date) -> Iterator[date]:
    cur = start
    while cur <= end:
        yield cur
        cur += timedelta(days=1)


def base_days(year: int, settings: Settings) -> dict[date, tuple[str, str]]:
    """Дни работы учреждения по режиму работы (без лагеря)."""
    result: dict[date, tuple[str, str]] = {}
    ws = settings.work_schedule
    if not ws.enabled:
        return result
    try:
        start = date(int(ws.year_from), int(ws.month_from), 1)
        end = _month_end(int(ws.year_to), int(ws.month_to))
    except ValueError:
        return result
    if start > end:
        return result
    year_start = date(year, 1, 1)
    year_end = date(year, 12, 31)
    start = max(start, year_start)
    end = min(end, year_end)
    if start > end:
        return result
    weekdays = set(int(x) for x in ws.weekdays)
    time_range = (_norm_time(ws.time_from, "08:00"), _norm_time(ws.time_to, "18:00"))
    for d in _iter_dates(start, end):
        if d.weekday() in weekdays:
            result[d] = time_range
    return result


def camp_days(year: int, settings: Settings) -> dict[date, tuple[str, str]]:
    """Дни работы лагеря дневного пребывания по датам смен."""
    result: dict[date, tuple[str, str]] = {}
    camp = settings.camp
    if not camp.enabled:
        return result
    weekdays = set(int(x) for x in camp.weekdays)
    time_range = (_norm_time(camp.time_from, "08:30"), _norm_time(camp.time_to, "14:30"))
    year_start = date(year, 1, 1)
    year_end = date(year, 12, 31)
    for shift in camp.shifts:
        s, e = shift.start(), shift.end()
        if not s or not e or s > e:
            continue
        for d in _iter_dates(max(s, year_start), min(e, year_end)):
            if d.weekday() in weekdays:
                result[d] = time_range
    return result


def active_days(year: int, settings: Settings) -> dict[date, tuple[str, str]]:
    days = base_days(year, settings)
    days.update(camp_days(year, settings))
    return days


def _day_range_label(d: date, window: tuple[str, str], camp: bool = False) -> str:
    suffix = " (лагерь)" if camp else ""
    return f"{d.strftime('%d.%m.%Y')}, {window[0]}–{window[1]}{suffix}"


def _scope_days(year: int, settings: Settings, scope: str) -> tuple[dict[date, tuple[str, str]], set[date]]:
    b = base_days(year, settings)
    c = camp_days(year, settings)
    if scope == "camp":
        return c, set(c)
    if scope == "institution":
        return b, set()
    merged = dict(b)
    merged.update(c)
    return merged, set(c)


def _rule_versions(rule: Rule, overrides: list[dict[str, Any]]) -> list[tuple[date, Rule]]:
    """Версии правила: базовая и переопределения с даты вступления в силу."""
    versions: list[tuple[date, Rule]] = [(rule.effective_from, rule)]
    for ov in sorted(overrides, key=lambda x: x.get("effective_from", "")):
        eff = parse_iso_date(ov.get("effective_from"))
        if not eff:
            continue
        data = ov.get("data") or {}
        allowed = {
            "object_template",
            "measure",
            "requirement",
            "periodicity",
            "basis",
            "schedule_type",
            "scope",
            "per_building",
            "condition",
            "responsible_role",
            "weekday",
            "days_before",
        }
        kwargs = {k: v for k, v in data.items() if k in allowed}
        if "effective_from" in data:
            parsed = parse_iso_date(data["effective_from"])
            if parsed:
                eff = parsed
        if not kwargs:
            kwargs = {}
        new_rule = replace(rule, **kwargs, effective_from=eff)
        versions.append((eff, new_rule))
    versions.sort(key=lambda x: x[0])
    # Убираем дублирующиеся даты, оставляя последнюю версию
    merged: list[tuple[date, Rule]] = []
    for eff, r in versions:
        if merged and merged[-1][0] == eff:
            merged[-1] = (eff, r)
        else:
            merged.append((eff, r))
    return merged


def _version_intervals(
    versions: list[tuple[date, Rule]], year_start: date, year_end: date
) -> Iterator[tuple[Rule, date, date]]:
    for idx, (eff, rule) in enumerate(versions):
        seg_start = max(eff, year_start)
        if idx + 1 < len(versions):
            seg_end = min(versions[idx + 1][0] - timedelta(days=1), year_end)
        else:
            seg_end = year_end
        if seg_start <= seg_end:
            yield rule, seg_start, seg_end


def _substitute_object(template: str, settings: Settings, building: str = "") -> str:
    area = f"{settings.territory_area_m2:g}" if settings.territory_area_m2 else "—"
    text = template.format(
        territory_area=area,
        buildings=settings.buildings_count,
        floors=settings.floors_count,
    )
    if building:
        text = f"{text}, {building}"
    return text


def _responsible(rule: Rule, settings: Settings) -> str:
    if rule.responsible_role == "head":
        return " ".join(x for x in (settings.head_position, settings.head_name) if x).strip()
    return " ".join(
        x for x in (settings.responsible_position, settings.responsible_name) if x
    ).strip()


def condition_ok(rule: Rule, settings: Settings) -> bool:
    if rule.scope == "camp" and not settings.camp.enabled:
        return False
    if rule.condition == "camp_meals":
        return bool(settings.camp.enabled and settings.camp.meals)
    if rule.condition == "camp_sleep":
        return bool(settings.camp.enabled and settings.camp.daytime_sleep)
    return True


_condition_ok = condition_ok


def responsible_for_rule(rule: Rule, settings: Settings) -> str:
    return _responsible(rule, settings)


def effective_rules(
    settings: Settings,
    on_date: date | None = None,
    overrides: list[dict[str, Any]] | None = None,
) -> list[Rule]:
    """Правила, действующие на указанную дату, с учётом переопределений."""
    on_date = on_date or date.today()
    overrides_by_rule: dict[str, list[dict[str, Any]]] = {}
    for ov in overrides or []:
        overrides_by_rule.setdefault(ov.get("rule_id", ""), []).append(ov)
    result: list[Rule] = []
    for base_rule in RULES:
        if not condition_ok(base_rule, settings):
            continue
        versions = _rule_versions(base_rule, overrides_by_rule.get(base_rule.id, []))
        active = None
        for eff, rule in versions:
            if eff <= on_date:
                active = rule
        if active is None:
            active = versions[0][1]
        if condition_ok(active, settings):
            result.append(active)
    return result


def _build_occurrence(
    rule: Rule,
    d: date,
    label: str,
    settings: Settings,
    building: str = "",
    end_date: date | None = None,
) -> Occurrence:
    return Occurrence(
        rule_id=rule.id,
        date=d,
        end_date=end_date,
        period_label=label,
        object=_substitute_object(rule.object_template, settings, building),
        measure=rule.measure,
        requirement=rule.requirement,
        periodicity=rule.periodicity,
        basis=rule.basis,
        responsible=_responsible(rule, settings),
        building=building,
    )


def _building_names(settings: Settings, per_building: bool) -> list[str]:
    if not per_building or settings.buildings_count <= 1:
        return [""]
    return [f"здание {i}" for i in range(1, settings.buildings_count + 1)]


def _generate_for_segment(
    rule: Rule,
    year: int,
    seg_start: date,
    seg_end: date,
    settings: Settings,
    days: dict[date, tuple[str, str]],
    camp_date_set: set[date],
) -> list[Occurrence]:
    out: list[Occurrence] = []
    if seg_start > seg_end or not _condition_ok(rule, settings):
        return out
    buildings = _building_names(settings, rule.per_building)
    stype = rule.schedule_type

    if stype in ("daily", "camp_daily"):
        selected = {
            d: w
            for d, w in days.items()
            if seg_start <= d <= seg_end and (stype != "camp_daily" or d in camp_date_set)
        }
        for d in sorted(selected):
            w = selected[d]
            is_camp = d in camp_date_set
            # Для лагерных правил всегда показываем лагерное окно времени
            if stype == "camp_daily":
                w = (
                    _norm_time(settings.camp.time_from, "08:30"),
                    _norm_time(settings.camp.time_to, "14:30"),
                )
                camp_name = _camp_shift_name(settings, d)
                label = _day_range_label(d, w, camp=False)
                if camp_name:
                    label = f"{label} (смена «{camp_name}»)"
            else:
                label = _day_range_label(d, w, camp=is_camp and settings.camp.enabled)
            for b in buildings:
                out.append(_build_occurrence(rule, d, label, settings, b))

    elif stype == "weekly":
        weekday = 4 if rule.weekday is None else rule.weekday
        weeks: dict[tuple[int, int], list[date]] = {}
        for d in sorted(days):
            if seg_start <= d <= seg_end:
                weeks.setdefault(d.isocalendar()[:2], []).append(d)
        for _, week_dates in sorted(weeks.items()):
            candidates = [d for d in week_dates if d.weekday() == weekday]
            d = candidates[0] if candidates else week_dates[-1]
            w = days[d]
            label = _day_range_label(d, w, camp=d in camp_date_set and settings.camp.enabled)
            for b in buildings:
                out.append(_build_occurrence(rule, d, label, settings, b))

    elif stype in ("monthly", "quarterly", "annual"):
        if stype == "monthly":
            groups: dict[tuple[int, int], list[date]] = {}
            for d in sorted(days):
                if seg_start <= d <= seg_end:
                    groups.setdefault((d.year, d.month), []).append(d)
            for (y, m), dates in sorted(groups.items()):
                d = dates[-1]
                w = days[d]
                label = f"{MONTH_NAMES[m]} {y} (до {d.strftime('%d.%m.%Y')}, {w[0]}–{w[1]})"
                for b in buildings:
                    out.append(_build_occurrence(rule, d, label, settings, b))
        elif stype == "quarterly":
            groups_q: dict[tuple[int, int], list[date]] = {}
            for d in sorted(days):
                if seg_start <= d <= seg_end:
                    groups_q.setdefault((d.year, (d.month - 1) // 3 + 1), []).append(d)
            for (y, q), dates in sorted(groups_q.items()):
                d = dates[-1]
                w = days[d]
                roman = ["I", "II", "III", "IV"][q - 1]
                label = f"{roman} квартал {y} (до {d.strftime('%d.%m.%Y')}, {w[0]}–{w[1]})"
                for b in buildings:
                    out.append(_build_occurrence(rule, d, label, settings, b))
        else:  # annual
            candidates = [
                d for d in sorted(days) if seg_start <= d <= seg_end and d.year == year
            ]
            if candidates:
                d = candidates[-1]
                w = days[d]
                label = f"{year} год (до {d.strftime('%d.%m.%Y')}, {w[0]}–{w[1]})"
                for b in buildings:
                    out.append(_build_occurrence(rule, d, label, settings, b))

    elif stype in ("camp_before", "camp_start"):
        if settings.camp.enabled:
            for shift in settings.camp.shifts:
                s, e = shift.start(), shift.end()
                if not s or not e:
                    continue
                d = s - timedelta(days=max(0, rule.days_before)) if stype == "camp_before" else s
                if not (seg_start <= d <= seg_end) or d.year != year:
                    continue
                if stype == "camp_before" and rule.days_before > 0:
                    label = (
                        f"До начала смены «{shift.name}» "
                        f"(не позднее {d.strftime('%d.%m.%Y')})"
                    )
                else:
                    label = f"Начало смены «{shift.name}» ({d.strftime('%d.%m.%Y')})"
                for b in buildings:
                    out.append(_build_occurrence(rule, d, label, settings, b))

    elif stype == "camp_every_7_days":
        if settings.camp.enabled:
            for shift in settings.camp.shifts:
                s, e = shift.start(), shift.end()
                if not s or not e:
                    continue
                d = s
                step = 0
                while d <= e:
                    if seg_start <= d <= seg_end and d.year == year:
                        w = (
                            _norm_time(settings.camp.time_from, "08:30"),
                            _norm_time(settings.camp.time_to, "14:30"),
                        )
                        label = (
                            f"{d.strftime('%d.%m.%Y')}, {w[0]}–{w[1]} "
                            f"(смена «{shift.name}»)"
                        )
                        for b in buildings:
                            out.append(_build_occurrence(rule, d, label, settings, b))
                    step += 1
                    d = s + timedelta(days=7 * step)

    elif stype == "once":
        d = rule.effective_from
        if seg_start <= d <= seg_end and d.year == year:
            label = d.strftime("%d.%m.%Y")
            for b in buildings:
                out.append(_build_occurrence(rule, d, label, settings, b))

    return out


def _camp_shift_name(settings: Settings, d: date) -> str:
    for shift in settings.camp.shifts:
        s, e = shift.start(), shift.end()
        if s and e and s <= d <= e:
            return shift.name
    return ""


def generate_occurrences(
    year: int,
    settings: Settings,
    rules: list[Rule] | None = None,
    overrides: list[dict[str, Any]] | None = None,
) -> list[Occurrence]:
    rules = rules or RULES
    overrides = overrides or []
    year_start = date(year, 1, 1)
    year_end = date(year, 12, 31)
    b_days = base_days(year, settings)
    c_days = camp_days(year, settings)
    occurrences: list[Occurrence] = []
    seen: dict[tuple, Occurrence] = {}

    overrides_by_rule: dict[str, list[dict[str, Any]]] = {}
    for ov in overrides:
        overrides_by_rule.setdefault(ov.get("rule_id", ""), []).append(ov)

    for base_rule in rules:
        versions = _rule_versions(base_rule, overrides_by_rule.get(base_rule.id, []))
        for rule, seg_start, seg_end in _version_intervals(versions, year_start, year_end):
            if rule.scope == "camp":
                days = c_days
                camp_set = set(c_days)
            elif rule.scope == "institution":
                days = b_days
                camp_set = set()
            else:
                days = dict(b_days)
                days.update(c_days)
                camp_set = set(c_days)
            generated = _generate_for_segment(
                rule, year, seg_start, seg_end, settings, days, camp_set
            )
            for occ in generated:
                key = (occ.rule_id, occ.date, occ.building, occ.measure)
                # Более поздняя версия правила заменяет предыдущую на ту же дату
                seen[key] = occ

    occurrences = list(seen.values())
    occurrences.sort(key=lambda o: o.sort_key)
    return occurrences


# ---------------------------------------------------------------------------
# Справочник правил производственного контроля
# ---------------------------------------------------------------------------

RULES: list[Rule] = [
    Rule(
        id="territory_cleaning",
        group="Санитарное содержание территории",
        object_template="Территория учреждения (площадь {territory_area} м²)",
        measure="Уборка территории от мусора и загрязнений; контроль заполнения мусоросборников",
        requirement=(
            "Территория свободна от мусора; мусоросборники закрыты крышками и очищаются "
            "при заполнении на 2/3 объёма; сжигание мусора не допускается"
        ),
        periodicity="Ежедневно (или по мере загрязнения)",
        basis="п. 23(1) СП 2.4.2.4283-26",
        schedule_type="daily",
        scope="both",
    ),
    Rule(
        id="wet_cleaning",
        group="Санитарное содержание помещений",
        object_template="Помещения учреждения",
        measure="Влажная уборка помещений с применением моющих средств",
        requirement=(
            "Все помещения убраны влажным способом с моющими средствами; учебные и "
            "вспомогательные помещения — после окончания занятий в отсутствие детей"
        ),
        periodicity="Ежедневно",
        basis="п. 23(2) СП 2.4.2.4283-26",
        schedule_type="daily",
        scope="both",
        per_building=True,
    ),
    Rule(
        id="toilet_disinfection",
        group="Санитарное содержание помещений",
        object_template="Туалеты, умывальные, душевые, раздевальные, обеденные залы, пищеблок",
        measure=(
            "Уборка с дезинфицирующими средствами; обеззараживание санитарно-технического "
            "оборудования; протирание ручек, поручней, выключателей"
        ),
        requirement=(
            "Уборка проведена с применением дезинфицирующих средств; сантехническое "
            "оборудование обеззаражено; дверные ручки, поручни, выключатели, скамейки "
            "протёрты дезинфицирующим средством"
        ),
        periodicity="Ежедневно",
        basis="п. 23(4), п. 29(2) СП 2.4.2.4283-26",
        schedule_type="daily",
        scope="both",
        per_building=True,
    ),
    Rule(
        id="ventilation",
        group="Микроклимат и вентиляция",
        object_template="Помещения пребывания детей",
        measure="Проветривание помещений",
        requirement=(
            "Проветривание проводится в отсутствие детей; после занятий в спортивных, "
            "гимнастическом, хореографическом, музыкальном залах — не менее 10 минут"
        ),
        periodicity="Ежедневно, после занятий",
        basis="п. 19(2), п. 23(2) СП 2.4.2.4283-26",
        schedule_type="daily",
        scope="both",
        per_building=True,
    ),
    Rule(
        id="temperature",
        group="Микроклимат и вентиляция",
        object_template="Помещения пребывания детей",
        measure="Контроль температуры воздуха",
        requirement=(
            "Температура воздуха соответствует гигиеническим нормативам (не ниже +18 °C в "
            "помещениях пребывания, +17 °C в спортивном зале, +25 °C в душевых); показания "
            "термометров фиксируются"
        ),
        periodicity="Ежедневно",
        basis="п. 19(3), п. 34(10) СП 2.4.2.4283-26",
        schedule_type="daily",
        scope="both",
        per_building=True,
    ),
    Rule(
        id="drinking_regime",
        group="Водоснабжение",
        object_template="Питьевой режим",
        measure="Организация питьевого режима и контроль качества питьевой воды",
        requirement=(
            "Обеспечен доступ к питьевой воде; вода соответствует санитарно-эпидемиологическим "
            "требованиям; при использовании бутилированной воды имеется запас чистой посуды "
            "и документы о соответствии"
        ),
        periodicity="Ежедневно",
        basis="п. 18(2), п. 18(6) СП 2.4.2.4283-26",
        schedule_type="daily",
        scope="both",
    ),
    Rule(
        id="lighting",
        group="Освещение",
        object_template="Помещения пребывания детей",
        measure="Визуальный контроль естественного и искусственного освещения",
        requirement=(
            "Освещённость соответствует гигиеническим нормативам; светильники исправны; "
            "остекление окон без трещин и повреждений"
        ),
        periodicity="Ежемесячно (визуальный контроль)",
        basis="п. 20 СП 2.4.2.4283-26",
        schedule_type="monthly",
        scope="both",
        per_building=True,
    ),
    Rule(
        id="vent_grilles",
        group="Микроклимат и вентиляция",
        object_template="Вентиляционные решётки и шахты",
        measure="Осмотр вентиляционных решёток; очистка шахт вытяжной вентиляции",
        requirement=(
            "Вытяжные вентиляционные решётки без следов загрязнений; очистка шахт "
            "проводится по мере загрязнения"
        ),
        periodicity="Ежемесячно (визуальный контроль); по мере загрязнения",
        basis="п. 23(8) СП 2.4.2.4283-26",
        schedule_type="monthly",
        scope="both",
        per_building=True,
    ),
    Rule(
        id="pests",
        group="Дезинсекция и дератизация",
        object_template="Помещения учреждения",
        measure="Контроль отсутствия насекомых и грызунов; при выявлении — дезинсекция и дератизация",
        requirement=(
            "В помещениях отсутствуют насекомые, грызуны и следы их жизнедеятельности; "
            "обработка проводится в отсутствие детей"
        ),
        periodicity="Ежемесячно; по мере выявления",
        basis="п. 23(9) СП 2.4.2.4283-26",
        schedule_type="monthly",
        scope="both",
        per_building=True,
    ),
    Rule(
        id="general_cleaning",
        group="Санитарное содержание помещений",
        object_template="Все виды помещений учреждения",
        measure="Генеральная уборка с применением моющих и дезинфицирующих средств",
        requirement=(
            "Проведена генеральная уборка всех помещений; постельные принадлежности (при "
            "наличии) проветрены"
        ),
        periodicity="Не реже 1 раза в месяц",
        basis="п. 23(7) СП 2.4.2.4283-26",
        schedule_type="monthly",
        scope="both",
        per_building=True,
    ),
    Rule(
        id="staff_medical",
        group="Персонал",
        object_template="Работники учреждения",
        measure="Контроль сроков медицинских осмотров, гигиенической подготовки и аттестации",
        requirement=(
            "У работников имеются действующие результаты медицинских осмотров и личные "
            "медицинские книжки; гигиеническая подготовка и аттестация — не реже 1 раза в "
            "2 года, работники пищеблока — ежегодно"
        ),
        periodicity="Ежегодно (контроль сроков)",
        basis="п. 5 СП 2.4.2.4283-26",
        schedule_type="annual",
        scope="both",
    ),
    Rule(
        id="education_time_regime",
        group="Организация образовательного процесса",
        object_template="Организация дополнительного образования",
        measure="Контроль времени начала и окончания занятий",
        requirement=(
            "Занятия начинаются не ранее 8:00 и заканчиваются не позднее 20:00 (для "
            "обучающихся 16–18 лет — не позднее 21:00)"
        ),
        periodicity="Ежедневно",
        basis="п. 29(2) СП 2.4.2.4283-26",
        schedule_type="daily",
        scope="institution",
    ),
    # --- Лагерь дневного пребывания ---
    Rule(
        id="camp_notification",
        group="Организация лагеря",
        object_template="Территориальный орган Роспотребнадзора",
        measure="Уведомление о планируемых сроках заездов, режиме работы и количестве детей",
        requirement=(
            "Уведомление направлено не позднее чем за 1 месяц до открытия сезона; указаны "
            "планируемые сроки заездов, режим работы и количество детей"
        ),
        periodicity="Не позднее чем за 1 месяц до открытия сезона",
        basis="п. 35(1) СП 2.4.2.4283-26",
        schedule_type="camp_before",
        scope="camp",
        responsible_role="head",
        days_before=30,
    ),
    Rule(
        id="camp_readiness",
        group="Организация лагеря",
        object_template="Помещения и территория лагеря дневного пребывания",
        measure="Проверка готовности помещений, оборудования и питьевого режима к открытию смены",
        requirement=(
            "Обеспечен минимальный набор помещений; помещения пребывания и дневного сна "
            "оборудованы приборами для дезинфекции воздушной среды; питьевой режим организован"
        ),
        periodicity="Перед началом каждой смены",
        basis="п. 35(2) СП 2.4.2.4283-26",
        schedule_type="camp_before",
        scope="camp",
        days_before=1,
    ),
    Rule(
        id="camp_admission",
        group="Организация лагеря",
        object_template="Приём детей в лагерь дневного пребывания",
        measure="Контроль наличия справки о состоянии здоровья ребёнка",
        requirement=(
            "У ребёнка имеется справка о состоянии здоровья, содержащая сведения об отсутствии "
            "в течение 21 календарного дня контактов с больными инфекционными заболеваниями"
        ),
        periodicity="При приёме в смену",
        basis="п. 35(5) СП 2.4.2.4283-26",
        schedule_type="camp_start",
        scope="camp",
    ),
    Rule(
        id="camp_air_disinfection",
        group="Санитарное содержание помещений (лагерь)",
        object_template="Игровые комнаты, помещения для занятий, спальные помещения (при дневном сне)",
        measure="Дезинфекция воздушной среды бактерицидными приборами",
        requirement=(
            "Дезинфекция воздушной среды проведена в соответствии с инструкцией к прибору; "
            "ведение учёта работы облучателей"
        ),
        periodicity="Ежедневно в период работы лагеря",
        basis="п. 35(2) СП 2.4.2.4283-26",
        schedule_type="camp_daily",
        scope="camp",
        per_building=True,
    ),
    Rule(
        id="camp_tick_check",
        group="Организация лагеря",
        object_template="Дети, отдыхающие в лагере дневного пребывания",
        measure="Осмотр детей на предмет присасывания клеща",
        requirement=(
            "Осмотр проведён перед дневным сном, а также при возвращении детей после выхода "
            "(экскурсия, поход) за пределы территории учреждения"
        ),
        periodicity="Ежедневно перед дневным сном; после выхода за территорию",
        basis="п. 35(4) СП 2.4.2.4283-26",
        schedule_type="camp_daily",
        scope="camp",
        condition="camp_sleep",
    ),
    Rule(
        id="camp_meals",
        group="Организация питания (лагерь)",
        object_template="Столовая / помещение для приёма пищи лагеря",
        measure="Контроль организации питания детей в лагере дневного пребывания",
        requirement=(
            "При пребывании детей более 4 часов организовано горячее питание; соблюдаются "
            "требования к помещениям, оборудованию, посуде и хранению пищевой продукции"
        ),
        periodicity="Ежедневно в период работы лагеря",
        basis="п. 9, п. 16(6) СП 2.4.2.4283-26",
        schedule_type="camp_daily",
        scope="camp",
        condition="camp_meals",
    ),
]


@dataclass
class LabTest:
    object: str
    indicators: str
    periodicity: str
    basis: str
    condition: str | None = None


LAB_TESTS: list[LabTest] = [
    LabTest(
        object="Питьевая вода (системы водоснабжения, бутилированная вода)",
        indicators="Микробиологические, органолептические и химические показатели",
        periodicity="1 раз в год",
        basis="п. 18 СП 2.4.2.4283-26, план производственного контроля",
    ),
    LabTest(
        object="Микроклимат помещений пребывания детей",
        indicators="Температура, относительная влажность, скорость движения воздуха",
        periodicity="1 раз в год",
        basis="п. 19 СП 2.4.2.4283-26, гигиенические нормативы",
    ),
    LabTest(
        object="Искусственное освещение",
        indicators="Освещённость рабочих поверхностей, коэффициент пульсации",
        periodicity="1 раз в год",
        basis="п. 20 СП 2.4.2.4283-26, гигиенические нормативы",
    ),
]


def lab_tests_for_settings(settings: Settings) -> list[LabTest]:
    result = []
    for test in LAB_TESTS:
        if test.condition == "camp_meals" and not (settings.camp.enabled and settings.camp.meals):
            continue
        result.append(test)
    return result


def printable_periodicity(rule: Rule) -> str:
    return rule.periodicity
