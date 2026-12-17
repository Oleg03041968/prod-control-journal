from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .acts import CHANGE_MARKERS, TRACKED_IDENTIFIERS
from .flash import normalize_text
from .models import Settings
from .storage import Database

BASELINE_KEY = "__baseline_completed__"


@dataclass
class Mention:
    source: str
    title: str
    url: str
    snippet: str
    fingerprint: str
    published: str = ""


@dataclass
class MonitorResult:
    new_mentions: list[Mention] = field(default_factory=list)
    all_mentions: list[Mention] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    baseline: bool = False
    sources_checked: int = 0
    checked_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))


def _decode_response(resp: requests.Response) -> str:
    content = resp.content
    content_type = resp.headers.get("content-type", "").lower()
    enc = None
    m = re.search(r"charset=([\w\-]+)", content_type)
    if m:
        enc = m.group(1)
    elif resp.encoding and resp.encoding.lower() not in ("iso-8859-1", "latin-1"):
        enc = resp.encoding
    if not enc:
        enc = resp.apparent_encoding or "utf-8"
    try:
        return content.decode(enc, errors="replace")
    except LookupError:
        return content.decode("utf-8", errors="replace")


def http_get(url: str, timeout: int = 15) -> tuple[str, str, str]:
    """Возвращает (текст, итоговый URL, content-type). Пробует https/http."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ru-RU,ru;q=0.9",
    }
    urls = [url]
    if url.startswith("https://"):
        urls.append("http://" + url[len("https://"):])
    elif url.startswith("http://"):
        urls.append("https://" + url[len("http://"):])
    last_error: Exception | None = None
    for candidate in urls:
        try:
            resp = requests.get(candidate, headers=headers, timeout=timeout, allow_redirects=True)
            resp.raise_for_status()
            return _decode_response(resp), str(resp.url), resp.headers.get("content-type", "")
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue
    raise RuntimeError(f"Не удалось загрузить {url}: {last_error}")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_feed_or_page(
    text: str, base_url: str, content_type: str = ""
) -> list[tuple[str, str, str]]:
    """Извлекает элементы (заголовок, ссылка, описание) из RSS/Atom или HTML."""
    items: list[tuple[str, str, str]] = []
    head = text[:1000].lower()
    is_xml = (
        "xml" in content_type.lower()
        or head.lstrip().startswith("<?xml")
        or "<rss" in head
        or "<feed" in head
    )
    if is_xml:
        try:
            soup = BeautifulSoup(text, "xml")
        except Exception:
            soup = BeautifulSoup(text, "html.parser")
        for node in soup.find_all(["item", "entry"]):
            title_el = node.find("title")
            title = _clean(title_el.get_text(" ")) if title_el else ""
            link = ""
            link_el = node.find("link")
            if link_el:
                link = link_el.get("href") or _clean(link_el.get_text(" ")) or ""
            desc_el = node.find(["description", "summary", "content"])
            desc = _clean(desc_el.get_text(" ")) if desc_el else ""
            if title:
                items.append((title, urljoin(base_url, link), desc[:500]))
        return items

    soup = BeautifulSoup(text, "html.parser")
    for a in soup.find_all("a", href=True):
        title = _clean(a.get_text(" "))
        if len(title) < 12:
            continue
        href = urljoin(base_url, a["href"])
        items.append((title, href, title))
    # Сама страница может быть публикацией (учитываем только заголовок и meta description)
    page_title = ""
    if soup.title and soup.title.string:
        page_title = _clean(soup.title.string)
    meta_desc = ""
    meta = soup.find("meta", attrs={"name": re.compile("description", re.I)})
    if meta and meta.get("content"):
        meta_desc = _clean(meta.get("content"))
    if page_title:
        items.append((page_title, base_url, meta_desc[:500]))
    return items


SUBJECT_MARKERS = [
    "санитарно-эпидемиолог",
    "санитарные правила",
    "санпин",
    "производственный контроль",
]
CONTEXT_MARKERS = [
    "лагер",
    "дет",
    "образовательн",
    "дополнительн",
]


def _relevant(text: str, extra_keywords: list[str] | None = None) -> bool:
    norm = normalize_text(text)
    has_identifier = any(normalize_text(ident) in norm for ident in TRACKED_IDENTIFIERS)
    has_extra = any(
        normalize_text(k) in norm for k in (extra_keywords or []) if k.strip()
    )
    # Общий контекст: санитарные правила + дети/образование/лагерь + признак изменения
    has_subject_context = any(m in norm for m in SUBJECT_MARKERS) and any(
        c in norm for c in CONTEXT_MARKERS
    )
    if not (has_identifier or has_extra or has_subject_context):
        return False
    return any(marker in norm for marker in CHANGE_MARKERS)


def make_fingerprint(source: str, title: str, url: str) -> str:
    raw = f"{source}|{normalize_text(title)}|{url}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def check_sources(
    settings: Settings,
    *,
    timeout: int = 15,
    fetch_func: Callable[[str, int], tuple[str, str, str]] | None = None,
) -> tuple[list[Mention], list[str], int]:
    """Проверяет источники и возвращает (упоминания, ошибки, число успешных источников)."""
    fetch = fetch_func or http_get
    mentions: list[Mention] = []
    errors: list[str] = []
    sources_ok = 0
    seen_fp: set[str] = set()

    for source in settings.monitor_sources:
        source = source.strip()
        if not source:
            continue
        try:
            text, final_url, content_type = fetch(source, timeout)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{source}: {exc}")
            continue
        sources_ok += 1
        try:
            items = parse_feed_or_page(text, final_url, content_type)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{source}: ошибка разбора страницы: {exc}")
            continue
        for title, url, desc in items:
            combined = f"{title} {desc}"
            if not _relevant(combined, settings.monitor_extra_keywords):
                continue
            fp = make_fingerprint(source, title, url)
            if fp in seen_fp:
                continue
            seen_fp.add(fp)
            mentions.append(
                Mention(
                    source=source,
                    title=title[:500],
                    url=url,
                    snippet=_clean(desc)[:500],
                    fingerprint=fp,
                )
            )
    return mentions, errors, sources_ok


def run_monitor(
    db: Database,
    settings: Settings,
    *,
    timeout: int = 15,
    fetch_func: Callable[[str, int], tuple[str, str, str]] | None = None,
) -> MonitorResult:
    """Проверяет Интернет. При первом успешном запуске фиксирует базовую линию без уведомлений."""
    mentions, errors, sources_ok = check_sources(
        settings, timeout=timeout, fetch_func=fetch_func
    )
    result = MonitorResult(
        all_mentions=mentions, errors=errors, sources_checked=sources_ok
    )
    if sources_ok == 0:
        return result

    first_run = not db.is_seen(BASELINE_KEY)
    if first_run:
        result.baseline = True
        for m in mentions:
            db.mark_seen(m.fingerprint)
        db.mark_seen(BASELINE_KEY)
        return result

    for m in mentions:
        if db.is_seen(m.fingerprint):
            continue
        db.mark_seen(m.fingerprint)
        db.add_pending_change(
            fingerprint=m.fingerprint,
            title=m.title,
            url=m.url,
            snippet=m.snippet,
            source=m.source,
            status="need_flash",
        )
        result.new_mentions.append(m)
    return result
