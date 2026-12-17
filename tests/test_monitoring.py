from __future__ import annotations

from prodkontrol.monitoring import (
    parse_feed_or_page,
    run_monitor,
)
from prodkontrol.storage import Database


RSS_1 = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel>
<item>
  <title>Новости Роспотребнадзора</title>
  <link>https://example.org/news/1</link>
  <description>Текущие новости</description>
</item>
</channel></rss>"""

RSS_2 = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel>
<item>
  <title>Новости Роспотребнадзора</title>
  <link>https://example.org/news/1</link>
  <description>Текущие новости</description>
</item>
<item>
  <title>Утверждены изменения в СП 2.4.2.4283-26</title>
  <link>https://example.org/news/2</link>
  <description>Постановление вступает в силу с 1 января 2027 года</description>
</item>
</channel></rss>"""


def _fetch_rss_1(url, timeout):
    return RSS_1, "https://example.org/rss", "application/rss+xml"


def _fetch_rss_2(url, timeout):
    return RSS_2, "https://example.org/rss", "application/rss+xml"


def test_parse_rss_and_html():
    items = parse_feed_or_page(RSS_2, "https://example.org/rss", "application/rss+xml")
    titles = [i[0] for i in items]
    assert "Утверждены изменения в СП 2.4.2.4283-26" in titles
    html = '<html><body><a href="/doc/5">Изменения в СП 2.4.2.4283-26</a></body></html>'
    items = parse_feed_or_page(html, "https://example.org/", "text/html")
    assert any("Изменения в СП" in t for t, _, _ in items)


def test_monitor_baseline_then_new_mention(settings, db, tmp_path):
    settings.monitor_sources = ["https://example.org/rss"]

    first = run_monitor(db, settings, fetch_func=_fetch_rss_1)
    assert first.baseline is True
    assert first.new_mentions == []
    assert db.pending_changes() == []

    second = run_monitor(db, settings, fetch_func=_fetch_rss_2)
    assert second.baseline is False
    assert len(second.new_mentions) == 1
    mention = second.new_mentions[0]
    assert "4283-26" in mention.title
    pending = db.pending_changes()
    assert len(pending) == 1
    assert pending[0]["status"] == "need_flash"

    # Повторная проверка того же источника не создаёт дубль
    third = run_monitor(db, settings, fetch_func=_fetch_rss_2)
    assert third.new_mentions == []
    assert len(db.pending_changes()) == 1


def test_monitor_ignores_irrelevant_items(settings, db):
    settings.monitor_sources = ["https://example.org/rss"]
    rss = """<?xml version="1.0"?><rss><channel><item>
    <title>Изменения в правилах торговли</title>
    <link>https://example.org/3</link>
    <description>Новые требования</description>
    </item></channel></rss>"""
    run_monitor(db, settings, fetch_func=lambda u, t: (RSS_1, u, "application/rss+xml"))
    result = run_monitor(db, settings, fetch_func=lambda u, t: (rss, u, "application/rss+xml"))
    assert result.new_mentions == []


def test_monitor_errors_do_not_crash(settings, db):
    settings.monitor_sources = ["https://bad.example/rss", "https://example.org/rss"]

    def fetch(url, timeout):
        if "bad.example" in url:
            raise RuntimeError("нет соединения")
        return RSS_1, url, "application/rss+xml"

    result = run_monitor(db, settings, fetch_func=fetch)
    assert result.sources_checked == 1
    assert len(result.errors) == 1
    assert result.baseline is True


def test_monitor_all_sources_failed(settings, db):
    settings.monitor_sources = ["https://bad.example/rss"]

    def fetch(url, timeout):
        raise RuntimeError("нет соединения")

    result = run_monitor(db, settings, fetch_func=fetch)
    assert result.sources_checked == 0
    assert result.errors
    assert db.pending_changes() == []
