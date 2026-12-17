from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from prodkontrol.models import CampSettings, CampShift, Settings, WorkSchedule
from prodkontrol.storage import Database


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    s = Settings(
        institution_name="МБУ ДО «Дом детского творчества»",
        city="Тула",
        head_position="Директор",
        head_name="Иванова И.И.",
        responsible_position="Заместитель директора",
        responsible_name="Петрова П.П.",
        save_folder=str(tmp_path / "out"),
        buildings_count=2,
        floors_count=3,
        territory_area_m2=500,
        autostart=False,
        monitor_enabled=False,
        configured=True,
    )
    s.work_schedule = WorkSchedule(
        enabled=True,
        month_from=9,
        year_from=2026,
        month_to=5,
        year_to=2027,
        weekdays=[0, 1, 2, 3, 4],
        time_from="08:00",
        time_to="18:00",
    )
    s.camp = CampSettings(
        enabled=True,
        shifts=[CampShift(name="1 смена", start_date="2027-06-01", end_date="2027-06-21")],
        weekdays=[0, 1, 2, 3, 4],
        time_from="08:30",
        time_to="14:30",
        meals=True,
        daytime_sleep=True,
    )
    return s


@pytest.fixture()
def db(tmp_path: Path):
    database = Database(tmp_path / "test.db")
    yield database
    database.close()
