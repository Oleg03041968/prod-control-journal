from __future__ import annotations

import getpass
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, QUrl, Signal, Qt
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QMessageBox,
    QSystemTrayIcon,
)

from . import APP_NAME
from .flash import (
    extract_text,
    list_removable_drives,
    parse_act_metadata,
    scan_drives,
)
from .journal import JournalWriteError, journal_path
from .models import parse_iso_date
from .monitoring import MonitorResult
from .program import ProgramWriteError, program_path
from .service import AppService
from .ui.change_dialogs import (
    ActConfirmDialog,
    FlashCandidatesDialog,
    FlashRequestDialog,
)
from .ui.icons import make_tray_icon
from .ui.main_window import MainWindow
from .ui.print_dialog import PrintDialog
from .ui.settings_dialog import SettingsDialog


class MonitorThread(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, service: AppService, parent=None):
        super().__init__(parent)
        self.service = service

    def run(self) -> None:  # noqa: D401
        try:
            result = self.service.check_monitor()
            self.done.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class FlashScanThread(QThread):
    done = Signal(list)

    def __init__(self, drives: list[str], parent=None):
        super().__init__(parent)
        self.drives = drives

    def run(self) -> None:
        try:
            self.done.emit(scan_drives(self.drives))
        except Exception:  # noqa: BLE001
            self.done.emit([])


class SingleInstance(QObject):
    messageReceived = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        user = "".join(ch for ch in getpass.getuser() if ch.isalnum() or ch in "-_") or "user"
        self.name = f"prodkontrol-{user}"
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._on_new_connection)
        self.is_primary = self.server.listen(self.name)
        if not self.is_primary:
            # Возможен «зависший» сокет от предыдущего аварийного завершения
            probe = QLocalSocket()
            probe.connectToServer(self.name)
            if not probe.waitForConnected(300):
                QLocalServer.removeServer(self.name)
                self.is_primary = self.server.listen(self.name)

    def notify_primary(self) -> bool:
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if socket.waitForConnected(500):
            socket.write(b"show")
            socket.flush()
            socket.waitForBytesWritten(500)
            socket.disconnectFromServer()
            return True
        return False

    def _on_new_connection(self) -> None:
        while self.server.hasPendingConnections():
            conn = self.server.nextPendingConnection()
            if conn:
                conn.waitForReadyRead(100)
                conn.readAll()
                conn.disconnectFromServer()
                self.messageReceived.emit()


class AppController(QObject):
    def __init__(self, app: QApplication, service: AppService, start_minimized: bool = False):
        super().__init__()
        self.app = app
        self.service = service
        self.start_minimized = start_minimized
        self.allow_close = False
        self.tray_hint_shown = False
        self._monitor_thread: MonitorThread | None = None
        self._flash_thread: FlashScanThread | None = None
        self._flash_manual_mode = False
        self._active_pending_id: int | None = None
        self._last_year = date.today().year

        self.window = MainWindow(service, self)
        self.tray = QSystemTrayIcon(make_tray_icon(), self)
        self.tray.setToolTip(APP_NAME)
        self._build_tray_menu()
        self.tray.activated.connect(self._on_tray_activated)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

        self.scheduler_timer = QTimer(self)
        self.scheduler_timer.setInterval(20_000)
        self.scheduler_timer.timeout.connect(self._tick)
        self.scheduler_timer.start()

        self.flash_timer = QTimer(self)
        self.flash_timer.setInterval(1500)
        self.flash_timer.timeout.connect(self._flash_poll)

        self._startup()

    # ------------------------------------------------------------------ startup
    def _startup(self) -> None:
        s = self.service.settings
        configured = bool(s.configured) and not s.validation_errors()
        if configured:
            result = self.service.startup_sync()
            self.window.refresh_status()
            errors = result.get("errors") or []
            if errors:
                self.window.set_status("Замечания при запуске: " + "; ".join(errors))
            if not self.start_minimized or not self.tray.isVisible():
                self.window.show()
            if s.monitor_enabled:
                QTimer.singleShot(1500, lambda: self._maybe_monitor(auto=True))
        else:
            # Без настроек приложение не может работать в фоне — показываем окно и настройки
            self.window.show()
            QTimer.singleShot(250, self.open_settings_dialog)

    def _build_tray_menu(self) -> None:
        menu = self.tray.contextMenu()
        if menu is None:
            from PySide6.QtWidgets import QMenu

            menu = QMenu()
            self.tray.setContextMenu(menu)
        open_action = QAction("Открыть", self)
        open_action.triggered.connect(self.show_window)
        gen_action = QAction("Сформировать журнал", self)
        gen_action.triggered.connect(lambda: self.generate_journal(show_message=True))
        print_action = QAction("Печать…", self)
        print_action.triggered.connect(self.open_print_dialog)
        monitor_action = QAction("Проверить изменения НПА", self)
        monitor_action.triggered.connect(lambda: self.check_monitor_now(manual=True))
        settings_action = QAction("Настройки…", self)
        settings_action.triggered.connect(self.open_settings_dialog)
        quit_action = QAction("Выход", self)
        quit_action.triggered.connect(self.quit_app)
        for action in (
            open_action,
            gen_action,
            print_action,
            monitor_action,
            settings_action,
        ):
            menu.addAction(action)
        menu.addSeparator()
        menu.addAction(quit_action)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.DoubleClick,
            QSystemTrayIcon.ActivationReason.Trigger,
        ):
            self.show_window()

    def show_window(self) -> None:
        self.window.showNormal()
        self.window.activateWindow()
        self.window.raise_()
        self.window.refresh_status()

    # ------------------------------------------------------------------ timers
    def _tick(self) -> None:
        s = self.service.settings
        if not s.configured:
            return
        today = date.today()
        if today.year != self._last_year:
            self._last_year = today.year
            self.service.startup_sync()
            self.window.refresh_status()
            self.tray.showMessage(
                APP_NAME, f"Начался новый год — сформирован журнал за {today.year} год."
            )
        if s.monitor_enabled and self._monitor_thread is None:
            self._maybe_monitor(auto=True)

    def _monitor_due(self) -> bool:
        s = self.service.settings
        if not s.monitor_enabled:
            return False
        if not s.last_monitor_at:
            return True
        try:
            last = datetime.fromisoformat(s.last_monitor_at)
        except ValueError:
            return True
        return datetime.now() - last >= timedelta(hours=int(s.monitor_interval_hours))

    def _maybe_monitor(self, auto: bool = True) -> None:
        if self._monitor_thread is not None:
            return
        if auto and not self._monitor_due():
            return
        self.check_monitor_now(manual=not auto)

    # ----------------------------------------------------------------- settings
    def open_settings_dialog(self) -> None:
        dialog = SettingsDialog(self.service.settings, self.window)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self.service.save_settings(dialog.settings, regenerate=True)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self.window, "Настройки", f"Не удалось сохранить настройки: {exc}")
            return
        result = self.service.startup_sync()
        self.window.refresh_status()
        errors = result.get("errors") or []
        if errors:
            QMessageBox.warning(
                self.window,
                "Настройки сохранены",
                "Настройки сохранены, но при формировании документов возникли замечания:\n\n"
                + "\n".join(errors),
            )
            self.window.set_status("Настройки сохранены с замечаниями: " + "; ".join(errors))
        else:
            self.window.set_status("Настройки сохранены. Журнал и программа обновлены.")
            self.tray.showMessage(APP_NAME, "Настройки сохранены, документы обновлены.")

    # ------------------------------------------------------------------ journal
    def generate_journal(self, show_message: bool = True) -> bool:
        s = self.service.settings
        if not s.configured or s.validation_errors():
            QMessageBox.warning(
                self.window,
                "Журнал",
                "Сначала заполните настройки приложения (учреждение, руководитель, "
                "ответственное лицо, папка).",
            )
            return False
        try:
            path, count = self.service.regenerate_journal()
        except (JournalWriteError, OSError) as exc:
            QMessageBox.warning(self.window, "Журнал", str(exc))
            self.window.set_status(str(exc))
            return False
        self.window.refresh_status()
        self.window.set_status(f"Журнал сформирован: {path} (строк: {count}).")
        if show_message:
            QMessageBox.information(
                self.window,
                "Журнал сформирован",
                f"Файл: {path}\nСтрок в журнале: {count}",
            )
        return True

    def generate_program(self, show_message: bool = True) -> bool:
        s = self.service.settings
        if not s.configured or s.validation_errors():
            QMessageBox.warning(self.window, "Программа", "Сначала заполните настройки приложения.")
            return False
        existing = self.service.program_approval_date()
        approval = parse_iso_date(existing) or date.today()
        try:
            path = self.service.generate_program(approval_date=approval)
        except (ProgramWriteError, OSError) as exc:
            QMessageBox.warning(self.window, "Программа", str(exc))
            self.window.set_status(str(exc))
            return False
        self.window.refresh_status()
        self.window.set_status(f"Программа сформирована: {path}.")
        if show_message:
            QMessageBox.information(self.window, "Программа сформирована", f"Файл: {path}")
        return True

    def open_journal(self) -> None:
        s = self.service.settings
        if not s.configured:
            self.open_settings_dialog()
            return
        path = journal_path(s, date.today().year)
        if not path.exists() and not self.generate_journal(show_message=False):
            return
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self.window, "Открытие файла", str(exc))

    def open_program(self) -> None:
        s = self.service.settings
        if not s.configured:
            self.open_settings_dialog()
            return
        path = program_path(s)
        if not path.exists() and not self.generate_program(show_message=False):
            return
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self.window, "Открытие файла", str(exc))

    def open_folder(self) -> None:
        s = self.service.settings
        if not s.configured or not s.save_folder:
            self.open_settings_dialog()
            return
        folder = Path(s.save_folder)
        folder.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(folder))  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self.window, "Открытие папки", str(exc))

    def open_print_dialog(self) -> None:
        if not self.service.settings.configured:
            self.open_settings_dialog()
            return
        dialog = PrintDialog(self.service, self.window)
        dialog.exec()

    # --------------------------------------------------------------- monitoring
    def check_monitor_now(self, manual: bool = True) -> None:
        if not self.service.settings.configured:
            if manual:
                QMessageBox.information(
                    self.window, "Мониторинг НПА", "Сначала заполните настройки приложения."
                )
            return
        if self._monitor_thread is not None:
            if manual:
                self.window.set_status("Проверка нормативных актов уже выполняется…")
            return
        self.window.set_status("Проверка изменений нормативных актов в Интернете…")
        thread = MonitorThread(self.service, self)
        self._monitor_thread = thread
        thread.done.connect(lambda result: self._on_monitor_done(result, manual))
        thread.failed.connect(lambda err: self._on_monitor_failed(err, manual))
        thread.finished.connect(self._clear_monitor_thread)
        thread.start()

    def _clear_monitor_thread(self) -> None:
        self._monitor_thread = None

    def _on_monitor_failed(self, error: str, manual: bool) -> None:
        self.window.set_status(f"Ошибка мониторинга НПА: {error}")
        if manual:
            QMessageBox.warning(self.window, "Мониторинг НПА", f"Не удалось выполнить проверку: {error}")

    def _on_monitor_done(self, result: MonitorResult, manual: bool) -> None:
        self.window.refresh_status()
        if result.errors and manual:
            details = "\n".join(result.errors[:6])
            QMessageBox.information(
                self.window,
                "Мониторинг НПА",
                "Часть источников оказалась недоступна:\n\n"
                + details
                + (
                    f"\n\nПроверено источников: {result.sources_checked}."
                    if result.sources_checked
                    else "\n\nНи один источник не удалось проверить. Проверьте подключение к Интернету."
                ),
            )
        if result.baseline:
            self.window.set_status(
                "Первая проверка выполнена: зафиксирована базовая линия. "
                "О новых упоминаниях приложение сообщит при следующих проверках."
            )
            if manual:
                QMessageBox.information(
                    self.window,
                    "Мониторинг НПА",
                    "Проверка выполнена. Зафиксирована базовая линия: уже опубликованные "
                    "материалы учтены без уведомлений. О новых упоминаниях об изменениях "
                    "приложение сообщит при следующих проверках.",
                )
            return
        if result.new_mentions:
            self.window.set_status(
                f"Обнаружено новых упоминаний об изменениях НПА: {len(result.new_mentions)}. "
                "Подключите флешку КонсультантПлюс."
            )
            self.tray.showMessage(
                APP_NAME,
                "Обнаружено упоминание об изменении НПА. Подключите флешку КонсультантПлюс.",
                QSystemTrayIcon.MessageIcon.Information,
                8000,
            )
            self._prompt_flash_for_mention(result.new_mentions[0])
        elif manual:
            self.window.set_status("Проверка завершена: новых изменений НПА не обнаружено.")
            if not result.errors:
                QMessageBox.information(
                    self.window, "Мониторинг НПА", "Новых изменений нормативных актов не обнаружено."
                )
        else:
            self.window.set_status("Проверка НПА завершена: новых изменений не обнаружено.")

    def _pending_by_fingerprint(self, fingerprint: str) -> dict | None:
        for item in self.service.db.pending_changes():
            if item.get("fingerprint") == fingerprint:
                return item
        return None

    def _prompt_flash_for_mention(self, mention) -> None:
        pending = self._pending_by_fingerprint(mention.fingerprint)
        if not pending:
            return
        self._prompt_flash_for_change(pending)

    def _prompt_flash_for_change(self, change: dict) -> None:
        self._active_pending_id = int(change["id"])
        dialog = FlashRequestDialog(change, self.window)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self.window.set_status(
                "Изменение НПА сохранено в списке ожидающих. Флешку можно подключить позже."
            )
            return
        if dialog.action == FlashRequestDialog.ACTION_WAIT:
            self.service.db.update_pending_change(int(change["id"]), status="flash_waiting")
            self.start_flash_wait(manual=False)
        elif dialog.action == FlashRequestDialog.ACTION_MANUAL:
            self.import_manual_file(
                pending_id=int(change["id"]), mention_title=change.get("title", "")
            )

    def process_pending_change(self, change: dict) -> None:
        # Повторно показываем запрос с инструкцией
        self._prompt_flash_for_change(change)

    def import_from_flash_now(self) -> None:
        if not self.service.settings.configured:
            QMessageBox.information(self.window, "Флешка КонсультантПлюс", "Сначала заполните настройки.")
            return
        self.start_flash_wait(manual=True)

    def start_flash_wait(self, manual: bool = False) -> None:
        if manual:
            self._active_pending_id = None
        self._flash_manual_mode = manual
        drives = list_removable_drives()
        if drives:
            self._scan_drives_async(drives)
            return
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Флешка КонсультантПлюс")
        box.setText("Подключите флешку с КонсультантПлюс к компьютеру.")
        box.setInformativeText(
            "Приложение автоматически обнаружит съёмный диск и начнёт поиск нормативного акта. "
            "Если флешка уже подключена, но не определяется как съёмный диск, выберите файл вручную."
        )
        wait_btn = box.addButton("Ожидать флешку", QMessageBox.ButtonRole.AcceptRole)
        manual_btn = box.addButton("Выбрать файл вручную…", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked == manual_btn:
            self.import_manual_file()
            return
        if clicked != wait_btn:
            self._flash_manual_mode = False
            return
        if not self.flash_timer.isActive():
            self.flash_timer.start()
        self.window.set_status(
            "Ожидание флешки КонсультантПлюс: подключите съёмный диск. "
            "Поиск начнётся автоматически."
        )
        self.tray.showMessage(
            APP_NAME,
            "Подключите флешку КонсультантПлюс — приложение начнёт поиск документа автоматически.",
        )

    def _flash_poll(self) -> None:
        drives = list_removable_drives()
        if drives:
            self.flash_timer.stop()
            self._scan_drives_async(drives)

    def _scan_drives_async(self, drives: list[str]) -> None:
        if self._flash_thread is not None:
            return
        self.window.set_status(
            "Сканирование флешки: " + ", ".join(drives) + " — поиск нормативных документов…"
        )
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        thread = FlashScanThread(drives, self)
        self._flash_thread = thread
        thread.done.connect(self._on_flash_scan_done)
        thread.finished.connect(self._clear_flash_thread)
        thread.start()

    def _clear_flash_thread(self) -> None:
        self._flash_thread = None

    def _on_flash_scan_done(self, candidates: list) -> None:
        QApplication.restoreOverrideCursor()
        if candidates:
            dialog = FlashCandidatesDialog(candidates, self.window)
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected:
                cand = dialog.selected
                self._confirm_and_apply(
                    Path(cand.path),
                    cand.meta,
                    preview=cand.preview,
                )
            return
        self.window.set_status("На флешке не найдено подходящих документов.")
        answer = QMessageBox.question(
            self.window,
            "Флешка КонсультантПлюс",
            "На съёмном диске не найдено документов по производственному контролю "
            "(поддерживаются PDF, DOCX, DOC, RTF, TXT, HTML, ODT).\n\n"
            "Выбрать файл вручную?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.import_manual_file(
                pending_id=self._active_pending_id,
                mention_title="",
            )

    def import_manual_file(self, pending_id: int | None = None, mention_title: str = "") -> None:
        if pending_id is None:
            pending_id = self._active_pending_id
        start_dir = ""
        drives = list_removable_drives()
        if drives:
            start_dir = drives[0]
        else:
            start_dir = str(Path.home())
        path_str, _ = QFileDialog.getOpenFileName(
            self.window,
            "Выберите файл нормативного акта с флешки КонсультантПлюс",
            start_dir,
            "Документы (*.pdf *.docx *.doc *.rtf *.txt *.html *.htm *.odt);;Все файлы (*.*)",
        )
        if not path_str:
            return
        path = Path(path_str)
        text = extract_text(path)
        meta = parse_act_metadata(path, text)
        meta["preview"] = text[:4000]
        self._confirm_and_apply(
            path,
            meta,
            pending_id=pending_id,
            mention_title=mention_title,
        )

    def _confirm_and_apply(
        self,
        path: Path,
        meta: dict,
        *,
        pending_id: int | None = None,
        mention_title: str = "",
        preview: str = "",
    ) -> None:
        meta = dict(meta)
        if pending_id is None:
            pending_id = self._active_pending_id
        if preview and not meta.get("preview"):
            meta["preview"] = preview
        dialog = ActConfirmDialog(
            path, meta, mention_title=mention_title, parent=self.window
        )
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_meta:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = self.service.apply_imported_act(
                path, dialog.result_meta, pending_id=pending_id
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self.window, "Перенос НПА", f"Не удалось применить акт: {exc}")
            self.window.set_status(f"Ошибка применения НПА: {exc}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        if pending_id is not None and pending_id == self._active_pending_id:
            self._active_pending_id = None
        self.window.refresh_status()
        eff = result.get("effective_from", "")
        msg = (
            "Нормативный акт сохранён в папке журнала.\n\n"
            f"Файл: {result.get('file_path')}\n"
            f"Дата вступления в силу: {eff}\n"
            f"Программа: {result.get('program_path')}\n"
            f"Журнал: {', '.join(result.get('journal_paths', []))}"
        )
        if result.get("patch_applied"):
            msg += "\n\nПрименён патч правил контроля из файла rules_patch.json."
        QMessageBox.information(self.window, "НПА применён", msg)
        self.window.set_status(
            "НПА применён: обновлены лист нормативных актов, программа и журнал."
        )
        self.tray.showMessage(APP_NAME, "Нормативный акт применён, документы обновлены.")
        if not self.service.await_flash_changes():
            self.flash_timer.stop()
            self._flash_manual_mode = False

    # -------------------------------------------------------------------- quit
    def quit_app(self) -> None:
        self.allow_close = True
        self.flash_timer.stop()
        self.scheduler_timer.stop()
        self.tray.hide()
        self.window.close()
        self.app.quit()


def run(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--selftest" in argv:
        from .selftest import run_selftest

        return run_selftest()
    start_minimized = "--minimized" in argv
    os.environ.setdefault(
        "QT_QPA_FONTDIR",
        str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"),
    )
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    from .ui import STYLE

    app.setStyleSheet(STYLE)

    instance = SingleInstance()
    if not instance.is_primary:
        instance.notify_primary()
        return 0

    service = AppService()
    controller = AppController(app, service, start_minimized=start_minimized)

    def on_message() -> None:
        controller.show_window()

    instance.messageReceived.connect(on_message)

    def on_quit() -> None:
        try:
            service.db.close()
        except Exception:
            pass

    app.aboutToQuit.connect(on_quit)
    return app.exec()
