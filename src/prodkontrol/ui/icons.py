from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPen, QPixmap


def make_app_icon(size: int = 128) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    # Фон
    painter.setBrush(QBrush(QColor("#1f5fa8")))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(4, 4, size - 8, size - 8), size * 0.18, size * 0.18)
    # Лист журнала
    sheet = QRectF(size * 0.27, size * 0.18, size * 0.46, size * 0.64)
    painter.setBrush(QBrush(QColor("#ffffff")))
    painter.setPen(QPen(QColor("#d7e3f4"), size * 0.012))
    painter.drawRoundedRect(sheet, size * 0.04, size * 0.04)
    # Строки
    painter.setPen(QPen(QColor("#1f5fa8"), size * 0.035, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for i in range(4):
        y = size * (0.32 + i * 0.1)
        painter.drawLine(int(size * 0.35), int(y), int(size * 0.65), int(y))
    # Галочка
    painter.setPen(QPen(QColor("#2e9e5b"), size * 0.06, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawLine(int(size * 0.46), int(size * 0.64), int(size * 0.56), int(size * 0.74))
    painter.drawLine(int(size * 0.56), int(size * 0.74), int(size * 0.76), int(size * 0.52))
    painter.end()
    return QIcon(pixmap)


def make_tray_icon(size: int = 64) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QBrush(QColor("#1f5fa8")))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), size * 0.2, size * 0.2)
    painter.setPen(QPen(QColor("#ffffff"), max(1, int(size * 0.07))))
    font = QFont("Segoe UI", int(size * 0.38), QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "ПК")
    painter.end()
    return QIcon(pixmap)
