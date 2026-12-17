from __future__ import annotations

import os
import shutil
from datetime import date
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .models import (
    MONTH_NAMES,
    WEEKDAY_NAMES,
    Settings,
    format_ru_date,
    parse_iso_date,
)
from .rules import (
    Rule,
    effective_rules,
    lab_tests_for_settings,
    responsible_for_rule,
)


class ProgramWriteError(RuntimeError):
    pass


def program_filename() -> str:
    return "Программа производственного контроля.docx"


def program_path(settings: Settings) -> Path:
    return Path(settings.save_folder) / program_filename()


def program_archive_dir(settings: Settings) -> Path:
    return Path(settings.save_folder) / "Архив программы"


def _set_cell_shading(cell, color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    tc_pr.append(shd)


def _set_cell_text(cell, text: str, *, bold: bool = False, size: int = 9, align=None) -> None:
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    if align is not None:
        p.alignment = align
    run = p.add_run(str(text))
    run.font.name = "Times New Roman"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    run.font.size = Pt(size)
    run.bold = bold


def _set_col_widths(table, widths_cm: list[float]) -> None:
    table.autofit = False
    for row in table.rows:
        for idx, width in enumerate(widths_cm):
            if idx < len(row.cells):
                row.cells[idx].width = Cm(width)


def _add_table(
    doc: Document,
    headers: list[str],
    rows: list[list[str]],
    widths_cm: list[float],
    font_size: int = 9,
) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = table.rows[0].cells
    for i, title in enumerate(headers):
        _set_cell_text(hdr[i], title, bold=True, size=font_size, align=WD_ALIGN_PARAGRAPH.CENTER)
        _set_cell_shading(hdr[i], "D9E2F3")
    # Повтор шапки на каждой странице
    tr_pr = table.rows[0]._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)

    for values in rows:
        cells = table.add_row().cells
        for i, value in enumerate(values):
            _set_cell_text(cells[i], value, size=font_size)
    # Запрещаем разрыв строк таблицы между страницами
    for row in table.rows:
        tr_pr = row._tr.get_or_add_trPr()
        cant_split = OxmlElement("w:cantSplit")
        cant_split.set(qn("w:val"), "true")
        tr_pr.append(cant_split)
    _set_col_widths(table, widths_cm)
    doc.add_paragraph()


def _add_field(paragraph, instr: str) -> None:
    run = paragraph.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    run._r.append(fld_begin)
    run2 = paragraph.add_run()
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = f" {instr} "
    run2._r.append(instr_el)
    run3 = paragraph.add_run()
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    run3._r.append(fld_sep)
    run4 = paragraph.add_run("1")
    run5 = paragraph.add_run()
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run5._r.append(fld_end)


def _setup_page(section, *, landscape: bool = False) -> None:
    if landscape:
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = Cm(29.7), Cm(21.0)
        section.left_margin = Cm(1.5)
        section.right_margin = Cm(1.0)
        section.top_margin = Cm(1.5)
        section.bottom_margin = Cm(1.2)
    else:
        section.orientation = WD_ORIENT.PORTRAIT
        section.page_width, section.page_height = Cm(21.0), Cm(29.7)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(1.5)
        section.top_margin = Cm(2.0)
        section.bottom_margin = Cm(1.5)


def _setup_styles(doc: Document) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    normal.font.size = Pt(12)
    normal.paragraph_format.line_spacing = 1.15
    normal.paragraph_format.space_after = Pt(6)
    for name, size in (("Heading 1", 14), ("Heading 2", 13)):
        st = doc.styles[name]
        st.font.name = "Times New Roman"
        st._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = RGBColor(0, 0, 0)
        st.paragraph_format.space_before = Pt(12)
        st.paragraph_format.space_after = Pt(6)


def _add_page_footer(section) -> None:
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("Страница ")
    run.font.name = "Times New Roman"
    run.font.size = Pt(9)
    _add_field(p, "PAGE")
    run2 = p.add_run(" из ")
    run2.font.name = "Times New Roman"
    run2.font.size = Pt(9)
    _add_field(p, "NUMPAGES")
    for r in p.runs:
        r.font.name = "Times New Roman"
        r.font.size = Pt(9)


def _months_label(settings: Settings) -> str:
    ws = settings.work_schedule
    if not ws.enabled:
        return "режим работы не задан"
    weekdays = ", ".join(
        WEEKDAY_NAMES[i].lower() for i in sorted(ws.weekdays) if 0 <= i <= 6
    )
    return (
        f"с {MONTH_NAMES[int(ws.month_from)].lower()} {ws.year_from} г. "
        f"по {MONTH_NAMES[int(ws.month_to)].lower()} {ws.year_to} г.; "
        f"дни недели: {weekdays or 'не указаны'}; "
        f"время работы: с {ws.time_from} до {ws.time_to}"
    )


def _camp_label(settings: Settings) -> str:
    camp = settings.camp
    if not camp.enabled:
        return "не организуется"
    if not camp.shifts:
        return "организуется (даты смен не указаны)"
    parts = []
    for shift in camp.shifts:
        s, e = shift.start(), shift.end()
        dates = (
            f"с {s.strftime('%d.%m.%Y')} по {e.strftime('%d.%m.%Y')}"
            if s and e
            else "даты не указаны"
        )
        parts.append(f"«{shift.name}» — {dates}")
    weekdays = ", ".join(WEEKDAY_NAMES[i].lower() for i in sorted(camp.weekdays))
    extras = []
    if camp.meals:
        extras.append("организовано питание")
    if camp.daytime_sleep:
        extras.append("организован дневной сон")
    return (
        f"лагерь дневного пребывания на базе учреждения; смены: {'; '.join(parts)}; "
        f"дни работы: {weekdays}; время работы: с {camp.time_from} до {camp.time_to}"
        + (f"; {', '.join(extras)}" if extras else "")
    )


def _add_approval_block(doc: Document, settings: Settings, approval_date: date) -> None:
    for text, bold in (
        ("УТВЕРЖДАЮ", True),
        (settings.head_position or "Руководитель учреждения", False),
        (f"_____________________ / {settings.head_name} /", False),
        (format_ru_date(approval_date, "long"), False),
    ):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p.paragraph_format.first_line_indent = Cm(0)
        p.paragraph_format.space_after = Pt(2)
        run = p.add_run(text)
        run.font.name = "Times New Roman"
        run.font.size = Pt(12)
        run.bold = bold

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    p.paragraph_format.first_line_indent = Cm(0)
    run = p.add_run(f"Дата утверждения: {format_ru_date(approval_date)}")
    run.font.name = "Times New Roman"
    run.font.size = Pt(11)


def generate_program(
    settings: Settings,
    acts: list[dict[str, Any]],
    approval_date: date | None = None,
    *,
    output_path: Path | None = None,
    overrides: list[dict[str, Any]] | None = None,
    archive_existing: bool = True,
) -> Path:
    """Формирует программу производственного контроля в формате DOCX."""
    approval_date = approval_date or date.today()
    folder = Path(settings.save_folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = output_path or program_path(settings)
    target.parent.mkdir(parents=True, exist_ok=True)

    if archive_existing and target.exists():
        old_date = read_program_approval_date(target)
        if old_date != approval_date.isoformat():
            archive_dir = program_archive_dir(settings)
            archive_dir.mkdir(parents=True, exist_ok=True)
            suffix = format_ru_date(old_date) if old_date else "предыдущая"
            archive_name = f"Программа производственного контроля (ред. от {suffix}).docx"
            archive_target = archive_dir / archive_name
            if not archive_target.exists():
                try:
                    shutil.copy2(target, archive_target)
                except OSError:
                    pass

    doc = Document()
    _setup_styles(doc)
    _setup_page(doc.sections[0], landscape=False)
    _add_page_footer(doc.sections[0])

    _add_approval_block(doc, settings, approval_date)

    # Титульная часть
    for _ in range(3):
        doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    run = p.add_run("ПРОГРАММА")
    run.bold = True
    run.font.size = Pt(20)
    run.font.name = "Times New Roman"

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    run = p.add_run("ПРОИЗВОДСТВЕННОГО КОНТРОЛЯ")
    run.bold = True
    run.font.size = Pt(20)
    run.font.name = "Times New Roman"

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    run = p.add_run(
        "за соблюдением санитарно-эпидемиологических требований при осуществлении "
        "деятельности организации дополнительного образования и лагеря дневного пребывания"
    )
    run.font.size = Pt(13)
    run.font.name = "Times New Roman"

    for _ in range(4):
        doc.add_paragraph()

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    run = p.add_run(settings.institution_name)
    run.bold = True
    run.font.size = Pt(14)
    run.font.name = "Times New Roman"

    doc.add_paragraph()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    run = p.add_run(
        f"{settings.city}, {approval_date.year}" if settings.city else str(approval_date.year)
    )
    run.font.size = Pt(13)

    doc.add_page_break()

    # 1. Общие положения
    doc.add_heading("1. Общие положения", level=1)
    doc.add_paragraph(
        "Настоящая программа разработана в соответствии со статьёй 32 Федерального закона "
        "от 30.03.1999 № 52-ФЗ «О санитарно-эпидемиологическом благополучии населения» и "
        "пунктом 8 СП 2.4.2.4283-26, утверждённых постановлением Главного государственного "
        "санитарного врача Российской Федерации от 02.06.2026 № 19, в целях организации и "
        "проведения производственного контроля за соблюдением санитарно-эпидемиологических "
        "требований и выполнением санитарно-противоэпидемических (профилактических) "
        "мероприятий."
    )
    doc.add_paragraph(
        "Программа устанавливает перечень объектов производственного контроля, "
        "контролируемых показателей и мероприятий, периодичность их проведения, "
        "ответственных лиц, а также формы учёта результатов контроля."
    )
    doc.add_paragraph(
        "Программа применяется в отношении деятельности учреждения дополнительного "
        "образования, а при организации лагеря дневного пребывания — также в отношении "
        "мероприятий, проводимых в период работы лагеря на базе учреждения."
    )
    doc.add_paragraph(
        "Ведение журнала производственного контроля осуществляется в электронном виде "
        "(файл Excel) с автоматическим заполнением плановых строк. Крайняя правая колонка "
        "«Отметка об исполнении» остаётся пустой и заполняется ответственным лицом вручную "
        "после распечатки журнала."
    )

    # 2. Сведения об учреждении
    doc.add_heading("2. Сведения об учреждении", level=1)
    _add_table(
        doc,
        ["Показатель", "Значение"],
        [
            ["Наименование учреждения", settings.institution_name],
            ["Город", settings.city or "—"],
            ["Количество зданий", str(settings.buildings_count)],
            ["Этажность", str(settings.floors_count)],
            [
                "Площадь прилегающей территории",
                f"{settings.territory_area_m2:g} м²" if settings.territory_area_m2 else "—",
            ],
            ["Режим работы учреждения", _months_label(settings)],
            ["Лагерь дневного пребывания", _camp_label(settings)],
            [
                "Ответственный за производственный контроль",
                " ".join(
                    x
                    for x in (settings.responsible_position, settings.responsible_name)
                    if x
                ),
            ],
        ],
        [5.0, 11.8],
        font_size=10,
    )

    # 3. Нормативная база
    doc.add_heading("3. Нормативная база", level=1)
    doc.add_paragraph(
        "Программа разработана с учётом следующих нормативных правовых актов:"
    )
    for idx, act in enumerate(acts, start=1):
        eff = format_ru_date(act.get("effective_from"))
        eff_to = format_ru_date(act.get("effective_to"))
        eff_text = f" (действует с {eff}" + (f" до {eff_to}" if eff_to else "") + ")" if eff else ""
        p = doc.add_paragraph(f"{idx}. {act.get('title', '')}{eff_text}.")
        p.paragraph_format.first_line_indent = Cm(1.25)

    # 4. Перечень объектов и мероприятий (ландшафтная секция)
    section_land = doc.add_section(WD_SECTION.NEW_PAGE)
    _setup_page(section_land, landscape=True)
    doc.add_heading("4. Перечень объектов и мероприятий производственного контроля", level=1)
    rules: list[Rule] = effective_rules(
        settings, on_date=approval_date, overrides=overrides
    )
    rows = []
    for idx, rule in enumerate(rules, start=1):
        obj = rule.object_template.format(
            territory_area=(
                f"{settings.territory_area_m2:g}" if settings.territory_area_m2 else "—"
            ),
            buildings=settings.buildings_count,
            floors=settings.floors_count,
        )
        rows.append(
            [
                str(idx),
                obj,
                rule.measure,
                rule.requirement,
                rule.periodicity,
                responsible_for_rule(rule, settings) or "—",
                rule.basis,
            ]
        )
    _add_table(
        doc,
        [
            "№",
            "Объект контроля",
            "Мероприятие / показатель",
            "Нормативное требование (критерий)",
            "Периодичность",
            "Ответственный",
            "Нормативное основание",
        ],
        rows,
        [0.8, 3.6, 4.7, 7.0, 3.2, 2.6, 3.4],
        font_size=8,
    )

    # 5. План лабораторных исследований (обратно портрет)
    section_port = doc.add_section(WD_SECTION.NEW_PAGE)
    _setup_page(section_port, landscape=False)
    doc.add_heading("5. План лабораторных исследований и измерений", level=1)
    if settings.lab_plan_enabled:
        doc.add_paragraph(
            "Лабораторные исследования и испытания проводятся аккредитованной лабораторией "
            "в соответствии с настоящим планом. Периодичность исследований уточняется по "
            "результатам оценки санитарно-эпидемиологического риска и может быть изменена "
            "при изменении законодательства."
        )
        tests = lab_tests_for_settings(settings)
        _add_table(
            doc,
            ["№", "Объект исследования", "Показатели", "Периодичность", "Основание"],
            [
                [str(i), t.object, t.indicators, t.periodicity, t.basis]
                for i, t in enumerate(tests, start=1)
            ],
            [0.8, 4.2, 4.4, 3.4, 4.0],
            font_size=9,
        )
        doc.add_paragraph(
            "Примечание. Конкретные сроки проведения лабораторных исследований "
            "согласовываются с аккредитованной лабораторией и указываются в договоре. "
            "Результаты исследований и испытаний хранятся в учреждении и учитываются при "
            "ведении производственного контроля."
        )
    else:
        doc.add_paragraph(
            "Проведение лабораторных исследований и испытаний настоящей программой не "
            "предусмотрено; при изменении условий деятельности или требований "
            "законодательства план подлежит пересмотру."
        )

    # 6. Организация контроля и формы учёта
    doc.add_heading("6. Организация производственного контроля и формы учёта", level=1)
    doc.add_paragraph(
        f"Учреждение обеспечивает хранение программы, журнала производственного контроля "
        f"и нормативных актов в папке: {settings.save_folder}."
    )
    doc.add_paragraph(
        "Основной формой учёта результатов производственного контроля является журнал "
        "производственного контроля (файл Excel), который формируется на календарный год. "
        "В начале нового года формируется новый журнал за новый год; журнал за предыдущий "
        "год сохраняется без изменений."
    )
    doc.add_paragraph(
        "Журнал содержит титульный лист, лист нормативных актов и таблицу контрольных "
        "мероприятий. Плановые даты, объекты контроля, требования, периодичность, "
        "нормативные основания и ответственные лица заполняются автоматически. "
        "Крайняя правая колонка «Отметка об исполнении» заполняется ответственным лицом "
        "вручную после распечатки журнала."
    )
    doc.add_paragraph(
        "При выявлении нарушений ответственное лицо фиксирует результаты контроля, "
        "организует устранение нарушений и при необходимости уведомляет руководителя "
        "учреждения и территориальный орган Роспотребнадзора в установленные сроки."
    )

    # 7. Порядок пересмотра
    doc.add_heading("7. Порядок пересмотра программы", level=1)
    doc.add_paragraph(
        "Программа подлежит пересмотру при изменении законодательства Российской Федерации "
        "в сфере санитарно-эпидемиологического благополучия населения, изменении профиля "
        "или условий деятельности учреждения, а также по результатам производственного "
        "контроля."
    )
    doc.add_paragraph(
        "При поступлении изменений в нормативные акты приложение отслеживает их появление, "
        "запрашивает перенос документа с флешки КонсультантПлюс, сохраняет акт в папке "
        "журнала и после подтверждения формирует новую редакцию программы. Дата утверждения "
        "новой редакции соответствует дате вступления в силу изменений."
    )

    # Свойства документа: дата утверждения для последующего архивирования
    doc.core_properties.title = "Программа производственного контроля"
    doc.core_properties.subject = f"approval_date={approval_date.isoformat()}"
    doc.core_properties.author = settings.institution_name
    doc.core_properties.keywords = f"approval_date={approval_date.isoformat()}"
    doc.core_properties.comments = (
        f"Сформировано приложением «Журнал производственного контроля». "
        f"Дата утверждения: {approval_date.isoformat()}"
    )

    tmp = target.with_name(f".{target.name}.tmp")
    try:
        doc.save(tmp)
        os.replace(tmp, target)
    except PermissionError as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise ProgramWriteError(
            f"Не удалось сохранить программу «{target}». Закройте файл в Word и повторите."
        ) from exc
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise

    return target


def read_program_approval_date(path: Path) -> str | None:
    """Читает дату утверждения из свойств ранее сформированного DOCX."""
    if not path.exists():
        return None
    try:
        doc = Document(str(path))
        subject = doc.core_properties.subject or ""
        if subject.startswith("approval_date="):
            return subject.split("=", 1)[1].strip()
        keywords = doc.core_properties.keywords or ""
        if keywords.startswith("approval_date="):
            return keywords.split("=", 1)[1].strip()
    except Exception:
        return None
    return None


def proposal_year(approval_date: date) -> int:
    return approval_date.year
