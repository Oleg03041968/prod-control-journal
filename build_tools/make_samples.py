"""Формирует демонстрационные журнал и программу в папке samples."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from prodkontrol.journal import generate_journal  # noqa: E402
from prodkontrol.models import CampSettings, CampShift, Settings, WorkSchedule  # noqa: E402
from prodkontrol.program import generate_program  # noqa: E402
from prodkontrol.storage import Database  # noqa: E402


def main() -> int:
    samples = ROOT / "samples"
    samples.mkdir(exist_ok=True)
    for pattern in (
        "Журнал производственного контроля_*.xlsx",
        "Программа производственного контроля.docx",
    ):
        for old in samples.glob(pattern):
            old.unlink()

    s = Settings(
        institution_name="МБУ ДО «Дом детского творчества»",
        city="Тула",
        head_position="Директор",
        head_name="Иванова И.И.",
        responsible_position="Заместитель директора",
        responsible_name="Петрова П.П.",
        save_folder=str(samples.resolve()),
        buildings_count=2,
        floors_count=3,
        territory_area_m2=1250,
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
        shifts=[CampShift("1 смена", "2027-06-01", "2027-06-21")],
        weekdays=[0, 1, 2, 3, 4],
        time_from="08:30",
        time_to="14:30",
        meals=True,
        daytime_sleep=True,
    )
    db = Database(ROOT / "build_tools" / "demo.db")
    try:
        jp, n = generate_journal(s, db.acts_for_journal(2026), 2026)
        pp = generate_program(
            s, db.acts_effective_on(date(2026, 9, 1)), date(2026, 9, 1)
        )
        print(jp, n)
        print(pp)
    finally:
        db.close()
    demo_db = ROOT / "build_tools" / "demo.db"
    if demo_db.exists():
        demo_db.unlink()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
