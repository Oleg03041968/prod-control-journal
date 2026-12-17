from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

from .models import Settings, format_ru_date
from .paths import legal_resources_dir
from .printing import get_printer_page_setup
from .rules import Occurrence, generate_occurrences

try:  # Pillow используется для точного расчёта высоты строк
    from PIL import ImageFont
except Exception:  # pragma: no cover
    ImageFont = None  # type: ignore

THIN = Side(style="thin", color="000000")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEADER_FILL = "D9E2F3"
TITLE_FONT = Font(name="Times New Roman", size=24, bold=True)
HEADER_FONT = Font(name="Times New Roman", size=10, bold=True)
CELL_FONT = Font(name="Times New Roman", size=10)
TITLE_FONT_SMALL = Font(name="Times New Roman", size=12)

JOURNAL_COLUMNS = [
    ("Плановая дата/период", 22),
    ("Объект производственного контроля", 28),
    ("Контролируемое мероприятие / показатель", 38),
    ("Нормативное требование (критерий)", 48),
    ("Периодичность", 22),
    ("Нормативное основание (акт, пункт)", 30),
    ("Ответственное лицо (должность, Ф.И.О.)", 26),
    ("Отметка об исполнении", 24),
]

PAPER_SIZES = {"A4": 9, "A3": 8, "Letter": 1}


class JournalWriteError(RuntimeError):
    pass


def journal_filename(year: int) -> str:
    return f"Журнал производственного контроля_{year}.xlsx"


def journal_path(settings: Settings, year: int) -> Path:
    return Path(settings.save_folder) / journal_filename(year)


def copy_base_legal_files(settings: Settings) -> list[Path]:
    """Копирует исходные PDF нормативных актов в папку журнала (однократно)."""
    folder = Path(settings.save_folder)
    folder.mkdir(parents=True, exist_ok=True)
    copied: list[Path] = []
    mapping = {
        "postanovlenie_19_02.06.2026.pdf": "Постановление_19_от_02.06.2026.pdf",
        "sp_2.4.2.4283-26.pdf": "СП_2.4.2.4283-26.pdf",
    }
    src_dir = legal_resources_dir()
    for src_name, dst_name in mapping.items():
        src = src_dir / src_name
        dst = folder / dst_name
        if src.exists() and not dst.exists():
            try:
                shutil.copy2(src, dst)
                copied.append(dst)
            except OSError:
                pass
    return copied


def make_acts_hash(acts: list[dict[str, Any]]) -> str:
    payload = [
        {
            "title": a.get("title", ""),
            "number": a.get("number", ""),
            "date": a.get("date", ""),
            "effective_from": a.get("effective_from", ""),
            "file_hash": a.get("file_hash", ""),
        }
        for a in acts
    ]
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _set_border(ws, cell_range: str, border: Border = BORDER) -> None:
    for row in ws[cell_range]:
        for cell in row:
            cell.border = border


# ---------------------------------------------------------------------------
# Подгонка текста под ячейки
# ---------------------------------------------------------------------------

FONT_FILES = {
    False: r"C:\Windows\Fonts\times.ttf",
    True: r"C:\Windows\Fonts\timesbd.ttf",
}


@lru_cache(maxsize=32)
def _load_font(font_pt: int, bold: bool = False):
    if ImageFont is None:
        return None
    path = FONT_FILES.get(bold, FONT_FILES[False])
    pixel_size = max(6, int(round(font_pt * 96 / 72)))
    try:
        if os.path.exists(path):
            return ImageFont.truetype(path, pixel_size)
    except Exception:
        pass
    return None


@lru_cache(maxsize=200_000)
def _measure_text_px(text: str, font: Any, font_pt: int) -> float:
    if font is not None:
        try:
            return float(font.getlength(text))
        except Exception:
            pass
    # Резервная оценка ширины для Times New Roman
    return len(text) * font_pt * 96 / 72 * 0.5


def _text_px(text: str, font: Any, font_pt: int) -> float:
    if not text:
        return 0.0
    try:
        return _measure_text_px(text, font, font_pt)
    except TypeError:
        # На случай, если объект шрифта окажется нехешируемым
        return _measure_text_px.__wrapped__(text, font, font_pt)


def _column_px(width_units: float) -> int:
    """Переводит ширину столбца Excel (в символах) в пиксели при 100% масштабе."""
    return int(round(width_units * 7 + 5))


def _wrapped_line_count(text: Any, font: Any, max_px: float, font_pt: int) -> int:
    if text is None:
        return 1
    value = str(text).strip()
    if not value:
        return 1
    lines = 0
    for paragraph in value.split("\n"):
        words = paragraph.replace("\t", " ").split()
        if not words:
            lines += 1
            continue
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if _text_px(candidate, font, font_pt) <= max_px:
                current = candidate
                continue
            if current:
                lines += 1
                current = ""
            # Слишком длинное слово (например, имя файла) разбиваем по символам
            while _text_px(word, font, font_pt) > max_px and len(word) > 1:
                lo, hi = 1, len(word)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if _text_px(word[:mid], font, font_pt) <= max_px:
                        lo = mid
                    else:
                        hi = mid - 1
                lines += 1
                word = word[lo:]
            current = word
        if current:
            lines += 1
    return max(1, lines)


def _autofit_rows(
    ws,
    first_row: int,
    last_row: int,
    col_specs: list[tuple[int, float]],
    *,
    font_pt: int = 10,
    bold: bool = False,
    line_factor: float = 1.35,
    padding: float = 5.0,
    min_height: float = 20.0,
    max_height: float = 409.0,
) -> None:
    """Подбирает высоту строк так, чтобы весь текст был виден в ячейках."""
    if last_row < first_row:
        return
    font = _load_font(font_pt, bold)
    for row_idx in range(first_row, last_row + 1):
        max_lines = 1
        for col_idx, width in col_specs:
            cell = ws.cell(row=row_idx, column=col_idx)
            if isinstance(cell, MergedCell):
                continue
            value = cell.value
            if value is None or value == "":
                continue
            usable_px = max(8, _column_px(width) - 8)
            lines = _wrapped_line_count(value, font, usable_px, font_pt)
            if lines > max_lines:
                max_lines = lines
        height = max_lines * font_pt * line_factor + padding
        height = min(max_height, max(min_height, math.ceil(height)))
        ws.row_dimensions[row_idx].height = height


def _widen_for_long_words(
    ws,
    values_per_col: dict[int, list[Any]],
    col_specs: list[tuple[int, float]],
    *,
    font_pt: int = 10,
    bold: bool = False,
) -> list[tuple[int, float]]:
    """Не даёт столбцу быть уже самого длинного неразрывного слова."""
    font = _load_font(font_pt, bold)
    width_by_col = dict(col_specs)
    for col_idx, width in col_specs:
        longest_px = 0.0
        for value in values_per_col.get(col_idx, []):
            if value is None:
                continue
            for word in str(value).replace("\t", " ").split():
                longest_px = max(longest_px, _text_px(word, font, font_pt))
        if longest_px <= 0:
            continue
        needed_units = (longest_px + 10 - 5) / 7
        if needed_units > width:
            new_width = min(80.0, round(needed_units, 1))
            width_by_col[col_idx] = new_width
            ws.column_dimensions[get_column_letter(col_idx)].width = new_width
    return [(idx, width_by_col[idx]) for idx, _ in col_specs]


def _resolve_paper_size(settings: Settings) -> int:
    """Формат бумаги берём из настроек принтера, а при недоступности — из настроек."""
    setup = get_printer_page_setup(settings.printer_name)
    if setup and setup.paper_size:
        return int(setup.paper_size)
    return PAPER_SIZES.get(settings.paper_size, 9)


def _style_title_sheet(ws, settings: Settings, year: int, paper_size: int) -> None:
    ws.sheet_view.showGridLines = False
    widths = [12, 12, 12, 12, 12, 12, 12, 12]
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    for r in range(1, 34):
        ws.row_dimensions[r].height = 20

    ws.merge_cells("A2:H4")
    c = ws["A2"]
    c.value = settings.institution_name
    c.font = Font(name="Times New Roman", size=14, bold=True)
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    ws.merge_cells("A7:H11")
    c = ws["A7"]
    c.value = "ЖУРНАЛ ПРОИЗВОДСТВЕННОГО КОНТРОЛЯ"
    c.font = TITLE_FONT
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in range(7, 12):
        ws.row_dimensions[r].height = 34

    ws.merge_cells("A12:H13")
    c = ws["A12"]
    c.value = f"на {year} год"
    c.font = Font(name="Times New Roman", size=14)
    c.alignment = Alignment(horizontal="center", vertical="center")

    # Даты начала и окончания — справа, ниже названия, заполняются вручную.
    ws.merge_cells("E16:F16")
    c = ws["E16"]
    c.value = "Дата начала Журнала:"
    c.font = TITLE_FONT_SMALL
    c.alignment = Alignment(horizontal="right", vertical="center")
    ws.merge_cells("G16:H16")
    for row in ws["G16:H16"]:
        for cell in row:
            cell.border = Border(bottom=THIN)
    ws.row_dimensions[16].height = 26

    ws.merge_cells("E18:F18")
    c = ws["E18"]
    c.value = "Дата окончания Журнала:"
    c.font = TITLE_FONT_SMALL
    c.alignment = Alignment(horizontal="right", vertical="center")
    ws.merge_cells("G18:H18")
    for row in ws["G18:H18"]:
        for cell in row:
            cell.border = Border(bottom=THIN)
    ws.row_dimensions[18].height = 26

    ws.merge_cells("A31:H32")
    c = ws["A31"]
    c.value = settings.city
    c.font = Font(name="Times New Roman", size=14)
    c.alignment = Alignment(horizontal="center", vertical="center")

    ws.print_area = "A1:H33"
    ws.page_setup.orientation = "portrait"
    ws.page_setup.paperSize = paper_size
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins = PageMargins(left=0.6, right=0.4, top=0.5, bottom=0.5, header=0.2, footer=0.2)
    ws.print_options.horizontalCentered = True


def _style_acts_sheet(
    ws, settings: Settings, acts: list[dict[str, Any]], paper_size: int
) -> None:
    ws.sheet_view.showGridLines = False
    ws.merge_cells("A1:F1")
    c = ws["A1"]
    c.value = "НОРМАТИВНЫЕ АКТЫ, НА ОСНОВАНИИ КОТОРЫХ СФОРМИРОВАН ЖУРНАЛ"
    c.font = Font(name="Times New Roman", size=14, bold=True)
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 34

    headers = [
        ("№ п/п", 8),
        ("Вид, дата, номер", 28),
        ("Наименование акта", 62),
        ("Дата вступления в силу", 16),
        ("Изменения / примечание", 34),
        ("Файл", 30),
    ]
    col_specs: list[tuple[int, float]] = []
    values_per_col: dict[int, list[Any]] = {i: [] for i in range(1, len(headers) + 1)}
    for idx, (title, width) in enumerate(headers, start=1):
        cell = ws.cell(row=2, column=idx, value=title)
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        cell.fill = PatternFill("solid", fgColor=HEADER_FILL)
        ws.column_dimensions[get_column_letter(idx)].width = width
        col_specs.append((idx, float(width)))
        values_per_col[idx].append(title)

    row = 3
    for n, act in enumerate(acts, start=1):
        kind_label_parts = [act.get("doc_type", "")]
        if act.get("date"):
            kind_label_parts.append(f"от {format_ru_date(act.get('date'))}")
        if act.get("number"):
            kind_label_parts.append(f"№ {act.get('number')}")
        kind_label = " ".join(x for x in kind_label_parts if x).strip()
        file_name = ""
        if act.get("file_path"):
            try:
                file_name = Path(act["file_path"]).name
            except (TypeError, ValueError):
                file_name = str(act["file_path"])
        notes = act.get("notes", "")
        if act.get("kind") == "amendment":
            notes = notes or "Изменение нормативной базы"
        values = [
            n,
            kind_label,
            act.get("title", ""),
            format_ru_date(act.get("effective_from")),
            notes,
            file_name,
        ]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=row, column=col, value=value)
            cell.font = CELL_FONT
            cell.border = BORDER
            cell.alignment = Alignment(
                horizontal="center" if col in (1, 4) else "left",
                vertical="top",
                wrap_text=True,
            )
            values_per_col[col].append(value)
        row += 1
    # Если актов нет, оставляем пустую строку с границами
    if row == 3:
        for col in range(1, 7):
            ws.cell(row=3, column=col).border = BORDER

    col_specs = _widen_for_long_words(ws, values_per_col, col_specs, font_pt=10)
    _autofit_rows(ws, 2, 2, col_specs, font_pt=10, bold=True, min_height=24)
    if row > 3:
        _autofit_rows(ws, 3, row - 1, col_specs, font_pt=10, min_height=20)

    ws.freeze_panes = "A3"
    ws.print_title_rows = "1:2"
    ws.print_area = f"A1:F{max(row - 1, 3)}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = paper_size
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins = PageMargins(left=0.3, right=0.3, top=0.4, bottom=0.4, header=0.2, footer=0.2)
    ws.oddFooter.center.text = "Страница &P из &N"
    ws.oddFooter.center.size = 8


def _style_journal_sheet(
    ws,
    settings: Settings,
    year: int,
    occurrences: list[Occurrence],
    paper_size: int,
) -> None:
    ws.sheet_view.showGridLines = False
    ncols = len(JOURNAL_COLUMNS)
    last_col = get_column_letter(ncols)

    ws.merge_cells(f"A1:{last_col}1")
    c = ws["A1"]
    c.value = f"ЖУРНАЛ ПРОИЗВОДСТВЕННОГО КОНТРОЛЯ на {year} год"
    c.font = Font(name="Times New Roman", size=14, bold=True)
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 30

    col_specs: list[tuple[int, float]] = []
    values_per_col: dict[int, list[Any]] = {i: [] for i in range(1, ncols + 1)}
    for idx, (title, width) in enumerate(JOURNAL_COLUMNS, start=1):
        cell = ws.cell(row=2, column=idx, value=title)
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        cell.fill = PatternFill("solid", fgColor=HEADER_FILL)
        ws.column_dimensions[get_column_letter(idx)].width = width
        col_specs.append((idx, float(width)))
        values_per_col[idx].append(title)

    row = 3
    for occ in occurrences:
        values = [
            occ.period_label,
            occ.object,
            occ.measure,
            occ.requirement,
            occ.periodicity,
            occ.basis,
            occ.responsible,
            "",  # Отметка об исполнении — всегда пустая, заполняется вручную на бумаге
        ]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row=row, column=col, value=value if value != "" else None)
            cell.font = CELL_FONT
            cell.border = BORDER
            cell.alignment = Alignment(
                horizontal="center" if col == 1 else "left",
                vertical="center" if col == 1 else "top",
                wrap_text=True,
            )
            values_per_col[col].append(value)
        row += 1

    if not occurrences:
        for col in range(1, ncols + 1):
            ws.cell(row=3, column=col).border = BORDER
            ws.cell(row=3, column=col).font = CELL_FONT
        row = 4

    col_specs = _widen_for_long_words(ws, values_per_col, col_specs, font_pt=10)
    _autofit_rows(ws, 2, 2, col_specs, font_pt=10, bold=True, min_height=24)
    if occurrences:
        _autofit_rows(ws, 3, row - 1, col_specs, font_pt=10, min_height=20)

    ws.freeze_panes = "A3"
    ws.print_title_rows = "1:2"
    ws.print_area = f"A1:{last_col}{max(row - 1, 3)}"
    ws.auto_filter.ref = f"A2:{last_col}{max(row - 1, 2)}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = paper_size
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins = PageMargins(left=0.3, right=0.3, top=0.45, bottom=0.45, header=0.2, footer=0.2)
    ws.oddFooter.center.text = "Страница &P из &N"
    ws.oddFooter.center.size = 8


def generate_journal(
    settings: Settings,
    acts: list[dict[str, Any]],
    year: int,
    *,
    output_path: Path | None = None,
    occurrences: list[Occurrence] | None = None,
    overrides: list[dict[str, Any]] | None = None,
) -> tuple[Path, int]:
    """Формирует (перезаписывает) единственный Excel-журнал за год.

    Возвращает путь к файлу и количество строк журнала.
    """
    folder = Path(settings.save_folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = output_path or journal_path(settings, year)
    target.parent.mkdir(parents=True, exist_ok=True)

    if occurrences is None:
        occurrences = generate_occurrences(year, settings, overrides=overrides)

    paper_size = _resolve_paper_size(settings)

    wb = Workbook()
    ws_title = wb.active
    ws_title.title = "Титульный лист"
    _style_title_sheet(ws_title, settings, year, paper_size)

    ws_acts = wb.create_sheet("Нормативные акты")
    _style_acts_sheet(ws_acts, settings, acts, paper_size)

    ws_journal = wb.create_sheet("Журнал")
    _style_journal_sheet(ws_journal, settings, year, occurrences, paper_size)

    wb.properties.title = f"Журнал производственного контроля на {year} год"
    wb.properties.creator = settings.institution_name or "Учреждение"
    wb.properties.subject = "Производственный контроль"

    tmp = target.with_name(f".{target.name}.tmp")
    try:
        wb.save(tmp)
        os.replace(tmp, target)
    except PermissionError as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise JournalWriteError(
            f"Не удалось перезаписать файл «{target}». "
            "Закройте журнал в Excel и повторите формирование."
        ) from exc
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise

    copy_base_legal_files(settings)
    return target, len(occurrences)


def generate_current_year_journal(
    settings: Settings,
    acts_provider,
    year: int | None = None,
    overrides: list[dict[str, Any]] | None = None,
) -> tuple[Path, int]:
    year = year or date.today().year
    acts = acts_provider(year)
    return generate_journal(settings, acts, year, overrides=overrides)
