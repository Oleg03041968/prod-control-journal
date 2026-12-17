from __future__ import annotations

from datetime import date
from pathlib import Path

import openpyxl

from prodkontrol.journal import generate_journal, journal_path


def test_journal_structure_and_title(settings, db):
    path, count = generate_journal(settings, db.acts_for_journal(2026), 2026)
    assert path.exists()
    assert count > 500
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["Титульный лист", "Нормативные акты", "Журнал"]

    ws = wb["Титульный лист"]
    assert ws["A2"].value == settings.institution_name
    assert ws["A7"].value == "ЖУРНАЛ ПРОИЗВОДСТВЕННОГО КОНТРОЛЯ"
    assert ws["A7"].font.sz == 24
    assert ws["A7"].font.bold is True
    assert ws["A12"].value == "на 2026 год"
    assert ws["A31"].value == "Тула"
    assert ws["E16"].value == "Дата начала Журнала:"
    assert ws["E18"].value == "Дата окончания Журнала:"
    # Даты начала и окончания не заполняются программно
    assert ws["G16"].value is None
    assert ws["G18"].value is None
    merges = {str(r) for r in ws.merged_cells.ranges}
    assert "A7:H11" in merges
    assert "A2:H4" in merges
    assert "A31:H32" in merges

    ws_j = wb["Журнал"]
    headers = [ws_j.cell(row=2, column=c).value for c in range(1, 9)]
    assert headers[0] == "Плановая дата/период"
    assert headers[-1] == "Отметка об исполнении"
    assert "№ п/п" not in headers
    assert ws_j.max_row - 2 == count
    # Крайняя правая колонка всегда пустая
    assert all(ws_j.cell(row=r, column=8).value is None for r in range(3, ws_j.max_row + 1))
    # Первая колонка заполнена
    assert all(ws_j.cell(row=r, column=1).value for r in range(3, ws_j.max_row + 1))

    ws_a = wb["Нормативные акты"]
    texts = " ".join(
        str(ws_a.cell(row=r, column=c).value or "")
        for r in range(1, ws_a.max_row + 1)
        for c in range(1, 7)
    )
    assert "52-ФЗ" in texts
    assert "2.4.2.4283-26" in texts
    wb.close()


def test_journal_print_setup_and_paper_size(settings, db, monkeypatch):
    path, _ = generate_journal(settings, db.acts_for_journal(2026), 2026)
    wb = openpyxl.load_workbook(path)
    ws_title = wb["Титульный лист"]
    ws_j = wb["Журнал"]
    assert ws_title.page_setup.orientation == "portrait"
    assert ws_j.page_setup.orientation == "landscape"
    assert int(ws_j.page_setup.paperSize) in (8, 9)
    assert ws_j.print_title_rows == "$1:$2"
    assert ws_j.print_area
    wb.close()

    # Формат бумаги берётся из параметров принтера (например, A3)
    class _Setup:
        paper_size = 8
        orientation = 1
        paper_name = "A3"

    monkeypatch.setattr("prodkontrol.journal.get_printer_page_setup", lambda name: _Setup())
    path, _ = generate_journal(settings, db.acts_for_journal(2026), 2026)
    wb = openpyxl.load_workbook(path)
    assert int(wb["Журнал"].page_setup.paperSize) == 8
    assert int(wb["Титульный лист"].page_setup.paperSize) == 8
    wb.close()

    # Если параметры принтера недоступны, используется настройка приложения
    monkeypatch.setattr("prodkontrol.journal.get_printer_page_setup", lambda name: None)
    settings.paper_size = "A3"
    path, _ = generate_journal(settings, db.acts_for_journal(2026), 2026)
    wb = openpyxl.load_workbook(path)
    assert int(wb["Журнал"].page_setup.paperSize) == 8
    wb.close()


def test_journal_rows_fit_text(settings, db):
    path, count = generate_journal(settings, db.acts_for_journal(2026), 2026)
    wb = openpyxl.load_workbook(path)
    ws = wb["Журнал"]
    heights = [ws.row_dimensions[r].height for r in range(3, ws.max_row + 1)]
    assert len(heights) == count
    assert all(h is not None and h >= 20 for h in heights)
    # Длинные требования переносятся на несколько строк — высота увеличивается
    assert max(heights) > 46
    # Ширина столбцов не меньше исходной
    expected = [22, 28, 38, 48, 22, 30, 26, 24]
    widths = [ws.column_dimensions[col].width for col in "ABCDEFGH"]
    assert all(w >= e for w, e in zip(widths, expected))
    # Проверяем, что для каждой строки высоты достаточно для текста
    from prodkontrol.journal import (
        _load_font,
        _wrapped_line_count,
    )

    font = _load_font(10, False)
    for r in range(3, min(ws.max_row, 200) + 1):
        max_lines = 1
        for c in range(1, 9):
            value = ws.cell(row=r, column=c).value
            if value in (None, ""):
                continue
            width_px = ws.column_dimensions["ABCDEFGH"[c - 1]].width * 7 + 5 - 8
            lines = _wrapped_line_count(value, font, width_px, 10)
            max_lines = max(max_lines, lines)
        needed = max_lines * 10 * 1.35 + 5
        assert ws.row_dimensions[r].height + 1 >= needed
    wb.close()


def test_journal_overwrite_single_file_and_new_year(settings, db):
    generate_journal(settings, db.acts_for_journal(2026), 2026)
    first = journal_path(settings, 2026)
    mtime1 = first.stat().st_mtime_ns
    generate_journal(settings, db.acts_for_journal(2026), 2026)
    files_2026 = list(Path(settings.save_folder).glob("Журнал производственного контроля_2026*"))
    assert len(files_2026) == 1
    assert not list(Path(settings.save_folder).glob("*.tmp"))
    assert first.exists()
    # Второй год создаётся отдельным файлом, первый сохраняется
    generate_journal(settings, db.acts_for_journal(2027), 2027)
    assert first.exists()
    assert journal_path(settings, 2027).exists()
    assert len(list(Path(settings.save_folder).glob("Журнал производственного контроля_*.xlsx"))) == 2
    # Копии базовых актов не размножаются
    assert len(list(Path(settings.save_folder).glob("Постановление_19*"))) == 1


def test_amendment_appears_on_second_sheet(settings, db):
    act_id = db.add_act(
        title="Постановление от 01.10.2026 № 5 «О внесении изменений в СП 2.4.2.4283-26»",
        effective_from="2026-10-01",
        doc_type="Постановление",
        number="5",
        date_str="2026-10-01",
        notes="Изменение требований",
    )
    assert act_id > 0
    path, _ = generate_journal(settings, db.acts_for_journal(2026), 2026)
    wb = openpyxl.load_workbook(path)
    ws = wb["Нормативные акты"]
    texts = " ".join(
        str(ws.cell(row=r, column=c).value or "")
        for r in range(1, ws.max_row + 1)
        for c in range(1, 7)
    )
    assert "О внесении изменений" in texts
    assert "01.10.2026" in texts
    wb.close()
