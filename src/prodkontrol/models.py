from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import date
from typing import Any

from .paths import default_save_folder

WEEKDAY_NAMES = [
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
    "Воскресенье",
]

MONTH_NAMES = [
    "",
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
]

MONTH_NAMES_GEN = [
    "",
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]

DEFAULT_MONITOR_SOURCES = [
    "https://www.rospotrebnadzor.ru/about/info/news/",
    "https://publication.pravo.gov.ru/",
    "https://www.consultant.ru/law/hotdocs/",
    "https://www.garant.ru/news/",
]


def parse_iso_date(value: str | date | None) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            from datetime import datetime

            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def format_ru_date(value: date | str | None, style: str = "short") -> str:
    d = parse_iso_date(value)
    if d is None:
        return ""
    if style == "short":
        return d.strftime("%d.%m.%Y")
    if style == "long":
        return f"«{d.day:02d}» {MONTH_NAMES_GEN[d.month]} {d.year} г."
    if style == "month_year":
        return f"{MONTH_NAMES[d.month]} {d.year}"
    return d.strftime("%d.%m.%Y")


def default_school_year(today: date | None = None) -> tuple[int, int]:
    today = today or date.today()
    if today.month >= 8:
        return today.year, today.year + 1
    return today.year - 1, today.year


@dataclass
class WorkSchedule:
    """Режим работы учреждения (для лагеря не применяется)."""

    enabled: bool = True
    month_from: int = 9
    year_from: int = 2026
    month_to: int = 5
    year_to: int = 2027
    weekdays: list[int] = field(default_factory=lambda: [0, 1, 2, 3, 4])
    time_from: str = "08:00"
    time_to: str = "18:00"

    @classmethod
    def default(cls) -> "WorkSchedule":
        y1, y2 = default_school_year()
        return cls(year_from=y1, year_to=y2)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "WorkSchedule":
        data = data or {}
        obj = cls()
        for f in fields(cls):
            if f.name in data:
                setattr(obj, f.name, data[f.name])
        obj.weekdays = sorted({int(x) for x in obj.weekdays if 0 <= int(x) <= 6})
        return obj


@dataclass
class CampShift:
    name: str = "1 смена"
    start_date: str = ""
    end_date: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CampShift":
        return cls(
            name=str(data.get("name", "Смена")),
            start_date=str(data.get("start_date", "")),
            end_date=str(data.get("end_date", "")),
        )

    def start(self) -> date | None:
        return parse_iso_date(self.start_date)

    def end(self) -> date | None:
        return parse_iso_date(self.end_date)


@dataclass
class CampSettings:
    """Лагерь дневного пребывания, организуемый на базе учреждения."""

    enabled: bool = False
    shifts: list[CampShift] = field(default_factory=list)
    weekdays: list[int] = field(default_factory=lambda: [0, 1, 2, 3, 4])
    time_from: str = "08:30"
    time_to: str = "14:30"
    meals: bool = True
    daytime_sleep: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "shifts": [s.to_dict() for s in self.shifts],
            "weekdays": list(self.weekdays),
            "time_from": self.time_from,
            "time_to": self.time_to,
            "meals": self.meals,
            "daytime_sleep": self.daytime_sleep,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "CampSettings":
        data = data or {}
        obj = cls()
        for name in ("enabled", "time_from", "time_to", "meals", "daytime_sleep"):
            if name in data:
                setattr(obj, name, data[name])
        obj.weekdays = sorted({int(x) for x in data.get("weekdays", obj.weekdays) if 0 <= int(x) <= 6})
        obj.shifts = [CampShift.from_dict(x) for x in data.get("shifts", [])]
        return obj


@dataclass
class Settings:
    institution_name: str = ""
    city: str = ""
    head_position: str = "Руководитель учреждения"
    head_name: str = ""
    responsible_position: str = "Ответственный за производственный контроль"
    responsible_name: str = ""
    save_folder: str = field(default_factory=default_save_folder)
    printer_name: str = ""
    paper_size: str = "A4"
    # Начало печати журнала: all — весь журнал, date — с даты, page — с листа
    journal_print_mode: str = "all"
    journal_print_start_date: str = ""
    journal_print_start_page: int = 1
    journal_print_include_title: bool = True
    journal_print_include_acts: bool = True
    buildings_count: int = 1
    floors_count: int = 1
    territory_area_m2: float = 0.0
    autostart: bool = True
    work_schedule: WorkSchedule = field(default_factory=WorkSchedule.default)
    camp: CampSettings = field(default_factory=CampSettings)
    lab_plan_enabled: bool = True
    monitor_enabled: bool = True
    monitor_interval_hours: int = 24
    monitor_sources: list[str] = field(default_factory=lambda: list(DEFAULT_MONITOR_SOURCES))
    monitor_extra_keywords: list[str] = field(default_factory=list)
    last_monitor_at: str = ""
    configured: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Settings":
        obj = cls()
        if not data:
            return obj
        for f in fields(cls):
            if f.name not in data:
                continue
            value = data[f.name]
            if f.name == "work_schedule":
                value = WorkSchedule.from_dict(value)
            elif f.name == "camp":
                value = CampSettings.from_dict(value)
            setattr(obj, f.name, value)
        # Нормализация числовых значений
        try:
            obj.buildings_count = max(1, int(obj.buildings_count))
        except (TypeError, ValueError):
            obj.buildings_count = 1
        try:
            obj.floors_count = max(1, int(obj.floors_count))
        except (TypeError, ValueError):
            obj.floors_count = 1
        try:
            obj.territory_area_m2 = max(0.0, float(obj.territory_area_m2))
        except (TypeError, ValueError):
            obj.territory_area_m2 = 0.0
        try:
            obj.monitor_interval_hours = max(1, int(obj.monitor_interval_hours))
        except (TypeError, ValueError):
            obj.monitor_interval_hours = 24
        if obj.journal_print_mode not in ("all", "date", "page"):
            obj.journal_print_mode = "all"
        try:
            obj.journal_print_start_page = max(1, int(obj.journal_print_start_page))
        except (TypeError, ValueError):
            obj.journal_print_start_page = 1
        if obj.journal_print_start_date and parse_iso_date(obj.journal_print_start_date) is None:
            obj.journal_print_start_date = ""
        obj.journal_print_include_title = bool(obj.journal_print_include_title)
        obj.journal_print_include_acts = bool(obj.journal_print_include_acts)
        return obj

    def validation_errors(self) -> list[str]:
        errors: list[str] = []
        if not self.institution_name.strip():
            errors.append("Не указано наименование учреждения.")
        if not self.city.strip():
            errors.append("Не указан город расположения учреждения.")
        if not self.save_folder.strip():
            errors.append("Не указана папка сохранения журнала.")
        if not self.head_name.strip():
            errors.append("Не указаны Ф.И.О. руководителя учреждения.")
        if not self.responsible_name.strip():
            errors.append("Не указаны Ф.И.О. ответственного лица.")
        ws = self.work_schedule
        if ws.enabled:
            if not (1 <= int(ws.month_from) <= 12 and 1 <= int(ws.month_to) <= 12):
                errors.append("Некорректно указаны месяцы режима работы учреждения.")
        if self.camp.enabled and self.camp.shifts:
            for shift in self.camp.shifts:
                if not shift.start() or not shift.end():
                    errors.append(f"У смены «{shift.name}» не указаны даты начала и окончания.")
                elif shift.start() > shift.end():
                    errors.append(f"У смены «{shift.name}» дата окончания раньше даты начала.")
        return errors
