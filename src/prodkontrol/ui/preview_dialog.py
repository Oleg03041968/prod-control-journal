from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, QTimer, Qt
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ..printing import PrintError, export_journal_pdf


class JournalPreviewDialog(QDialog):
    """Постраничный предпросмотр журнала в том виде, как он выводится на печать."""

    def __init__(
        self,
        journal_path: Path | str,
        printer_name: str = "",
        initial_page: int = 1,
        parent=None,
        *,
        include_title: bool = False,
        include_acts: bool = False,
        page_from: int | None = None,
        page_to: int | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Предварительный просмотр журнала")
        self.resize(1220, 860)
        self._tmpdir = tempfile.mkdtemp(prefix="pk_preview_")
        self._pdf_path = Path(self._tmpdir) / "journal_preview.pdf"
        self._syncing = False
        self._initial_page = max(1, int(initial_page or 1))
        self._cleaned = False

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            export_journal_pdf(
                journal_path,
                self._pdf_path,
                printer_name,
                include_title=include_title,
                include_acts=include_acts,
                page_from=page_from,
                page_to=page_to,
            )
        except Exception:
            shutil.rmtree(self._tmpdir, ignore_errors=True)
            raise
        finally:
            QApplication.restoreOverrideCursor()

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        top = QHBoxLayout()
        self.info_label = QLabel(
            "Формирование страниц журнала в том виде, как они будут выведены на печать…"
        )
        self.info_label.setObjectName("hint")
        self.info_label.setWordWrap(True)
        top.addWidget(self.info_label, 1)
        root.addLayout(top)

        self.view = QPdfView(self)
        self.view.setPageMode(QPdfView.PageMode.MultiPage)
        self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.view.setPageSpacing(12)
        root.addWidget(self.view, 1)

        controls = QHBoxLayout()
        self.prev_btn = QPushButton("← Назад")
        self.next_btn = QPushButton("Вперёд →")
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setValue(1)
        self.page_count_label = QLabel("из 1")
        self.zoom_out_btn = QPushButton("−")
        self.zoom_in_btn = QPushButton("+")
        self.fit_btn = QPushButton("По ширине")
        close_btn = QPushButton("Закрыть")
        close_btn.setObjectName("primary")
        controls.addWidget(self.prev_btn)
        controls.addWidget(self.next_btn)
        controls.addSpacing(12)
        controls.addWidget(QLabel("Страница:"))
        controls.addWidget(self.page_spin)
        controls.addWidget(self.page_count_label)
        controls.addStretch(1)
        controls.addWidget(self.zoom_out_btn)
        controls.addWidget(self.zoom_in_btn)
        controls.addWidget(self.fit_btn)
        controls.addSpacing(12)
        controls.addWidget(close_btn)
        root.addLayout(controls)

        self.doc = QPdfDocument(self)
        self.view.setDocument(self.doc)

        self.prev_btn.clicked.connect(self._prev_page)
        self.next_btn.clicked.connect(self._next_page)
        self.page_spin.valueChanged.connect(self._spin_changed)
        self.zoom_out_btn.clicked.connect(lambda: self._zoom(0.85))
        self.zoom_in_btn.clicked.connect(lambda: self._zoom(1.18))
        self.fit_btn.clicked.connect(self._fit_width)
        close_btn.clicked.connect(self.accept)
        self.doc.statusChanged.connect(self._on_status_changed)
        self.view.pageNavigator().currentPageChanged.connect(self._on_current_page_changed)

        self.doc.load(str(self._pdf_path))
        self._on_status_changed()

    # --------------------------------------------------------------- document
    def _on_status_changed(self, *args) -> None:  # noqa: D401
        status = self.doc.status()
        if status == QPdfDocument.Status.Ready:
            pages = int(self.doc.pageCount())
            if pages <= 0:
                return
            self.page_spin.blockSignals(True)
            self.page_spin.setRange(1, pages)
            self._initial_page = min(max(1, self._initial_page), pages)
            self.page_spin.setValue(self._initial_page)
            self.page_spin.blockSignals(False)
            self.page_count_label.setText(f"из {pages}")
            self.info_label.setText(
                f"Показаны страницы к печати: с 1 по {pages}. "
                "Вид страниц соответствует печатной форме."
            )
            QTimer.singleShot(80, lambda: self._jump(self._initial_page - 1))
        elif status == QPdfDocument.Status.Error:
            self.info_label.setText(
                "Не удалось открыть сформированные страницы журнала для просмотра."
            )

    def _on_current_page_changed(self, page: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        self.page_spin.setValue(int(page) + 1)
        self._syncing = False
        self._update_buttons()

    def _update_buttons(self) -> None:
        page = self.view.pageNavigator().currentPage()
        pages = int(self.doc.pageCount())
        self.prev_btn.setEnabled(page > 0)
        self.next_btn.setEnabled(page < pages - 1)

    def _jump(self, page: int) -> None:
        pages = int(self.doc.pageCount())
        if pages <= 0:
            return
        page = min(max(0, page), pages - 1)
        nav = self.view.pageNavigator()
        try:
            nav.jump(page, QPointF(0, 0), nav.currentZoom())
        except Exception:
            pass
        self._update_buttons()

    def _spin_changed(self, value: int) -> None:
        if self._syncing:
            return
        self._jump(value - 1)

    def _prev_page(self) -> None:
        self._jump(self.view.pageNavigator().currentPage() - 1)

    def _next_page(self) -> None:
        self._jump(self.view.pageNavigator().currentPage() + 1)

    def _zoom(self, factor: float) -> None:
        nav = self.view.pageNavigator()
        zoom = max(0.2, min(5.0, float(nav.currentZoom()) * factor))
        self.view.setZoomMode(QPdfView.ZoomMode.Custom)
        try:
            self.view.setZoomFactor(zoom)
        except Exception:
            nav.jump(nav.currentPage(), QPointF(0, 0), zoom)

    def _fit_width(self) -> None:
        self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)

    # ---------------------------------------------------------------- cleanup
    def _cleanup(self) -> None:
        if self._cleaned:
            return
        self._cleaned = True
        try:
            self.view.setDocument(None)
        except Exception:
            pass
        try:
            self.doc.close()
        except Exception:
            pass
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def done(self, result: int) -> None:  # noqa: D401
        self._cleanup()
        super().done(result)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._cleanup()
        super().closeEvent(event)
