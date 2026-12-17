from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .acts import SP_BASIS_FULL
from .autostart import apply_autostart
from .flash import combine_title, copy_act_file, hash_file, parse_act_metadata, extract_text
from .journal import (
    JournalWriteError,
    copy_base_legal_files,
    generate_journal,
    journal_path,
    make_acts_hash,
)
from .models import Settings, format_ru_date, parse_iso_date
from .monitoring import MonitorResult, run_monitor
from .program import (
    ProgramWriteError,
    generate_program,
    program_path,
    read_program_approval_date,
)
from .storage import ConfigStore, Database


class AppService:
    def __init__(self, config: ConfigStore | None = None, db: Database | None = None):
        self.config = config or ConfigStore()
        self.db = db or Database()
        self.settings: Settings = self.config.load()

    # --------------------------------------------------------------- settings
    def save_settings(self, settings: Settings, *, regenerate: bool = True) -> None:
        self.settings = settings
        self.config.save(settings)
        try:
            apply_autostart(settings.autostart)
        except Exception:
            # Автозапуск не должен блокировать сохранение настроек
            pass
        if regenerate and settings.configured and not settings.validation_errors():
            self.regenerate_after_settings_change()

    def regenerate_after_settings_change(self) -> None:
        year = date.today().year
        try:
            self.regenerate_journal(year)
        except (JournalWriteError, OSError):
            pass
        try:
            last = self.db.last_program_version()
            approval = parse_iso_date(last["approval_date"]) if last else None
            self.generate_program(approval_date=approval or date.today())
        except (ProgramWriteError, OSError):
            pass

    # ---------------------------------------------------------------- journal
    def regenerate_journal(self, year: int | None = None) -> tuple[Path, int]:
        year = year or date.today().year
        acts = self.db.acts_for_journal(year)
        overrides = self.db.rule_overrides()
        return generate_journal(
            self.settings, acts, year, overrides=overrides
        )

    def ensure_journal_for_year(self, year: int | None = None) -> tuple[Path, int]:
        return self.regenerate_journal(year)

    # ---------------------------------------------------------------- program
    def generate_program(
        self,
        approval_date: date | None = None,
        *,
        archive_existing: bool = True,
    ) -> Path:
        approval_date = approval_date or date.today()
        acts = self.db.acts_effective_on(approval_date)
        # Базовые акты показываем всегда, даже если дата утверждения раньше даты вступления
        base = self.db.base_acts()
        known = {a["id"] for a in acts}
        for a in base:
            if a["id"] not in known:
                acts.append(a)
        acts.sort(key=lambda a: (0 if a.get("kind") == "base" else 1, a.get("effective_from", ""), a.get("id", 0)))
        overrides = self.db.rule_overrides()
        path = generate_program(
            self.settings,
            acts,
            approval_date,
            overrides=overrides,
            archive_existing=archive_existing,
        )
        self.db.add_program_version(
            approval_date.isoformat(), str(path), make_acts_hash(acts)
        )
        return path

    # ------------------------------------------------------------ monitoring
    def check_monitor(self) -> MonitorResult:
        result = run_monitor(self.db, self.settings)
        self.settings.last_monitor_at = result.checked_at
        self.config.save(self.settings)
        return result

    def pending_changes(self, statuses: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        return self.db.pending_changes(statuses)

    def await_flash_changes(self) -> list[dict[str, Any]]:
        return self.db.pending_changes(("need_flash", "flash_waiting"))

    def mark_flash_waiting(self) -> None:
        for change in self.db.pending_changes(("need_flash",)):
            self.db.update_pending_change(change["id"], status="flash_waiting")

    def dismiss_pending(self, change_id: int) -> None:
        self.db.update_pending_change(change_id, status="dismissed")

    # ------------------------------------------------------ apply legal change
    def apply_imported_act(
        self,
        source_path: Path | str,
        meta: dict[str, Any],
        *,
        pending_id: int | None = None,
        for_journal_year: int | None = None,
    ) -> dict[str, Any]:
        """Сохраняет акт с флешки, обновляет вторые листы и программу."""
        src = Path(source_path)
        if not src.exists():
            raise FileNotFoundError(f"Файл не найден: {src}")
        effective = parse_iso_date(meta.get("effective_from"))
        if effective is None:
            raise ValueError("Не указана или неверно указана дата вступления в силу.")
        title = str(meta.get("title", "")).strip()
        if not title:
            text = extract_text(src)
            parsed = parse_act_metadata(src, text)
            parsed.update({k: v for k, v in meta.items() if v})
            meta = parsed
            title = combine_title(meta) or src.stem
        elif not any(
            word in title.lower() for word in ("постановлен", "приказ", "закон", "сп")
        ):
            title = combine_title({**meta, "title": title}) or title

        digest = hash_file(src)
        existing = self.db.find_act_by_hash(digest)
        if existing:
            act_id = int(existing["id"])
            saved_path = existing.get("file_path") or str(src)
        else:
            saved = copy_act_file(src, Path(self.settings.save_folder), meta)
            saved_path = str(saved)
            base_sp = self.db.find_act_by_code("sp19")
            act_id = self.db.add_act(
                title=title,
                effective_from=effective.isoformat(),
                kind="amendment",
                doc_type=str(meta.get("doc_type", "Нормативный акт")),
                number=str(meta.get("number", "")),
                date_str=str(meta.get("date", "")),
                effective_to=str(meta.get("effective_to", "")),
                amends_id=int(base_sp["id"]) if base_sp else None,
                source="Флешка КонсультантПлюс",
                file_path=saved_path,
                file_hash=digest,
                notes=str(
                    meta.get("notes")
                    or "Изменение нормативной базы; вступает в силу "
                    f"{format_ru_date(effective)}"
                ),
            )

        # Необязательный патч правил рядом с файлом акта (rules_patch.json)
        patch_applied = self._try_apply_rules_patch(src.parent, effective, act_id)

        if pending_id:
            self.db.update_pending_change(
                pending_id,
                status="confirmed",
                doc_path=saved_path,
                act_id=act_id,
                meta=meta,
            )

        # Новая программа с датой утверждения, равной дате вступления в силу
        program_file = self.generate_program(approval_date=effective)

        # Журнал: текущий и год вступления в силу (если отличается)
        journal_files: list[Path] = []
        today = date.today()
        years = {today.year, effective.year}
        for year in sorted(years):
            if year < 2026:
                continue
            try:
                path, _ = self.regenerate_journal(year)
                journal_files.append(path)
            except JournalWriteError:
                # Файл может быть открыт в Excel — сообщим вызывающему коду
                if year == today.year:
                    raise

        return {
            "act_id": act_id,
            "file_path": saved_path,
            "program_path": str(program_file),
            "journal_paths": [str(p) for p in journal_files],
            "effective_from": effective.isoformat(),
            "patch_applied": patch_applied,
        }

    def _try_apply_rules_patch(self, folder: Path, effective: date, act_id: int) -> bool:
        candidates = [folder / "rules_patch.json", folder / "rules_update.json"]
        for path in candidates:
            if not path.exists():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            items = data.get("rules") if isinstance(data, dict) else data
            if not isinstance(items, list):
                continue
            applied = False
            for item in items:
                if not isinstance(item, dict):
                    continue
                rule_id = item.get("rule_id") or item.get("id")
                rule_data = item.get("data") or {
                    k: v for k, v in item.items() if k not in ("rule_id", "id")
                }
                if rule_id and rule_data:
                    self.db.add_rule_override(
                        str(rule_id), effective.isoformat(), rule_data, act_id
                    )
                    applied = True
            return applied
        return False

    # ------------------------------------------------------------- startup
    def startup_sync(self) -> dict[str, Any]:
        """Вызывается при запуске приложения и при смене года."""
        result: dict[str, Any] = {"journal": None, "program": None, "errors": []}
        if not self.settings.configured or self.settings.validation_errors():
            return result
        try:
            path, count = self.ensure_journal_for_year()
            result["journal"] = (str(path), count)
        except Exception as exc:  # noqa: BLE001
            result["errors"].append(str(exc))
        try:
            if not program_path(self.settings).exists() or self.db.last_program_version() is None:
                approval = date.today()
                result["program"] = str(self.generate_program(approval_date=approval))
        except Exception as exc:  # noqa: BLE001
            result["errors"].append(str(exc))
        return result

    def program_approval_date(self) -> str | None:
        path = program_path(self.settings)
        return read_program_approval_date(path)

    def status_summary(self) -> dict[str, Any]:
        today = date.today()
        jp = journal_path(self.settings, today.year)
        pp = program_path(self.settings)
        return {
            "year": today.year,
            "journal_path": str(jp),
            "journal_exists": jp.exists(),
            "program_path": str(pp),
            "program_exists": pp.exists(),
            "program_approval_date": read_program_approval_date(pp),
            "pending_changes": len(
                self.db.pending_changes(("need_flash", "flash_waiting", "document_found"))
            ),
            "last_monitor_at": self.settings.last_monitor_at,
            "save_folder": self.settings.save_folder,
        }
