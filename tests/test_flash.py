from __future__ import annotations

from pathlib import Path

from prodkontrol.flash import (
    combine_title,
    copy_act_file,
    extract_text,
    parse_act_metadata,
    scan_location,
)


def test_parse_act_metadata_from_text(tmp_path):
    p = tmp_path / "Постановление_15.txt"
    p.write_text(
        "ПОСТАНОВЛЕНИЕ от 02.09.2026 N 15\n"
        "Об утверждении изменений в СП 2.4.2.4283-26\n"
        "Настоящее постановление вступает в силу с 01.10.2026.",
        encoding="utf-8",
    )
    meta = parse_act_metadata(p, extract_text(p))
    assert meta["doc_type"] == "Постановление"
    assert meta["number"] == "15"
    assert meta["date"] == "02.09.2026"
    assert meta["effective_from"] == "01.10.2026"
    assert "Об утверждении изменений" in meta["title"]
    combined = combine_title(meta)
    assert "Постановление" in combined
    assert "№ 15" in combined


def test_scan_location_finds_relevant_document(tmp_path):
    relevant = tmp_path / "santeh.txt"
    relevant.write_text(
        "Изменения в СП 2.4.2.4283-26. Документ вступает в силу с 01.01.2027.",
        encoding="utf-8",
    )
    (tmp_path / "other.txt").write_text("Прейскурант цен на канцтовары", encoding="utf-8")
    nested = tmp_path / "Consultant" / "docs"
    nested.mkdir(parents=True)
    (nested / "prikaz_4283-26.txt").write_text(
        "ПРИКАЗ от 10.10.2026 № 7. О внесении изменений в СП 2.4.2.4283-26.",
        encoding="utf-8",
    )
    candidates = scan_location(tmp_path)
    names = {c.name for c in candidates}
    assert "santeh.txt" in names
    assert "prikaz_4283-26.txt" in names
    assert "other.txt" not in names


def test_copy_act_file_no_duplicates(tmp_path):
    src = tmp_path / "act.txt"
    src.write_text("СП 2.4.2.4283-26 изменения", encoding="utf-8")
    folder = tmp_path / "out"
    meta = {"number": "19", "effective_from": "2026-10-01"}
    first = copy_act_file(src, folder, meta)
    second = copy_act_file(src, folder, meta)
    assert first == second
    assert len(list(folder.glob("НПА*"))) == 1
    assert first.name.startswith("НПА_01.10.2026_№19_")


def test_extract_text_docx_and_html(tmp_path):
    from docx import Document

    doc = Document()
    doc.add_paragraph("Изменения в СП 2.4.2.4283-26")
    docx_path = tmp_path / "act.docx"
    doc.save(str(docx_path))
    assert "2.4.2.4283-26" in extract_text(docx_path)

    html = tmp_path / "act.html"
    html.write_text("<html><body><p>Текст акта 52-ФЗ</p></body></html>", encoding="utf-8")
    assert "52-ФЗ" in extract_text(html)


def test_removable_drive_list_returns_list():
    from prodkontrol.flash import list_removable_drives

    assert isinstance(list_removable_drives(), list)
