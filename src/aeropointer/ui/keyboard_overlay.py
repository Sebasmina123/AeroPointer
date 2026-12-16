"""Ventana flotante del teclado en pantalla (sin marco, siempre encima).

Se dibuja por completo con ``QPainter``: fondo translúcido con el color de
acento elegido, teclas del layout activo y los puntos de las puntas de los
dedos que envía el controlador (solo llegan cuando el teclado está abierto).
Se puede arrastrar desde la barra superior y redimensionar desde la esquina
inferior derecha; al soltar se avisa con ``geometry_changed`` para persistir
la nueva posición/escala normalizada.
"""

from __future__ import annotations

from collections import deque

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPaintEvent, QPen, QScreen
from PySide6.QtWidgets import QApplication, QWidget

from aeropointer.core.keyboard import (
    FINGER_COLORS,
    KEYBOARD_TITLE_FRACTION,
    VOICE_KEY_ID,
    FingerPoint,
    KeyboardLayer,
    KeyboardSettings,
    KeySpec,
    base_width_fraction,
    build_layout,
)
from aeropointer.core.types import HandSide
from aeropointer.runtime.controller import RuntimeSnapshot

_MIN_W = 320
_MIN_H = 190


class KeyboardOverlay(QWidget):
    """Teclado virtual translúcido que sigue la instantánea del controlador."""

    geometry_changed = Signal(float, float, float)  # anchor_x, anchor_y, scale
    close_requested = Signal()
    voice_toggle_requested = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("AeroPointer · Teclado")
        self.setMinimumSize(_MIN_W, _MIN_H)
        self._settings = KeyboardSettings()
        self._layer = KeyboardLayer.LETTERS
        self._shifted = False
        self._caps = False
        self._rect_norm: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
        self._points: tuple[FingerPoint, ...] = ()
        self._highlight: str | None = None
        self._highlight_progress = 0.0
        self._summon_progress = 0.0
        self._voice_state = "off"
        self._trails: dict[tuple[HandSide, str], deque[tuple[float, float]]] = {}
        self._drag_mode: str | None = None
        self._drag_offset = QPoint()
        self._resize_start = QPoint()
        self._resize_size = (0, 0)

    # ------------------------------------------------------------------ estado
    def update_snapshot(self, snapshot: RuntimeSnapshot) -> None:
        self._settings = snapshot.keyboard
        self._layer = snapshot.keyboard_layer
        self._shifted = snapshot.keyboard_shifted
        self._caps = snapshot.keyboard_caps
        self._rect_norm = snapshot.keyboard_rect
        self._highlight = snapshot.keyboard_highlight
        self._highlight_progress = snapshot.keyboard_highlight_progress
        self._summon_progress = snapshot.keyboard_summon_progress
        self._voice_state = snapshot.voice_state
        self._points = snapshot.finger_points if snapshot.keyboard_open else ()

        if not snapshot.keyboard_open:
            self._points = ()
            self._trails.clear()
            if self.isVisible():
                self.hide()
            return

        if self._settings.show_trails:
            for point in self._points:
                trail = self._trails.setdefault(
                    (point.side, point.finger), deque(maxlen=14)
                )
                trail.append((point.screen_x, point.screen_y))
        else:
            self._trails.clear()

        if self._drag_mode is None:
            self._apply_norm_rect()
        if not self.isVisible():
            self.show()
        self.update()

    def _screen_area(self) -> QRect | None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return None
        at = screen.availableGeometry()
        current = screen_at_center(self)
        return current.availableGeometry() if current is not None else at

    def _apply_norm_rect(self) -> None:
        area = self._screen_area()
        if area is None:
            return
        x_n, y_n, w_n, h_n = self._rect_norm
        if w_n <= 0 or h_n <= 0:
            return
        target_x = area.left() + round(x_n * area.width())
        target_y = area.top() + round(y_n * area.height())
        target_w = max(_MIN_W, round(w_n * area.width()))
        target_h = max(_MIN_H, round(h_n * area.height()))
        if (
            abs(self.x() - target_x) > 2
            or abs(self.y() - target_y) > 2
            or abs(self.width() - target_w) > 2
            or abs(self.height() - target_h) > 2
        ):
            self.setGeometry(target_x, target_y, target_w, target_h)
            self._trails.clear()

    # ------------------------------------------------------------------- dibujo
    def _title_h(self) -> float:
        return self.height() * KEYBOARD_TITLE_FRACTION

    def _key_rects(self) -> list[tuple[KeySpec, QRectF]]:
        layout = build_layout(
            self._settings.language, self._settings.size, self._layer, self._shifted
        )
        # Las celdas ocupan toda la zona bajo la barra (sin márgenes), igual
        # que el hit-test del motor; cada tecla se dibuja insetada 3 px.
        top = self._title_h()
        rows = layout.rows
        row_h = (self.height() - top) / max(len(rows), 1)
        rects: list[tuple[KeySpec, QRectF]] = []
        for row_index, row in enumerate(rows):
            total = sum(key.weight for key in row)
            x = 0.0
            y = top + row_index * row_h
            for key in row:
                cell_w = self.width() * key.weight / total
                rects.append(
                    (
                        key,
                        QRectF(
                            x + 3.0,
                            y + 3.0,
                            max(cell_w - 6.0, 4.0),
                            max(row_h - 6.0, 4.0),
                        ),
                    )
                )
                x += cell_w
        return rects

    def _mic_rect(self) -> QRectF:
        return QRectF(
            self.width() * 0.76, 4.0, self.width() * 0.16, max(self._title_h() - 8.0, 14.0)
        )

    def _close_rect(self) -> QRectF:
        return QRectF(
            self.width() * 0.94, 4.0, self.width() * 0.05, max(self._title_h() - 8.0, 14.0)
        )

    def _to_local(self, screen_x: float, screen_y: float) -> tuple[float, float]:
        x_n, y_n, w_n, h_n = self._rect_norm
        if w_n <= 0 or h_n <= 0:
            return screen_x * self.width(), screen_y * self.height()
        lx = (screen_x - x_n) / w_n * self.width()
        ly = (screen_y - y_n) / h_n * self.height()
        return lx, ly

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = QColor(self._settings.accent)
        opacity = self._settings.opacity / 100.0
        width, height = float(self.width()), float(self.height())

        # Fondo translúcido con degradado y borde luminoso.
        background = QColor(8, 14, 24, round(255 * opacity))
        painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 220), 2.0))
        painter.setBrush(background)
        painter.drawRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), 18.0, 18.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 26))
        title_h = self._title_h()
        painter.drawRoundedRect(QRectF(0.5, 0.5, width - 1, title_h + 10), 18.0, 18.0)

        # Barra superior: título, progreso de cierre, micrófono y cerrar.
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        painter.setPen(QColor("#EAF6FF"))
        painter.drawText(
            QRectF(16, 6, width * 0.52, max(title_h - 12.0, 14.0)),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            "⌨  AERO POINTER · TECLADO",
        )
        if self._summon_progress > 0:
            bar_x, bar_y, bar_w = width * 0.55, title_h * 0.45, width * 0.18
            painter.setBrush(QColor(255, 255, 255, 28))
            painter.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, 6.0), 3.0, 3.0)
            painter.setBrush(accent)
            painter.drawRoundedRect(
                QRectF(bar_x, bar_y, bar_w * self._summon_progress, 6.0), 3.0, 3.0
            )

        # Mini botón de dictado por voz (clic con mouse real o con el dedo).
        mic_rect = self._mic_rect()
        voice_active = self._voice_state == "listening"
        voice_hovered = self._highlight == VOICE_KEY_ID
        mic_alpha = 170 if voice_active else 110 if voice_hovered else 46
        painter.setPen(
            QPen(
                QColor(accent.red(), accent.green(), accent.blue(), 230 if voice_active else 150),
                1.4,
            )
        )
        painter.setBrush(
            QColor(accent.red(), accent.green(), accent.blue(), mic_alpha)
            if self._settings.voice_enabled
            else QColor(255, 255, 255, 14)
        )
        painter.drawRoundedRect(mic_rect, 9.0, 9.0)
        painter.setPen(QColor("#04150F") if voice_active else QColor("#EAF6FF"))
        painter.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        mic_label = (
            "⏹"
            if voice_active
            else "…"
            if self._voice_state == "starting"
            else "🎙"
            if self._voice_state != "error"
            else "🎙!"
        )
        painter.drawText(mic_rect, int(Qt.AlignmentFlag.AlignCenter), mic_label)

        close_rect = self._close_rect()
        painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 180), 1.2))
        painter.setBrush(QColor(255, 255, 255, 18))
        painter.drawRoundedRect(close_rect, 7.0, 7.0)
        painter.setPen(QColor("#FFD7DE"))
        painter.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        painter.drawText(
            close_rect,
            int(Qt.AlignmentFlag.AlignCenter),
            "×",
        )

        # Teclas.
        for key, rect in self._key_rects():
            hovered = key.id == self._highlight
            active_special = key.id == "special:shift" and (self._shifted or self._caps)
            fill_alpha = 120 if hovered else 78 if active_special else 34
            painter.setBrush(QColor(255, 255, 255, fill_alpha))
            border_alpha = 235 if hovered else 150 if active_special else 80
            painter.setPen(
                QPen(QColor(accent.red(), accent.green(), accent.blue(), border_alpha), 1.4 if hovered else 1.0)
            )
            painter.drawRoundedRect(rect, 9.0, 9.0)
            font_size = int(max(9.0, min(19.0, min(rect.width(), rect.height()) * 0.34)))
            painter.setFont(QFont("Segoe UI", font_size, QFont.Weight.DemiBold))
            painter.setPen(accent if active_special else QColor("#EAF6FF"))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), key.label)
            if hovered and self._highlight_progress > 0:
                painter.setBrush(accent)
                painter.setPen(Qt.PenStyle.NoPen)
                bar_h = 4.0
                painter.drawRoundedRect(
                    QRectF(
                        rect.x() + 6.0,
                        rect.bottom() - bar_h - 5.0,
                        max((rect.width() - 12.0) * self._highlight_progress, 4.0),
                        bar_h,
                    ),
                    2.0,
                    2.0,
                )

        # Estelas y puntos de los dedos (solo llegan con el teclado abierto).
        if self._settings.show_trails:
            for (_side, finger), trail in self._trails.items():
                color = QColor(FINGER_COLORS.get(finger, "#FFFFFF"))
                points = [self._to_local(x, y) for x, y in trail]
                for index in range(1, len(points)):
                    fade = index / max(len(points), 1)
                    pen_color = QColor(color.red(), color.green(), color.blue(), round(150 * fade))
                    painter.setPen(QPen(pen_color, 2.0))
                    painter.drawLine(
                        QPoint(int(points[index - 1][0]), int(points[index - 1][1])),
                        QPoint(int(points[index][0]), int(points[index][1])),
                    )
        for point in self._points:
            lx, ly = self._to_local(point.screen_x, point.screen_y)
            if not (-30 <= lx <= width + 30 and -30 <= ly <= height + 30):
                continue
            color = QColor(FINGER_COLORS.get(point.finger, "#FFFFFF"))
            radius = 11.0 if point.key_id == self._highlight else 8.0
            painter.setPen(QPen(QColor("#FFFFFF"), 2.0))
            painter.setBrush(color)
            painter.drawEllipse(QPoint(int(lx), int(ly)), int(radius), int(radius))
            painter.setPen(QColor("#0B1420"))
            painter.setBrush(QColor("#0B1420"))
            label = f"{'D' if point.side is HandSide.RIGHT else 'I'}·{point.finger[:2].upper()}"
            painter.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            painter.drawText(
                QRectF(lx - 16, ly - radius - 16, 32, 12),
                int(Qt.AlignmentFlag.AlignCenter),
                label,
            )

        # Asa de redimensionado.
        painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 200), 2.0))
        for offset in (0.0, 6.0):
            painter.drawLine(
                QPoint(int(width - 14 - offset), int(height - 6)),
                QPoint(int(width - 6), int(height - 14 - offset)),
            )
        painter.end()

    # ------------------------------------------------------------------- ratón
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        # Los botones (micrófono y cerrar) funcionan aunque la posición esté
        # bloqueada y también con el mouse real; no inician arrastre.
        if self._close_rect().contains(pos):
            self.close_requested.emit()
            event.accept()
            return
        if self._mic_rect().contains(pos):
            if self._settings.voice_enabled:
                self.voice_toggle_requested.emit()
            event.accept()
            return
        if self._settings.lock_position:
            return
        resize_rect = QRectF(self.width() - 28.0, self.height() - 28.0, 28.0, 28.0)
        if resize_rect.contains(pos):
            self._drag_mode = "resize"
            self._resize_start = event.globalPosition().toPoint()
            self._resize_size = (self.width(), self.height())
        elif pos.y() <= self._title_h():
            self._drag_mode = "move"
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        if self._drag_mode is not None:
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_mode == "move":
            area = self._screen_area()
            target = event.globalPosition().toPoint() - self._drag_offset
            if area is not None:
                target.setX(max(area.left(), min(target.x(), area.right() - self.width())))
                target.setY(max(area.top(), min(target.y(), area.bottom() - self.height())))
            self.move(target)
            event.accept()
        elif self._drag_mode == "resize":
            delta = event.globalPosition().toPoint() - self._resize_start
            new_w = max(_MIN_W, self._resize_size[0] + delta.x())
            new_h = max(_MIN_H, self._resize_size[1] + delta.y())
            self.resize(new_w, new_h)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_mode is None:
            super().mouseReleaseEvent(event)
            return
        self._drag_mode = None
        area = self._screen_area()
        if area is not None and area.width() > 0 and area.height() > 0:
            anchor_x = (self.x() - area.left()) / area.width()
            anchor_y = (self.y() - area.top()) / area.height()
            width_fraction = self.width() / area.width()
            scale = width_fraction / base_width_fraction(self._settings.size)
            self.geometry_changed.emit(anchor_x, anchor_y, scale)
        event.accept()


def screen_at_center(widget: QWidget) -> QScreen | None:
    """Pantalla sobre la que está centrada una ventana (ayuda para Qt)."""
    center = widget.frameGeometry().center()
    return QApplication.screenAt(center)
