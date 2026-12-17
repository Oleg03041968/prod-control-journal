"""Формирует отдельный образец плана лабораторных исследований для согласования."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from docx import Document  # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH  # noqa: E402
from docx.shared import Cm, Pt  # noqa: E402

from prodkontrol.models import Settings  # noqa: E402
from prodkontrol.program import _add_table, _setup_page, _setup_styles  # noqa: E402
from prodkontrol.rules import lab_tests_for_settings  # noqa: E402


def main() -> int:
    settings = Settings()
    settings.camp.enabled = True
    settings.camp.meals = True

    doc = Document()
    _setup_styles(doc)
    _setup_page(doc.sections[0])

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("ПЛАН ЛАБОРАТОРНЫХ ИССЛЕДОВАНИЙ И ИЗМЕРЕНИЙ")
    run.bold = True
    run.font.size = Pt(16)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("(образец для согласования — раздел 5 программы производственного контроля)")
    run.italic = True
    run.font.size = Pt(11)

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
    doc.core_properties.title = "План лабораторных исследований и измерений (образец)"

    out = ROOT / "samples" / "План лабораторных исследований (образец).docx"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
