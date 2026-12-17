from __future__ import annotations

import ctypes
import subprocess
import sys
from dataclasses import dataclass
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


def _prepare_journal_worksheet(ws: Any, printer_name: str) -> None:
    """Готовит лист журнала к печати: бумага принтера, область и повтор шапки."""
    setup = get_printer_page_setup(printer_name)
    if setup and setup.paper_size:
        try:
            ws.PageSetup.PaperSize = int(setup.paper_size)
        except Exception:
            pass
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
