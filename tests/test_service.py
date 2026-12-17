from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import openpyxl

from prodkontrol.program import program_archive_dir, program_path, read_program_approval_date
from prodkontrol.service import AppService
from prodkontrol.storage import ConfigStore


def _make_service(tmp_path: Path, settings, db) -> AppService:
    config = ConfigStore(tmp_path / "settings.json")
    config.save(settings)
    service = AppService(config, db)
    service.settings = settings
    return service


def test_startup_sync_creates_documents(tmp_path, settings, db, monkeypatch):
    monkeypatch.setattr("prodkontrol.service.apply_autostart", lambda enabled: None)
    service = _make_service(tmp_path, settings, db)
    result = service.startup_sync()
    assert result["errors"] == []
    assert result["journal"] is not None
    assert result["program"] is not None
    assert Path(result["journal"][0]).exists()
    assert Path(result["program"]).exists()


def test_apply_imported_act_updates_everything(tmp_path, settings, db, monkeypatch):
    monkeypatch.setattr("prodkontrol.service.apply_autostart", lambda enabled: None)
    service = _make_service(tmp_path, settings, db)
    service.generate_program(approval_date=date(2026, 9, 1))

    flash_dir = tmp_path / "flash"
    flash_dir.mkdir()
    act_file = flash_dir / "postanovlenie.txt"
    act_file.write_text(
        "ПОСТАНОВЛЕНИЕ от 20.09.2026 N 7\n"
        "О внесении изменений в СП 2.4.2.4283-26\n"
        "Вступает в силу с 01.10.2026.",
        encoding="utf-8",
    )
    (flash_dir / "rules_patch.json").write_text(
        json.dumps(
            {
                "rules": [
                    {
                        "rule_id": "wet_cleaning",
                        "data": {"requirement": "ПАТЧ: влажная уборка по новым правилам"},
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    pid = db.add_pending_change(
        fingerprint="fp1",
        title="Внесены изменения в СП 2.4.2.4283-26",
        url="https://example.org/news",
        snippet="",
        source="https://example.org",
    )
    result = service.apply_imported_act(
        act_file,
        {
            "title": "Постановление от 20.09.2026 № 7 «О внесении изменений в СП 2.4.2.4283-26»",
            "doc_type": "Постановление",
            "number": "7",
            "date": "20.09.2026",
            "effective_from": "2026-10-01",
            "notes": "Изменение требований",
        },
        pending_id=pid,
    )
    saved = Path(result["file_path"])
    assert saved.exists()
    assert saved.parent == Path(settings.save_folder)
    assert saved.name.startswith("НПА_01.10.2026")
    assert result["patch_applied"] is True

    pending = db.get_pending_change(pid)
    assert pending["status"] == "confirmed"
    assert int(pending["act_id"]) == result["act_id"]

    # Программа с датой утверждения = дате вступления в силу, старая — в архиве
    program_file = program_path(settings)
    assert read_program_approval_date(program_file) == "2026-10-01"
    archived = list(program_archive_dir(settings).glob("*.docx"))
    assert archived

    # Журнал текущего года: акт на втором листе, строки после 01.10.2026 — по патчу
    journal = Path(settings.save_folder) / f"Журнал производственного контроля_{date.today().year}.xlsx"
    if date.today().year == 2026:
        assert journal.exists()
        wb = openpyxl.load_workbook(journal)
        ws_a = wb["Нормативные акты"]
        acts_text = " ".join(
            str(ws_a.cell(row=r, column=c).value or "")
            for r in range(1, ws_a.max_row + 1)
            for c in range(1, 7)
        )
        assert "О внесении изменений" in acts_text
        ws_j = wb["Журнал"]
        patched_dates = []
        old_dates = []
        for r in range(3, ws_j.max_row + 1):
            req = str(ws_j.cell(row=r, column=4).value or "")
            measure = str(ws_j.cell(row=r, column=3).value or "")
            if "Влажная уборка помещений" not in measure:
                continue
            label = str(ws_j.cell(row=r, column=1).value or "")
            if "ПАТЧ" in req:
                patched_dates.append(label)
            else:
                old_dates.append(label)
        assert patched_dates
        assert old_dates
        from datetime import datetime

        patched_dt = [datetime.strptime(label[:10], "%d.%m.%Y").date() for label in patched_dates]
        old_dt = [
            datetime.strptime(label[:10], "%d.%m.%Y").date()
            for label in old_dates
            if label[:2].isdigit()
        ]
        assert all(d >= date(2026, 10, 1) for d in patched_dt)
        assert all(d < date(2026, 10, 1) for d in old_dt)
        wb.close()


def test_apply_next_year_act_not_in_current_journal(tmp_path, settings, db, monkeypatch):
    monkeypatch.setattr("prodkontrol.service.apply_autostart", lambda enabled: None)
    service = _make_service(tmp_path, settings, db)
    flash_dir = tmp_path / "flash2"
    flash_dir.mkdir()
    act_file = flash_dir / "act.txt"
    act_file.write_text("Изменения в СП 2.4.2.4283-26 с 15.01.2027", encoding="utf-8")
    result = service.apply_imported_act(
        act_file,
        {
            "title": "Постановление от 10.12.2026 № 99 «О внесении изменений в СП 2.4.2.4283-26»",
            "doc_type": "Постановление",
            "number": "99",
            "date": "10.12.2026",
            "effective_from": "2027-01-15",
        },
    )
    assert read_program_approval_date(program_path(settings)) == "2027-01-15"
    j2027 = Path(settings.save_folder) / "Журнал производственного контроля_2027.xlsx"
    assert j2027.exists()
    wb = openpyxl.load_workbook(j2027)
    ws = wb["Нормативные акты"]
    text = " ".join(
        str(ws.cell(row=r, column=c).value or "")
        for r in range(1, ws.max_row + 1)
        for c in range(1, 7)
    )
    assert "О внесении изменений" in text
    wb.close()
    # В журнале 2026 года акт 2027 года не появляется
    if date.today().year == 2026:
        j2026 = Path(settings.save_folder) / "Журнал производственного контроля_2026.xlsx"
        wb = openpyxl.load_workbook(j2026)
        ws = wb["Нормативные акты"]
        text = " ".join(
            str(ws.cell(row=r, column=c).value or "")
            for r in range(1, ws.max_row + 1)
            for c in range(1, 7)
        )
        assert "О внесении изменений" not in text
        wb.close()


def test_dismiss_pending(tmp_path, settings, db):
    service = _make_service(tmp_path, settings, db)
    pid = db.add_pending_change(
        fingerprint="fp2", title="x", url="", snippet="", source="s"
    )
    service.dismiss_pending(pid)
    assert db.get_pending_change(pid)["status"] == "dismissed"
