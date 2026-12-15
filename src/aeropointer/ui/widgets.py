"""Widgets reutilizables de la interfaz de AeroPointer."""

from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
)
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from aeropointer.ui import theme


class StatusPill(QLabel):
    """Etiqueta redondeada de estado con tonos (live, sim, warning, error…)."""

    def __init__(self, text: str = "", tone: str = "neutral", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("statusPill")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setProperty("tone", tone)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_state(self, text: str, tone: str) -> None:
        if self.text() == text and self.property("tone") == tone:
            return
        self.setText(text)
        self.setProperty("tone", tone)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
        self.update()


class ToggleSwitch(QAbstractButton):
    """Interruptor animado tipo píldora."""

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(46, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._offset = 23.0 if checked else 3.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = float(value)
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(23.0 if checked else 3.0)
        self._anim.start()

    def set_checked_silently(self, checked: bool) -> None:
        previous = self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(previous)
        self._anim.stop()
        self._offset = 23.0 if checked else 3.0
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(46, 26)

    def paintEvent(self, event: QEvent | None) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.45)
        checked = self.isChecked()
        track = QRectF(0.0, 1.0, self.width(), self.height() - 2.0)
        radius = track.height() / 2.0
        track_color = QColor(theme.ACCENT) if checked else QColor("#26374B")
        if self.isDown():
            track_color = track_color.darker(112)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(track, radius, radius)
        if self.hasFocus():
            painter.setPen(QPen(QColor(theme.ACCENT_STRONG), 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(track.adjusted(0.2, 0.2, -0.2, -0.2), radius, radius)
        knob_r = (self.height() - 8.0) / 2.0
        knob_center = QPointF(self._offset + knob_r, self.height() / 2.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#06231F") if checked else QColor("#E9F1FA"))
        painter.drawEllipse(knob_center, knob_r, knob_r)
        if checked:
            painter.setBrush(QColor("#ECFFFB"))
            painter.drawEllipse(knob_center, knob_r - 1.0, knob_r - 1.0)
        painter.end()


class MetricTile(QFrame):
    """Tarjeta pequeña con etiqueta y valor para métricas."""

    def __init__(self, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("metricTile")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(13, 9, 13, 10)
        layout.setSpacing(2)
        caption = QLabel(label.upper())
        caption.setProperty("role", "metricLabel")
        self._value = QLabel("—")
        self._value.setProperty("role", "metricValue")
        layout.addWidget(caption)
        layout.addWidget(self._value)

    def set_value(self, text: str) -> None:
        if self._value.text() != text:
            self._value.setText(text)


class CameraView(QWidget):
    """Vista previa con esquinas redondeadas y un placeholder cuidado."""

    def __init__(
        self,
        placeholder_title: str = "Iniciando cámara…",
        placeholder_detail: str = "",
        radius: int = 14,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._image: QImage | None = None
        self._title = placeholder_title
        self._detail = placeholder_detail
        self._radius = radius
        self.setMinimumSize(320, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_image(self, image: QImage | None) -> None:
        self._image = image
        self.update()

    def set_placeholder(self, title: str, detail: str = "") -> None:
        self._image = None
        self._title = title
        self._detail = detail
        self.update()

    def paintEvent(self, event: QEvent | None) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        rect = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        painter.setClipPath(path)
        painter.fillRect(rect, QColor("#070C12"))

        image = self._image
        if image is not None and not image.isNull():
            scaled = image.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (self.width() - scaled.width()) / 2.0
            y = (self.height() - scaled.height()) / 2.0
            painter.drawImage(QPointF(x, y), scaled)
        else:
            # Fondo con un degradado muy sutil para que el placeholder no sea plano.
            painter.fillRect(rect, QColor("#0A111A"))
            cx = rect.center().x()
            cy = rect.center().y()
            # Icono de cámara minimalista
            icon_rect = QRectF(cx - 23, cy - 58, 46, 32)
            painter.setPen(QPen(QColor("#2C4157"), 2.0))
            painter.setBrush(QColor("#101B27"))
            painter.drawRoundedRect(icon_rect, 7, 7)
            painter.drawEllipse(QPointF(cx, cy - 42), 7.0, 7.0)
            painter.setPen(QPen(QColor("#38D6BE"), 2.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(cx, cy - 42), 3.0, 3.0)

            title_font = QFont("Segoe UI", 12)
            title_font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(title_font)
            painter.setPen(QColor(theme.TEXT))
            painter.drawText(
                QRectF(24, cy - 14, self.width() - 48, 26),
                int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter),
                self._title,
            )
            if self._detail:
                detail_font = QFont("Segoe UI", 9)
                painter.setFont(detail_font)
                painter.setPen(QColor(theme.MUTED))
                painter.drawText(
                    QRectF(36, cy + 16, self.width() - 72, 86),
                    int(
                        Qt.AlignmentFlag.AlignHCenter
                        | Qt.AlignmentFlag.AlignTop
                        | Qt.TextFlag.TextWordWrap
                    ),
                    self._detail,
                )

        painter.setClipping(False)
        if image is not None and not image.isNull():
            painter.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), self._radius, self._radius)
        painter.end()


class GestureRow(QWidget):
    """Fila icono + nombre + descripción para la guía de gestos."""

    def __init__(self, icon: str, title: str, hint: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 3, 0, 3)
        layout.setSpacing(10)

        icon_label = QLabel(icon)
        icon_label.setProperty("role", "guideIcon")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setFixedWidth(26)
        layout.addWidget(icon_label)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(0)
        title_label = QLabel(title)
        title_label.setProperty("role", "guideTitle")
        hint_label = QLabel(hint)
        hint_label.setProperty("role", "guideHint")
        hint_label.setWordWrap(True)
        text_layout.addWidget(title_label)
        text_layout.addWidget(hint_label)
        layout.addLayout(text_layout, 1)
        self.icon_label = icon_label
        self.title_label = title_label
        self.hint_label = hint_label
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)


def card(parent: QWidget | None = None) -> tuple[QFrame, QVBoxLayout]:
    """Crea una tarjeta con su layout vertical."""
    frame = QFrame(parent)
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.setSpacing(12)
    return frame, layout


def key_cap(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "key")
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return label
