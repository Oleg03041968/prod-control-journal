from __future__ import annotations

import ctypes
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

try:
    import pythoncom
    import win32com.client
    import win32print
except ImportError:  # pragma: no cover
    pythoncom = None  # type: ignore
    win32com = None  # type: ignore
    win32print = None  # type: ignore


class PrintError(RuntimeError):
    pass


PAPER_NAMES = {
    1: "Letter",
    5: "Legal",
    8: "A3",
    9: "A4",
    11: "A5",
}


@dataclass
class PrinterPageSetup:
    """Параметры страницы по умолчанию из DEVMODE принтера."""

    paper_size: int | None = None
    orientation: int | None = None  # 1 — портрет, 2 — альбомная
    paper_name: str = ""


@dataclass
class JournalPageCounts:
    """Количество печатных страниц листов журнала."""

    title: int = 0
    acts: int = 0
    journal: int = 0


def get_printer_page_setup(printer_name: str = "") -> PrinterPageSetup | None:
    """Читает формат бумаги и ориентацию из настроек принтера (DEVMODE)."""
    if not sys.platform.startswith("win"):
        return None
    name = printer_name or default_printer()
    if not name:
        return None
    try:
        from ctypes import wintypes

        winspool = ctypes.WinDLL("winspool.drv", use_last_error=True)
        winspool.OpenPrinterW.argtypes = [
            wintypes.LPCWSTR,
            ctypes.POINTER(wintypes.HANDLE),
            ctypes.c_void_p,
        ]
        winspool.OpenPrinterW.restype = wintypes.BOOL
        winspool.ClosePrinter.argtypes = [wintypes.HANDLE]
        winspool.ClosePrinter.restype = wintypes.BOOL
        winspool.DocumentPropertiesW.argtypes = [
            wintypes.HWND,
            wintypes.HANDLE,
            wintypes.LPCWSTR,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        winspool.DocumentPropertiesW.restype = wintypes.LONG

        handle = wintypes.HANDLE()
        if not winspool.OpenPrinterW(name, ctypes.byref(handle), None):
            return None
        try:
            size = int(winspool.DocumentPropertiesW(None, handle, name, None, None, 0))
            if size <= 0:
                return None
            buf = ctypes.create_string_buffer(size)
            if winspool.DocumentPropertiesW(None, handle, name, ctypes.byref(buf), None, 2) != 1:
                return None
            # DEVMODEW: dmDeviceName[32] (64 байта), затем dmSpecVersion, dmDriverVersion,
            # dmSize, dmDriverExtra, dmFields; dmOrientation и dmPaperSize — по смещениям 76 и 78.
            fields = int.from_bytes(buf.raw[72:76], "little")
            orientation = int.from_bytes(buf.raw[76:78], "little", signed=True)
            paper_size = int.from_bytes(buf.raw[78:80], "little", signed=True)
            # DM_ORIENTATION = 0x1, DM_PAPERSIZE = 0x2
            if not (fields & 0x2):
                paper_size = 0
            if not (fields & 0x1):
                orientation = 0
            return PrinterPageSetup(
                paper_size=paper_size if 1 <= paper_size <= 118 else None,
                orientation=orientation if orientation in (1, 2) else None,
                paper_name=PAPER_NAMES.get(paper_size, ""),
            )
        finally:
            winspool.ClosePrinter(handle)
    except Exception:
        return None


def list_printers() -> list[str]:
    if win32print is None:
        return []
    try:
        printers = win32print.EnumPrinters(
            win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS,
            None,
            2,
        )
        names = [p.get("pPrinterName", "") for p in printers if p.get("pPrinterName")]
        return sorted(set(names), key=str.lower)
    except Exception:
        return []


def default_printer() -> str:
    if win32print is None:
        return ""
    try:
        return win32print.GetDefaultPrinter()
    except Exception:
        return ""


def printer_port(printer_name: str) -> str:
    if win32print is None or not printer_name:
        return ""
    try:
        handle = win32print.OpenPrinter(printer_name)
        try:
            info = win32print.GetPrinter(handle, 2)
            return str(info.get("pPortName", ""))
        finally:
            win32print.ClosePrinter(handle)
    except Exception:
        return ""


def printer_com_string(printer_name: str) -> str:
    if not printer_name:
        return ""
    port = printer_port(printer_name)
    if port:
        return f"{printer_name} on {port}"
    return printer_name


def open_printer_preferences(printer_name: str) -> None:
    """Открывает системный диалог настройки выбранного принтера."""
    if not printer_name:
        return
    subprocess.Popen(
        ["rundll32", "printui.dll,PrintUIEntry", "/p", "/n", printer_name],
        close_fds=True,
    )


def _set_office_printer(app: Any, printer_name: str) -> None:
    if not printer_name:
        return
    com_name = printer_com_string(printer_name)
    try:
        app.ActivePrinter = com_name
    except Exception:
        try:
            app.ActivePrinter = printer_name
        except Exception:
            # Если не удалось выбрать принтер, печать пойдёт на принтер по умолчанию.
            pass


def _prepare_aux_worksheet(ws: Any, printer_name: str) -> None:
    """Согласует формат бумаги вспомогательного листа (титул, нормативная база)."""
    setup = get_printer_page_setup(printer_name)
    if setup and setup.paper_size:
        try:
            ws.PageSetup.PaperSize = int(setup.paper_size)
        except Exception:
            pass


def _prepare_journal_worksheet(ws: Any, printer_name: str) -> None:
    """Готовит лист журнала к печати: бумага принтера, область и повтор шапки."""
    _prepare_aux_worksheet(ws, printer_name)
    try:
        # Повторяем строки 1–2 (название журнала и заголовки колонок) на каждой странице
        ws.PageSetup.PrintTitleRows = "$1:$2"
    except Exception:
        pass
    try:
        last_row = int(ws.Cells(ws.Rows.Count, 1).End(-4162).Row)  # xlUp
        if last_row < 3:
            last_row = 3
        ws.PageSetup.PrintArea = f"$A$1:$H${last_row}"
    except Exception:
        pass
    try:
        ws.PageSetup.Orientation = 2  # альбомная
        ws.PageSetup.Zoom = False
        ws.PageSetup.FitToPagesWide = 1
        ws.PageSetup.FitToPagesTall = False
    except Exception:
        pass


def excel_journal_page_counts(
    path: Path | str, printer_name: str = ""
) -> JournalPageCounts:
    """Определяет число страниц титульного листа, нормативной базы и журнала."""
    if win32com is None or pythoncom is None:
        raise PrintError("Не удалось подключиться к Microsoft Excel.")
    pythoncom.CoInitialize()
    app = None
    wb = None
    try:
        app = win32com.client.DispatchEx("Excel.Application")
        app.Visible = False
        app.DisplayAlerts = False
        _set_office_printer(app, printer_name)
        wb = app.Workbooks.Open(str(Path(path).resolve()), ReadOnly=True)
        ws_title = wb.Worksheets("Титульный лист")
        ws_acts = wb.Worksheets("Нормативные акты")
        ws_journal = wb.Worksheets("Журнал")
        _prepare_aux_worksheet(ws_title, printer_name)
        _prepare_aux_worksheet(ws_acts, printer_name)
        _prepare_journal_worksheet(ws_journal, printer_name)
        return JournalPageCounts(
            title=int(ws_title.PageSetup.Pages.Count),
            acts=int(ws_acts.PageSetup.Pages.Count),
            journal=int(ws_journal.PageSetup.Pages.Count),
        )
    except PrintError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PrintError(
            "Не удалось определить количество страниц журнала. "
            f"Техническая причина: {exc}"
        ) from exc
    finally:
        if wb is not None:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()


def excel_page_count(
    path: Path | str, worksheet_name: str = "Журнал", printer_name: str = ""
) -> int:
    if win32com is None or pythoncom is None:
        raise PrintError("Не удалось подключиться к Microsoft Excel.")
    pythoncom.CoInitialize()
    app = None
    wb = None
    try:
        app = win32com.client.DispatchEx("Excel.Application")
        app.Visible = False
        app.DisplayAlerts = False
        _set_office_printer(app, printer_name)
        wb = app.Workbooks.Open(str(Path(path).resolve()), ReadOnly=True)
        ws = wb.Worksheets(worksheet_name)
        _prepare_journal_worksheet(ws, printer_name)
        pages = ws.PageSetup.Pages
        return int(pages.Count)
    except Exception as exc:  # noqa: BLE001
        raise PrintError(
            "Не удалось определить количество страниц журнала. "
            "Проверьте, что установлен Microsoft Excel и файл не повреждён. "
            f"Техническая причина: {exc}"
        ) from exc
    finally:
        if wb is not None:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()


def print_excel(
    path: Path | str,
    printer_name: str = "",
    page_from: int | None = None,
    page_to: int | None = None,
    *,
    preview: bool = False,
    worksheet_name: str = "Журнал",
    include_title: bool = False,
    include_acts: bool = False,
) -> None:
    if win32com is None or pythoncom is None:
        raise PrintError("Для печати журнала требуется установленный Microsoft Excel.")
    pythoncom.CoInitialize()
    app = None
    wb = None
    try:
        app = win32com.client.DispatchEx("Excel.Application")
        app.DisplayAlerts = False
        app.Visible = bool(preview)
        _set_office_printer(app, printer_name)
        wb = app.Workbooks.Open(str(Path(path).resolve()), ReadOnly=True)
        ws = wb.Worksheets(worksheet_name)
        _prepare_journal_worksheet(ws, printer_name)
        if preview:
            app.Visible = True
            ws.Activate()
            ws.PrintPreview()
            return
        if page_from is not None and page_to is not None:
            total = int(ws.PageSetup.Pages.Count)
            if not (1 <= page_from <= page_to <= total):
                raise PrintError(
                    f"Недопустимый диапазон листов: с {page_from} по {page_to}. "
                    f"Всего листов: {total}."
                )
        # Титульный лист и нормативная база печатаются перед выбранным диапазоном журнала
        if include_title:
            ws_title = wb.Worksheets("Титульный лист")
            _prepare_aux_worksheet(ws_title, printer_name)
            ws_title.PrintOut(Copies=1, Preview=False)
        if include_acts:
            ws_acts = wb.Worksheets("Нормативные акты")
            _prepare_aux_worksheet(ws_acts, printer_name)
            ws_acts.PrintOut(Copies=1, Preview=False)
        if page_from is not None and page_to is not None:
            ws.PrintOut(From=int(page_from), To=int(page_to), Copies=1, Preview=False)
        else:
            ws.PrintOut(Copies=1, Preview=False)
    except PrintError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PrintError(
            "Не удалось напечатать журнал через Microsoft Excel. "
            f"Техническая причина: {exc}"
        ) from exc
    finally:
        if wb is not None:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()


def export_journal_pdf(
    path: Path | str,
    pdf_path: Path | str,
    printer_name: str = "",
    worksheet_name: str = "Журнал",
    *,
    include_title: bool = False,
    include_acts: bool = False,
    page_from: int | None = None,
    page_to: int | None = None,
) -> Path:
    """Экспортирует выбранный состав журнала в PDF с параметрами печати.

    При include_title / include_acts перед таблицей журнала добавляются титульный
    лист и лист «Нормативные акты». page_from/page_to задают диапазон страниц
    таблицы журнала (нумерация с 1).
    """
    if win32com is None or pythoncom is None:
        raise PrintError("Для предварительного просмотра требуется установленный Microsoft Excel.")
    target = Path(pdf_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if target.exists():
            target.unlink()
    except OSError:
        pass

    tmpdir = Path(tempfile.mkdtemp(prefix="pk_export_"))
    parts: dict[str, Path] = {
        "title": tmpdir / "title.pdf",
        "acts": tmpdir / "acts.pdf",
        "journal": tmpdir / "journal.pdf",
    }
    pythoncom.CoInitialize()
    app = None
    wb = None
    try:
        try:
            app = win32com.client.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            _set_office_printer(app, printer_name)
            wb = app.Workbooks.Open(str(Path(path).resolve()), ReadOnly=True)

            if include_title:
                ws_title = wb.Worksheets("Титульный лист")
                _prepare_aux_worksheet(ws_title, printer_name)
                ws_title.ExportAsFixedFormat(0, str(parts["title"].resolve()))
            if include_acts:
                ws_acts = wb.Worksheets("Нормативные акты")
                _prepare_aux_worksheet(ws_acts, printer_name)
                ws_acts.ExportAsFixedFormat(0, str(parts["acts"].resolve()))

            ws = wb.Worksheets(worksheet_name)
            _prepare_journal_worksheet(ws, printer_name)
            ws.ExportAsFixedFormat(0, str(parts["journal"].resolve()))
        except PrintError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise PrintError(
                "Не удалось сформировать страницы журнала для предварительного просмотра. "
                f"Техническая причина: {exc}"
            ) from exc
        finally:
            if wb is not None:
                try:
                    wb.Close(SaveChanges=False)
                except Exception:
                    pass
            if app is not None:
                try:
                    app.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

        try:
            from pypdf import PdfReader, PdfWriter
        except ImportError as exc:  # pragma: no cover
            raise PrintError("Для объединения страниц предпросмотра требуется модуль pypdf.") from exc

        writer = PdfWriter()

        def _append_all(source: Path) -> None:
            if not source.exists():
                raise PrintError("Excel не сформировал часть страниц предварительного просмотра.")
            for pdf_page in PdfReader(str(source)).pages:
                writer.add_page(pdf_page)

        if include_title:
            _append_all(parts["title"])
        if include_acts:
            _append_all(parts["acts"])

        journal_reader = PdfReader(str(parts["journal"]))
        total = len(journal_reader.pages)
        start = 1 if page_from is None else int(page_from)
        end = total if page_to is None else int(page_to)
        if start < 1 or end > total or start > end:
            raise PrintError(
                f"Недопустимый диапазон листов журнала: с {start} по {end}. "
                f"Всего листов журнала: {total}."
            )
        for pdf_page in journal_reader.pages[start - 1:end]:
            writer.add_page(pdf_page)

        with target.open("wb") as fh:
            writer.write(fh)
        if not target.exists():
            raise PrintError("Excel не сформировал PDF для предварительного просмотра.")
        return target
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def find_journal_row_for_date(path: Path | str, start_date: date) -> int | None:
    """Находит первую строку листа «Журнал» с плановой датой не ранее start_date."""
    from openpyxl import load_workbook

    wb = load_workbook(str(path), read_only=True, data_only=True)
    try:
        if "Журнал" not in wb.sheetnames:
            return None
        ws = wb["Журнал"]
        # В read_only-режиме обходим строки потоково (обращение к ws.cell по одной
        # строке слишком медленное на больших журналах).
        for row_idx, row_values in enumerate(
            ws.iter_rows(min_row=3, min_col=1, max_col=1, values_only=True), start=3
        ):
            value = row_values[0] if row_values else None
            if value is None:
                continue
            dates = re.findall(r"\d{2}\.\d{2}\.\d{4}", str(value))
            if not dates:
                continue
            try:
                planned = datetime.strptime(dates[-1], "%d.%m.%Y").date()
            except ValueError:
                continue
            if planned >= start_date:
                return row_idx
        return None
    finally:
        wb.close()


def journal_page_for_row(
    path: Path | str,
    row_number: int,
    printer_name: str = "",
    worksheet_name: str = "Журнал",
) -> int:
    """Определяет номер печатной страницы, на которой начинается строка Excel."""
    if win32com is None or pythoncom is None:
        raise PrintError("Для определения страницы требуется установленный Microsoft Excel.")
    pythoncom.CoInitialize()
    app = None
    wb = None
    try:
        app = win32com.client.DispatchEx("Excel.Application")
        app.Visible = False
        app.DisplayAlerts = False
        _set_office_printer(app, printer_name)
        wb = app.Workbooks.Open(str(Path(path).resolve()), ReadOnly=True)
        ws = wb.Worksheets(worksheet_name)
        _prepare_journal_worksheet(ws, printer_name)
        _ = ws.PageSetup.Pages.Count  # принудительно рассчитываем разбиение на страницы
        breaks = ws.HPageBreaks
        page = 1
        for i in range(1, int(breaks.Count) + 1):
            break_row = int(breaks.Item(i).Location.Row)
            if break_row <= row_number:
                page += 1
            else:
                break
        return page
    except PrintError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PrintError(
            "Не удалось определить номер страницы журнала. "
            f"Техническая причина: {exc}"
        ) from exc
    finally:
        if wb is not None:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()


def journal_start_page_for_date(
    path: Path | str,
    start_date: date,
    printer_name: str = "",
) -> int | None:
    """Возвращает номер страницы, с которой начинаются строки с даты start_date."""
    row = find_journal_row_for_date(path, start_date)
    if row is None:
        return None
    return journal_page_for_row(path, row, printer_name=printer_name)


def word_page_count(path: Path | str) -> int:
    if win32com is None or pythoncom is None:
        raise PrintError("Не удалось подключиться к Microsoft Word.")
    pythoncom.CoInitialize()
    app = None
    doc = None
    try:
        app = win32com.client.DispatchEx("Word.Application")
        app.Visible = False
        app.DisplayAlerts = 0
        doc = app.Documents.Open(str(Path(path).resolve()), ReadOnly=True)
        return int(doc.ComputeStatistics(2))  # wdStatisticPages
    except Exception as exc:  # noqa: BLE001
        raise PrintError(
            "Не удалось определить количество страниц программы. "
            f"Техническая причина: {exc}"
        ) from exc
    finally:
        if doc is not None:
            try:
                doc.Close(SaveChanges=False)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()


def print_word(
    path: Path | str,
    printer_name: str = "",
    page_from: int | None = None,
    page_to: int | None = None,
    *,
    preview: bool = False,
) -> None:
    if win32com is None or pythoncom is None:
        raise PrintError("Для печати программы требуется установленный Microsoft Word.")
    pythoncom.CoInitialize()
    app = None
    doc = None
    try:
        app = win32com.client.DispatchEx("Word.Application")
        app.DisplayAlerts = 0
        app.Visible = bool(preview)
        _set_office_printer(app, printer_name)
        doc = app.Documents.Open(str(Path(path).resolve()), ReadOnly=True)
        if preview:
            app.Visible = True
            doc.PrintPreview()
            return
        if page_from is not None and page_to is not None:
            total = int(doc.ComputeStatistics(2))
            if not (1 <= page_from <= page_to <= total):
                raise PrintError(
                    f"Недопустимый диапазон листов: с {page_from} по {page_to}. "
                    f"Всего листов: {total}."
                )
            doc.PrintOut(Background=False, Range=3, From=str(page_from), To=str(page_to))
        else:
            doc.PrintOut(Background=False)
    except PrintError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PrintError(
            "Не удалось напечатать программу через Microsoft Word. "
            f"Техническая причина: {exc}"
        ) from exc
    finally:
        if doc is not None:
            try:
                doc.Close(SaveChanges=False)
            except Exception:
                pass
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        pythoncom.CoUninitialize()
