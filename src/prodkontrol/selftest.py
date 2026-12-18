from __future__ import annotations

import json
import os
import tempfile
from datetime import date
from pathlib import Path

from .journal import generate_journal
from .models import CampSettings, CampShift, Settings, WorkSchedule
from .program import generate_program
from .storage import Database


def run_selftest() -> int:
    """Диагностика собранного приложения: генерация документов и связь с Office."""
    result: dict = {"ok": False, "errors": []}
    try:
        with tempfile.TemporaryDirectory(prefix="pk_selftest_") as td:
            db = Database(Path(td) / "db.sqlite")
            try:
                s = Settings(
                    institution_name="Тестовое учреждение",
                    city="Тула",
                    head_position="Директор",
                    head_name="Иванов И.И.",
                    responsible_name="Петров П.П.",
                    save_folder=td,
                    configured=True,
                    monitor_enabled=False,
                )
                s.work_schedule = WorkSchedule(
                    month_from=9, year_from=2026, month_to=5, year_to=2027
                )
                s.camp = CampSettings(
                    enabled=True,
                    shifts=[CampShift("1 смена", "2027-06-01", "2027-06-21")],
                )
                journal, count = generate_journal(s, db.acts_for_journal(2026), 2026)
                program = generate_program(
                    s, db.acts_effective_on(date(2026, 9, 1)), date(2026, 9, 1)
                )
                result["journal"] = {"path": str(journal), "rows": count}
                result["program"] = {"path": str(program)}
                try:
                    from .printing import excel_page_count, export_journal_pdf, word_page_count

                    result["excel_pages"] = excel_page_count(journal)
                    result["word_pages"] = word_page_count(program)
                    preview_pdf = export_journal_pdf(journal, Path(td) / "preview.pdf")
                    combined_pdf = export_journal_pdf(
                        journal,
                        Path(td) / "preview_combined.pdf",
                        include_title=True,
                        include_acts=True,
                        page_from=1,
                        page_to=10,
                    )
                    try:
                        from pypdf import PdfReader

                        result["preview_pdf_pages"] = len(PdfReader(str(preview_pdf)).pages)
                        result["preview_combined_pages"] = len(
                            PdfReader(str(combined_pdf)).pages
                        )
                    except Exception:
                        result["preview_pdf_pages"] = None
                        result["preview_combined_pages"] = None
                    result["preview_pdf_exists"] = preview_pdf.exists()
                except Exception as exc:  # noqa: BLE001
                    result["errors"].append(f"Office: {exc}")
                try:
                    from PySide6.QtPdf import QPdfDocument  # noqa: F401
                    from PySide6.QtPdfWidgets import QPdfView  # noqa: F401

                    result["qtpdf"] = True
                except Exception as exc:  # noqa: BLE001
                    result["errors"].append(f"QtPdf: {exc}")
                try:
                    from .flash import list_removable_drives

                    result["drives"] = list_removable_drives()
                except Exception as exc:  # noqa: BLE001
                    result["errors"].append(f"Drives: {exc}")
            finally:
                db.close()
        result["ok"] = not result["errors"]
    except Exception as exc:  # noqa: BLE001
        result["errors"].append(f"Общая ошибка: {exc}")

    out_path = os.environ.get("PRODKONTROL_SELFTEST_OUT")
    if not out_path:
        from .paths import app_data_dir

        out_path = str(app_data_dir() / "selftest.json")
    try:
        Path(out_path).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass
    return 0 if result.get("ok") else 1
