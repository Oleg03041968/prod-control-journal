from __future__ import annotations

import ctypes
import hashlib
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable

from .acts import CHANGE_MARKERS, TRACKED_IDENTIFIERS
from .models import format_ru_date, parse_iso_date

ALLOWED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".doc",
    ".rtf",
    ".txt",
    ".html",
    ".htm",
    ".odt",
}

SKIP_DIR_NAMES = {
    "$recycle.bin",
    "system volume information",
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "appdata",
    "node_modules",
}

MONTH_GENITIVE = {
    "января": 1,
    "февраля": 2,
    "марта": 3,
    "апреля": 4,
    "мая": 5,
    "июня": 6,
    "июля": 7,
    "августа": 8,
    "сентября": 9,
    "октября": 10,
    "ноября": 11,
    "декабря": 12,
}


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").lower().replace("ё", "е")


def hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _identifier_in(text: str) -> bool:
    norm = normalize_text(text)
    for ident in TRACKED_IDENTIFIERS:
        if normalize_text(ident) in norm:
            return True
    return False


def extract_text(path: Path, max_chars: int = 12000) -> str:
    """Извлекает текст из PDF/DOCX/TXT/HTML/RTF для поиска и разбора реквизитов."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            parts: list[str] = []
            total = 0
            for page in reader.pages[:30]:
                try:
                    text = page.extract_text() or ""
                except Exception:
                    text = ""
                parts.append(text)
                total += len(text)
                if total >= max_chars:
                    break
            return "\n".join(parts)[:max_chars]
        if suffix == ".docx":
            from docx import Document

            doc = Document(str(path))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" | ".join(cell.text.strip() for cell in row.cells))
            return "\n".join(parts)[:max_chars]
        if suffix in (".txt", ".html", ".htm", ".rtf"):
            raw = path.read_bytes()[: max_chars * 4]
            for enc in ("utf-8", "cp1251", "utf-16", "latin-1"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                text = raw.decode("utf-8", errors="ignore")
            if suffix in (".html", ".htm"):
                from bs4 import BeautifulSoup

                text = BeautifulSoup(text, "html.parser").get_text(" ", strip=True)
            elif suffix == ".rtf":
                text = re.sub(r"\\[a-zA-Z]+-?\d* ?", " ", text)
                text = re.sub(r"[{}]", " ", text)
            return text[:max_chars]
    except Exception:
        return ""
    return ""


def parse_act_metadata(path: Path, text: str = "") -> dict[str, Any]:
    text = text or extract_text(path)
    flat = re.sub(r"\s+", " ", text)
    stem = path.stem

    # Вид документа
    doc_type = "Нормативный акт"
    upper = flat.upper()
    for candidate in (
        "ФЕДЕРАЛЬНЫЙ ЗАКОН",
        "ПОСТАНОВЛЕНИЕ",
        "ПРИКАЗ",
        "РЕШЕНИЕ",
    ):
        if candidate in upper[:3000]:
            doc_type = candidate.capitalize()
            break

    # Номер
    number = ""
    m = re.search(r"(?:^|\s)(?:N|№)\s*(\d+[\w\-/]*)", flat)
    if m:
        number = m.group(1).strip()
    else:
        m = re.search(r"№\s*(\d+[\w\-/]*)", stem)
        if m:
            number = m.group(1)

    # Дата акта
    act_date = ""
    m = re.search(r"от\s+(\d{1,2}[./]\d{1,2}[./]\d{4})", flat)
    if m:
        act_date = m.group(1).replace("/", ".")
    else:
        m = re.search(r"от\s+(\d{1,2})\s+([а-яё]+)\s+(\d{4})", flat, re.IGNORECASE)
        if m and m.group(2).lower() in MONTH_GENITIVE:
            act_date = f"{int(m.group(1)):02d}.{MONTH_GENITIVE[m.group(2).lower()]:02d}.{m.group(3)}"
        else:
            m = re.search(r"(\d{2}\.\d{2}\.\d{4})", stem)
            if m:
                act_date = m.group(1)

    # Дата вступления в силу
    effective_from = ""
    m = re.search(
        r"вступа\w*\s+в\s+силу\s+(?:с\s+)?(\d{1,2}[./]\d{1,2}[./]\d{4})",
        flat,
        re.IGNORECASE,
    )
    if not m:
        m = re.search(
            r"вступа\w*\s+в\s+силу.{0,80}?(\d{1,2}[./]\d{1,2}[./]\d{4})",
            flat,
            re.IGNORECASE,
        )
    if m:
        effective_from = m.group(1).replace("/", ".")
    else:
        # Иногда дата есть только в имени файла
        m = re.search(r"(\d{2}\.\d{2}\.\d{4})", stem)
        if m:
            effective_from = m.group(1)

    # Название: ищем фрагмент "Об утверждении..." / "О внесении изменений..."
    title = ""
    m = re.search(
        r"((?:Об|О)\s+(?:утверждении|внесении|изменении|признании)[^.]{5,300})",
        flat,
        re.IGNORECASE,
    )
    if m:
        title = m.group(1).strip()
        title = title[0].upper() + title[1:]
        # Обрезаем по возможному началу следующего предложения/сноски
        title = re.split(r"\s{2,}|\s*\(\d+\)", title)[0].strip()
    if not title:
        title = stem.replace("_", " ").strip()

    result = {
        "title": title,
        "doc_type": doc_type,
        "number": number,
        "date": act_date,
        "effective_from": effective_from,
        "file_path": str(path),
    }
    return result


def combine_title(meta: dict[str, Any]) -> str:
    """Формирует читаемое наименование акта из реквизитов."""
    parts: list[str] = []
    if meta.get("doc_type"):
        parts.append(str(meta["doc_type"]))
    tail: list[str] = []
    if meta.get("date"):
        tail.append(f"от {format_ru_date(meta['date']) if parse_iso_date(meta['date']) else meta['date']}")
    elif meta.get("date"):
        tail.append(str(meta["date"]))
    if meta.get("number"):
        tail.append(f"№ {meta['number']}")
    if tail:
        parts.append(" ".join(tail))
    prefix = " ".join(parts)
    title = str(meta.get("title", "")).strip()
    if title and prefix:
        return f"{prefix} «{title}»"
    return title or prefix


@dataclass
class FlashCandidate:
    path: str
    drive: str
    name: str
    score: int
    size: int
    modified: str
    preview: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


def score_file(path: Path, *, check_content: bool = True) -> int:
    name = path.name
    score = 0
    if _identifier_in(name):
        score += 50
    elif re.search(r"4283|52[- ]?фз", normalize_text(name)) or "санитар" in normalize_text(name):
        score += 35
    text = ""
    if check_content and path.suffix.lower() in ALLOWED_EXTENSIONS:
        try:
            text = extract_text(path, max_chars=8000)
        except Exception:
            text = ""
        if _identifier_in(text):
            score += 35
        elif "санитарно-эпидемиологическ" in normalize_text(text) and "дет" in normalize_text(text):
            score += 20
        if any(marker in normalize_text(text) for marker in CHANGE_MARKERS):
            score += 10
    return score


def scan_location(
    root: Path | str,
    *,
    max_depth: int = 5,
    max_size_mb: int = 80,
    max_content_checks: int = 400,
    progress_cb: Callable[[str], None] | None = None,
) -> list[FlashCandidate]:
    """Сканирует папку или съёмный диск в поисках документов по производственному контролю."""
    root_path = Path(root)
    if not root_path.exists():
        return []
    candidates: list[FlashCandidate] = []
    content_checks = 0
    base_depth = len(root_path.parts)

    for dirpath, dirnames, filenames in os.walk(root_path, topdown=True):
        current = Path(dirpath)
        depth = len(current.parts) - base_depth
        dirnames[:] = [
            d
            for d in dirnames
            if d.lower() not in SKIP_DIR_NAMES and not d.startswith("$")
        ]
        if depth >= max_depth:
            dirnames[:] = []
        if progress_cb:
            progress_cb(str(current))
        for filename in filenames:
            p = current / filename
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_size > max_size_mb * 1024 * 1024:
                continue
            suffix = p.suffix.lower()
            if suffix not in ALLOWED_EXTENSIONS:
                continue
            check_content = content_checks < max_content_checks
            score = score_file(p, check_content=check_content)
            if check_content and suffix in (".pdf", ".docx", ".txt", ".html", ".htm", ".rtf"):
                content_checks += 1
            if score < 35:
                continue
            text = extract_text(p, max_chars=6000) if check_content else ""
            meta = parse_act_metadata(p, text)
            candidates.append(
                FlashCandidate(
                    path=str(p),
                    drive=str(root_path),
                    name=filename,
                    score=score,
                    size=st.st_size,
                    modified=datetime.fromtimestamp(st.st_mtime).strftime("%d.%m.%Y %H:%M"),
                    preview=text[:300].replace("\n", " "),
                    meta=meta,
                )
            )
    candidates.sort(key=lambda c: (-c.score, c.name.lower()))
    return candidates


def scan_drives(drives: Iterable[str], progress_cb: Callable[[str], None] | None = None) -> list[FlashCandidate]:
    result: list[FlashCandidate] = []
    for drive in drives:
        result.extend(scan_location(drive, progress_cb=progress_cb))
    result.sort(key=lambda c: (-c.score, c.name.lower()))
    return result


def _windows_volume_label(drive: str) -> str:
    if not sys.platform.startswith("win"):
        return ""
    try:
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_unicode_buffer(261)
        fs_buf = ctypes.create_unicode_buffer(261)
        ok = kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(drive),
            buf,
            len(buf),
            None,
            None,
            None,
            fs_buf,
            len(fs_buf),
        )
        return buf.value if ok else ""
    except Exception:
        return ""


def list_removable_drives(include_fixed_named_consultant: bool = True) -> list[str]:
    """Возвращает буквы съёмных дисков (например, ['E:\\\\'])."""
    if not sys.platform.startswith("win"):
        return []
    drives: list[str] = []
    try:
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_unicode_buffer(512)
        length = kernel32.GetLogicalDriveStringsW(len(buf), buf)
        if not length:
            return []
        raw = buf.value.split("\x00")
        for drive in raw:
            if not drive:
                continue
            drive_type = kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive))
            if drive_type == 2:  # DRIVE_REMOVABLE
                drives.append(drive)
            elif include_fixed_named_consultant:
                label = normalize_text(_windows_volume_label(drive))
                if "consultant" in label or "консультант" in label:
                    drives.append(drive)
    except Exception:
        return drives
    return drives


def removable_drives_signature() -> tuple[str, ...]:
    return tuple(sorted(list_removable_drives()))


def copy_act_file(source: Path, folder: Path, meta: dict[str, Any] | None = None) -> Path:
    """Копирует акт в папку журнала, не создавая дубликатов по содержимому."""
    folder.mkdir(parents=True, exist_ok=True)
    digest = hash_file(source)
    # Если такой же файл уже есть в папке — не копируем повторно
    for existing in folder.glob("НПА*"):
        if existing.is_file() and existing.suffix.lower() == source.suffix.lower():
            try:
                if existing.stat().st_size == source.stat().st_size and hash_file(existing) == digest:
                    return existing
            except OSError:
                continue
    meta = meta or {}
    date_part = ""
    if meta.get("effective_from") and parse_iso_date(meta["effective_from"]):
        date_part = parse_iso_date(meta["effective_from"]).strftime("%d.%m.%Y")
    number_part = re.sub(r"[^\w\-]+", "_", str(meta.get("number", ""))).strip("_")
    name_parts = ["НПА"]
    if date_part:
        name_parts.append(date_part)
    if number_part:
        name_parts.append(f"№{number_part}")
    stem = "_".join(name_parts)
    safe_orig = re.sub(r'[<>:"/\\|?*]+', "_", source.stem).strip(" ._")[:80]
    target = folder / f"{stem}_{safe_orig}{source.suffix.lower()}"
    counter = 2
    while target.exists():
        try:
            if hash_file(target) == digest:
                return target
        except OSError:
            pass
        target = folder / f"{stem}_{safe_orig}_{counter}{source.suffix.lower()}"
        counter += 1
    target.write_bytes(source.read_bytes())
    return target
