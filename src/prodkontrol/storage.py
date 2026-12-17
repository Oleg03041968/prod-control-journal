from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .acts import BASE_ACTS
from .models import Settings, parse_iso_date
from .paths import config_path, database_path


class ConfigStore:
    def __init__(self, path: Path | None = None):
        self.path = path or config_path()

    def load(self) -> Settings:
        if not self.path.exists():
            return Settings()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return Settings()
        return Settings.from_dict(data)

    def save(self, settings: Settings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(settings.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)


class Database:
    def __init__(self, path: Path | None = None):
        self.path = path or database_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        self.seed_base_acts()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS acts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT UNIQUE,
                    kind TEXT NOT NULL,
                    doc_type TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    number TEXT NOT NULL DEFAULT '',
                    date TEXT NOT NULL DEFAULT '',
                    effective_from TEXT NOT NULL DEFAULT '',
                    effective_to TEXT NOT NULL DEFAULT '',
                    amends_id INTEGER,
                    source TEXT NOT NULL DEFAULT '',
                    file_path TEXT NOT NULL DEFAULT '',
                    file_hash TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    added_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pending_changes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fingerprint TEXT UNIQUE NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL DEFAULT '',
                    snippet TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT '',
                    detected_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'need_flash',
                    doc_path TEXT NOT NULL DEFAULT '',
                    act_id INTEGER,
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS monitor_seen (
                    fingerprint TEXT PRIMARY KEY,
                    first_seen TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS program_versions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    approval_date TEXT NOT NULL,
                    path TEXT NOT NULL,
                    acts_hash TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS rule_overrides (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rule_id TEXT NOT NULL,
                    effective_from TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    act_id INTEGER,
                    created_at TEXT NOT NULL
                );
                """
            )

    # ------------------------------------------------------------------ acts
    def seed_base_acts(self) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._conn:
            for act in BASE_ACTS:
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO acts
                    (code, kind, doc_type, title, number, date, effective_from, effective_to,
                     amends_id, source, file_path, file_hash, notes, added_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, '', '', ?, ?)
                    """,
                    (
                        act["id"],
                        act["kind"],
                        act.get("doc_type", ""),
                        act["title"],
                        act.get("number", ""),
                        act.get("date", ""),
                        act.get("effective_from", ""),
                        act.get("effective_to", ""),
                        act.get("source", ""),
                        act.get("notes", ""),
                        now,
                    ),
                )

    def _row_to_act(self, row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    def base_acts(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM acts WHERE kind = 'base' ORDER BY effective_from, id"
            ).fetchall()
        return [self._row_to_act(r) for r in rows]

    def all_acts(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM acts ORDER BY effective_from, id").fetchall()
        return [self._row_to_act(r) for r in rows]

    def amendment_acts_for_year(self, year: int) -> list[dict[str, Any]]:
        """Акты, изменившие нормативную базу и вступившие в силу не позднее отчётного года."""
        end = date(year, 12, 31).isoformat()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM acts
                WHERE kind = 'amendment' AND effective_from <= ?
                  AND (effective_to = '' OR effective_to >= ?)
                ORDER BY effective_from, id
                """,
                (end, date(year, 1, 1).isoformat()),
            ).fetchall()
        return [self._row_to_act(r) for r in rows]

    def find_act_by_code(self, code: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM acts WHERE code = ?", (code,)).fetchone()
        return dict(row) if row else None

    def acts_effective_on(self, on_date: date) -> list[dict[str, Any]]:
        iso = on_date.isoformat()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM acts
                WHERE (effective_from = '' OR effective_from <= ?)
                  AND (effective_to = '' OR effective_to >= ?)
                ORDER BY kind = 'base' DESC, effective_from, id
                """,
                (iso, iso),
            ).fetchall()
        return [self._row_to_act(r) for r in rows]

    def acts_for_journal(self, year: int) -> list[dict[str, Any]]:
        return self.base_acts() + self.amendment_acts_for_year(year)

    def add_act(
        self,
        *,
        title: str,
        effective_from: str,
        kind: str = "amendment",
        doc_type: str = "",
        number: str = "",
        date_str: str = "",
        effective_to: str = "",
        amends_id: int | None = None,
        source: str = "",
        file_path: str = "",
        file_hash: str = "",
        notes: str = "",
    ) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO acts
                (code, kind, doc_type, title, number, date, effective_from, effective_to,
                 amends_id, source, file_path, file_hash, notes, added_at)
                VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    kind,
                    doc_type,
                    title,
                    number,
                    date_str,
                    effective_from,
                    effective_to,
                    amends_id,
                    source,
                    file_path,
                    file_hash,
                    notes,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def find_act_by_hash(self, file_hash: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM acts WHERE file_hash = ? LIMIT 1", (file_hash,)
            ).fetchone()
        return dict(row) if row else None

    # -------------------------------------------------------- pending changes
    def add_pending_change(
        self,
        *,
        fingerprint: str,
        title: str,
        url: str,
        snippet: str,
        source: str,
        status: str = "need_flash",
    ) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO pending_changes
                (fingerprint, title, url, snippet, source, detected_at, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (fingerprint, title, url, snippet, source, now, status, now),
            )
            if cur.lastrowid:
                return int(cur.lastrowid)
            row = self._conn.execute(
                "SELECT id FROM pending_changes WHERE fingerprint = ?", (fingerprint,)
            ).fetchone()
            return int(row["id"]) if row else 0

    def pending_changes(self, statuses: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM pending_changes"
        params: list[Any] = []
        if statuses:
            sql += " WHERE status IN (%s)" % ",".join("?" for _ in statuses)
            params.extend(statuses)
        sql += " ORDER BY detected_at DESC, id DESC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def update_pending_change(self, change_id: int, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = datetime.now().isoformat(timespec="seconds")
        if "meta" in fields:
            fields["meta_json"] = json.dumps(fields.pop("meta"), ensure_ascii=False)
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [change_id]
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE pending_changes SET {cols} WHERE id = ?", vals)

    def get_pending_change(self, change_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM pending_changes WHERE id = ?", (change_id,)
            ).fetchone()
        return dict(row) if row else None

    # ----------------------------------------------------------- monitor seen
    def is_seen(self, fingerprint: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM monitor_seen WHERE fingerprint = ?", (fingerprint,)
            ).fetchone()
        return row is not None

    def mark_seen(self, fingerprint: str) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO monitor_seen (fingerprint, first_seen) VALUES (?, ?)",
                (fingerprint, now),
            )

    def seen_count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS n FROM monitor_seen").fetchone()
        return int(row["n"]) if row else 0

    # ------------------------------------------------------- program versions
    def add_program_version(
        self, approval_date: str, path: str, acts_hash: str = ""
    ) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO program_versions (approval_date, path, acts_hash, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (approval_date, path, acts_hash, now),
            )
            return int(cur.lastrowid)

    def last_program_version(self) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM program_versions ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return dict(row) if row else None

    # ---------------------------------------------------------- rule overrides
    def add_rule_override(
        self, rule_id: str, effective_from: str, data: dict[str, Any], act_id: int | None = None
    ) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO rule_overrides (rule_id, effective_from, data_json, act_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (rule_id, effective_from, json.dumps(data, ensure_ascii=False), act_id, now),
            )
            return int(cur.lastrowid)

    def rule_overrides(self, rule_id: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM rule_overrides"
        params: list[Any] = []
        if rule_id:
            sql += " WHERE rule_id = ?"
            params.append(rule_id)
        sql += " ORDER BY effective_from, id"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["data"] = json.loads(item.get("data_json") or "{}")
            except ValueError:
                item["data"] = {}
            result.append(item)
        return result


def act_year(act: dict[str, Any]) -> int | None:
    d = parse_iso_date(act.get("effective_from"))
    return d.year if d else None
