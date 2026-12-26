"""Componentes reutilizables."""
import cv2
import numpy as np
from PySide6.QtCore import QRect, Qt, QThread, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QHeaderView, QLabel, QSizePolicy, QStyle, QStyleOptionButton, QWidget


def bgr_to_pixmap(img: np.ndarray) -> QPixmap:
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    return QPixmap.fromImage(QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy())


class ImageLabel(QLabel):
    """Muestra un pixmap escalado al espacio disponible, conservando la proporción."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pix = None
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.setMinimumSize(80, 80)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)

    def set_image(self, img):
        self._pix = None if img is None else bgr_to_pixmap(img)
        self._rescale()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._rescale()

    def _rescale(self):
        if self._pix is None:
            self.clear()
        else:
            dpr = self.devicePixelRatioF()
            pm = self._pix.scaled(self.size() * dpr, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(dpr)
            self.setPixmap(pm)


class BarsWidget(QWidget):
    """Una barra por grado (A, B, C) con el número de vainas y su porcentaje; se dibuja con los colores del tema."""
    COLORS = {"A": "#639922", "B": "#EF9F27", "C": "#E24B4A"}

    def __init__(self):
        super().__init__()
        self.counts = {"A": 0, "B": 0, "C": 0}
        self.ranges = {"A": "", "B": "", "C": ""}
        self.empty_text = ""
        self.setMinimumHeight(150)

    def set_data(self, counts, ranges, empty_text=""):
        self.counts, self.ranges, self.empty_text = dict(counts), dict(ranges), empty_text
        self.update()

    def paintEvent(self, _e):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QFont, QPainter, QPen
        from .style import T
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        total = sum(self.counts.values())
        base = QFont(self.font())
        if not total:
            p.setPen(QColor(T["muted"]))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter | Qt.TextWordWrap, self.empty_text)
            return
        top, bottom = 30, 44
        ih = max(h - top - bottom, 20)
        y0 = top + ih
        bw = min(110, w / 5)
        gap = (w - 3 * bw) / 4
        ymax = max(self.counts.values())
        p.setPen(QPen(QColor(T["border2"]), 1))
        p.drawLine(16, y0, w - 16, y0)
        for i, g in enumerate("ABC"):
            x = gap + i * (bw + gap)
            n = self.counts[g]
            bh = n / ymax * ih
            if n:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(self.COLORS[g]))
                p.drawRoundedRect(QRectF(x, y0 - bh, bw, bh), 4, 4)
            f = QFont(base)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(T["ink"]))
            pct = round(100 * n / total)
            p.drawText(QRectF(x - 20, y0 - bh - 24, bw + 40, 20), Qt.AlignCenter, f"{n}  ({pct} %)")
            p.drawText(QRectF(x - 20, y0 + 4, bw + 40, 20), Qt.AlignCenter, f"Grado {g}")
            f2 = QFont(base)
            f2.setPointSizeF(max(base.pointSizeF() - 1.5, 7))
            p.setFont(f2)
            p.setPen(QColor(T["muted"]))
            p.drawText(QRectF(x - 20, y0 + 22, bw + 40, 18), Qt.AlignCenter, self.ranges[g])


class CheckHeader(QHeaderView):
    """Encabezado con una casilla 'marcar todas' en la primera columna."""
    toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self._checked = False
        self.setSectionsClickable(True)

    def set_checked(self, value: bool):
        self._checked = value
        self.viewport().update()

    def paintSection(self, painter, rect, logical_index):
        painter.save()
        super().paintSection(painter, rect, logical_index)
        painter.restore()
        if logical_index == 0:
            opt = QStyleOptionButton()
            size = 16
            opt.rect = QRect(rect.x() + (rect.width() - size) // 2, rect.y() + (rect.height() - size) // 2, size, size)
            opt.state = QStyle.State_Enabled | (QStyle.State_On if self._checked else QStyle.State_Off)
            self.style().drawControl(QStyle.CE_CheckBox, opt, painter)

    def mousePressEvent(self, e):
        if self.logicalIndexAt(e.position().toPoint()) == 0:
            self._checked = not self._checked
            self.viewport().update()
            self.toggled.emit(self._checked)
            return
        super().mousePressEvent(e)


class Task(QThread):
    """Ejecuta fn(report) en un hilo. report(i, n, texto) emite progreso. Devuelve el resultado en done."""
    progress = Signal(int, int, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            self.done.emit(self._fn(lambda i, n, t="": self.progress.emit(i, n, t)))
        except Exception as e:                      # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")
