from __future__ import annotations

from datetime import date
from pathlib import Path

from docx import Document

from prodkontrol.program import (
    generate_program,
    program_archive_dir,
    program_path,
    read_program_approval_date,
)


def _all_text(doc: Document) -> str:
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def test_program_structure_and_approval(settings, db):
    acts = db.acts_effective_on(date(2026, 9, 1))
    path = generate_program(settings, acts, date(2026, 9, 1))
    assert path.exists()
    assert read_program_approval_date(path) == "2026-09-01"
    doc = Document(str(path))
    text = _all_text(doc)
    assert "УТВЕРЖДАЮ" in text
    assert settings.head_position in text
    assert settings.head_name in text
    assert "«01» сентября 2026 г." in text
    assert "ПРОГРАММА" in text and "ПРОИЗВОДСТВЕННОГО КОНТРОЛЯ" in text
    assert "52-ФЗ" in text
    assert "2.4.2.4283-26" in text
    assert "План лабораторных исследований и измерений" in text
    assert "Питьевая вода" in text
    assert "Микроклимат помещений" in text
    assert "Искусственное освещение" in text
    assert "Смывы с поверхностей" not in text
    assert "Готовые блюда" not in text
    assert "Уборка территории от мусора" in text
    assert "Лагерь дневного пребывания" in text
    assert "500 м²" in text
    assert str(settings.floors_count) in text
    # Таблицы: сведения, мероприятия, лабораторный план
    assert len(doc.tables) >= 3


def test_program_archive_on_new_approval_date(settings, db):
    acts1 = db.acts_effective_on(date(2026, 9, 1))
    generate_program(settings, acts1, date(2026, 9, 1))
    acts2 = db.acts_effective_on(date(2026, 10, 1))
    path = generate_program(settings, acts2, date(2026, 10, 1))
    assert read_program_approval_date(path) == "2026-10-01"
    archive = program_archive_dir(settings)
    assert archive.exists()
    archived = list(archive.glob("*.docx"))
    assert len(archived) == 1
    assert "01.09.2026" in archived[0].name
    # Повторное формирование с той же датой не создаёт новый архивный файл
    generate_program(settings, acts2, date(2026, 10, 1))
    assert len(list(archive.glob("*.docx"))) == 1
    assert len(list(Path(settings.save_folder).glob("Программа производственного контроля.docx"))) == 1


def test_program_without_camp(settings, db):
    settings.camp.enabled = False
    acts = db.acts_effective_on(date(2026, 9, 1))
    path = generate_program(settings, acts, date(2026, 9, 1))
    doc = Document(str(path))
    text = _all_text(doc)
    assert "не организуется" in text
    assert "Уведомление о планируемых сроках заездов" not in text
    assert "Дезинфекция воздушной среды" not in text
