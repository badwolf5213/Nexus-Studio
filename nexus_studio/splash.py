# SPDX-License-Identifier: GPL-2.0-or-later
"""The splash screen: the logo, the version, what Nexus is loading right now, and a progress bar."""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QSplashScreen, QWidget

SIZE = (1050, 420)
_MARGIN = 48
_BACK, _RULE, _TRACK = QColor("#090c16"), QColor("#24324a"), QColor("#182238")
_TEXT, _MUTED, _PERCENT = QColor("#e4eef3"), QColor("#a9bdc8"), QColor("#38c5b3")
_BAR = ((0.0, "#7a35c8"), (0.5, "#2f5fd0"), (1.0, "#38c5b3"))  # purple to turquoise, like the title bar


def _font(pixels: int, bold: bool = False) -> QFont:
    font = QFont("Segoe UI")
    font.setPixelSize(pixels)
    font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return font


def background(logo: QPixmap, version: str) -> QPixmap:
    """Everything that stays the same while Nexus starts."""
    picture = QPixmap(*SIZE)
    picture.fill(_BACK)
    fitted = logo.scaled(640, 216, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter = QPainter(picture)
    painter.drawPixmap((SIZE[0] - fitted.width()) // 2, 18, fitted)
    painter.setFont(_font(17))
    painter.setPen(_MUTED)
    painter.drawText(QRect(0, 238, SIZE[0], 26), Qt.AlignmentFlag.AlignCenter, f"Version {version}")
    painter.fillRect(_MARGIN, 276, SIZE[0] - 2 * _MARGIN, 1, _RULE)
    painter.end()
    return picture


class StartupSplash(QSplashScreen):
    def __init__(self, logo: QPixmap, version: str):
        super().__init__(background(logo, version))  # not always on top, or it would hide warnings
        self.headline, self.activity, self.done = "Starting Nexus Studio", "Getting ready", 0.0

    def stay_over(self, window: QWidget):
        """Stay in front of the main window for the last seconds, but not in front of its messages."""
        if self.windowHandle() is not None and window.windowHandle() is not None:
            self.windowHandle().setTransientParent(window.windowHandle())
        self.raise_()

    def step(self, activity: str, done: float, headline: str | None = None):
        """Show what is being loaded, and how much is finished from 0 to 1. The bar never goes back."""
        self.activity, self.done = activity, min(1.0, max(self.done, done))
        self.headline = headline or self.headline
        if self.isVisible():
            # Not QSplashScreen.repaint: that also handles clicks and timers, while the window is only half made.
            QWidget.repaint(self)

    def drawContents(self, painter: QPainter):  # noqa: N802
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        left, width = _MARGIN, SIZE[0] - 2 * _MARGIN
        start = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.setFont(_font(23, True))
        painter.setPen(_TEXT)
        painter.drawText(QRect(left, 288, width, 32), start, self.headline)
        painter.setFont(_font(16))
        painter.setPen(_MUTED)
        text = QFontMetrics(painter.font()).elidedText(self.activity, Qt.TextElideMode.ElideRight, width)
        painter.drawText(QRect(left, 324, width, 24), start, text)
        bar = QRectF(left, 368, width - 64, 8)
        colors = QLinearGradient(bar.topLeft(), bar.topRight())
        for place, color in _BAR:
            colors.setColorAt(place, QColor(color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_TRACK)
        painter.drawRoundedRect(bar, 4, 4)
        if self.done > 0.0:
            painter.setBrush(colors)
            painter.drawRoundedRect(QRectF(bar.x(), bar.y(), max(8.0, bar.width() * self.done), 8), 4, 4)
        painter.setPen(_PERCENT)
        painter.drawText(QRect(SIZE[0] - _MARGIN - 56, 359, 56, 26),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{round(100 * self.done)}%")
