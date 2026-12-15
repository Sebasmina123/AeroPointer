"""Editor manual de la zona activa con vista grande y vista previa en vivo."""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from aeropointer.config import (
    DEFAULT_ACTIVE_REGION,
    MIN_REGION_SPAN,
    sanitize_region,
)
from aeropointer.core.mathutil import clamp
from aeropointer.runtime.controller import RuntimeController
from aeropointer.ui import theme
from aeropointer.ui.presentation import SMALL_REGION_SPAN, region_text
from aeropointer.ui.widgets import card

Region = tuple[float, float, float, float]

# Orden de los tiradores: esquinas (0-3) y lados (4-7).
_TL, _TR, _BR, _BL, _TOP, _RIGHT, _BOTTOM, _LEFT = range(8)
_HANDLE_RADIUS = 7.0
_HIT_RADIUS = 13.0


class ZoneCanvas(QWidget):
    """Lienzo interactivo: imagen de cámara + rectángulo de zona con 8 tiradores."""

    region_changed = Signal(object)

    def __init__(self, region: Region, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._region: Region = region
        self._image: QImage | None = None
        self._mode: str | int | None = None
        self._start_norm = (0.0, 0.0)
        self._start_region: Region = region
        self.setMinimumSize(560, 380)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

    # ------------------------------------------------------------------ estado
    @property
    def region(self) -> Region:
        return self._region

    def set_region(self, region: Region) -> None:
        self._region = (
            clamp(float(region[0]), 0.0, 1.0),
            clamp(float(region[1]), 0.0, 1.0),
            clamp(float(region[2]), 0.0, 1.0),
            clamp(float(region[3]), 0.0, 1.0),
        )
        self.update()

    def set_image(self, image: QImage | None) -> None:
        self._image = image if image is not None and not image.isNull() else None
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(760, 500)

    # -------------------------------------------------------------- geometría
    def image_rect(self) -> QRectF:
        """Rectángulo donde se dibuja la imagen (KeepAspectRatio) o el área útil."""
        image = self._image
        if image is not None and not image.isNull():
            iw, ih = image.width(), image.height()
            if iw > 0 and ih > 0:
                scale = min(self.width() / iw, self.height() / ih)
                w = iw * scale
                h = ih * scale
                return QRectF((self.width() - w) / 2.0, (self.height() - h) / 2.0, w, h)
        return QRectF(6.0, 6.0, max(self.width() - 12.0, 1.0), max(self.height() - 12.0, 1.0))

    def _to_widget(self, nx: float, ny: float) -> QPointF:
        rect = self.image_rect()
        return QPointF(rect.left() + nx * rect.width(), rect.top() + ny * rect.height())

    def _to_norm(self, pos: QPointF) -> tuple[float, float]:
        rect = self.image_rect()
        if rect.width() <= 0.0 or rect.height() <= 0.0:
            return (0.0, 0.0)
        nx = clamp((pos.x() - rect.left()) / rect.width(), 0.0, 1.0)
        ny = clamp((pos.y() - rect.top()) / rect.height(), 0.0, 1.0)
        return nx, ny

    def _region_rect(self) -> QRectF:
        x0, y0, x1, y1 = self._region
        top_left = self._to_widget(x0, y0)
        bottom_right = self._to_widget(x1, y1)
        return QRectF(top_left, bottom_right)

    def _handle_points(self) -> list[QPointF]:
        x0, y0, x1, y1 = self._region
        mx = (x0 + x1) / 2.0
        my = (y0 + y1) / 2.0
        coords = (
            (x0, y0),
            (x1, y0),
            (x1, y1),
            (x0, y1),
            (mx, y0),
            (x1, my),
            (mx, y1),
            (x0, my),
        )
        return [self._to_widget(px, py) for px, py in coords]

    def _hit_handle(self, pos: QPointF) -> int | None:
        best: int | None = None
        best_dist = _HIT_RADIUS
        for index, point in enumerate(self._handle_points()):
            dist = ((point.x() - pos.x()) ** 2 + (point.y() - pos.y()) ** 2) ** 0.5
            if dist <= best_dist:
                best_dist = dist
                best = index
        return best

    def _inside(self, pos: QPointF) -> bool:
        return self._region_rect().contains(pos)

    # --------------------------------------------------------------- puntero
    def _update_cursor(self, pos: QPointF) -> None:
        handle = self._hit_handle(pos)
        if handle in (_TL, _BR):
            shape = Qt.CursorShape.SizeFDiagCursor
        elif handle in (_TR, _BL):
            shape = Qt.CursorShape.SizeBDiagCursor
        elif handle in (_TOP, _BOTTOM):
            shape = Qt.CursorShape.SizeVerCursor
        elif handle in (_LEFT, _RIGHT):
            shape = Qt.CursorShape.SizeHorCursor
        elif self._inside(pos):
            shape = Qt.CursorShape.SizeAllCursor
        else:
            shape = Qt.CursorShape.ArrowCursor
        self.setCursor(shape)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        pos = event.position()
        handle = self._hit_handle(pos)
        if handle is not None:
            self._mode = handle
        elif self._inside(pos):
            self._mode = "move"
        else:
            self._mode = None
            super().mousePressEvent(event)
            return
        self._start_norm = self._to_norm(pos)
        self._start_region = self._region
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._mode is None:
            self._update_cursor(pos)
            super().mouseMoveEvent(event)
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            self._mode = None
            return
        nx, ny = self._to_norm(pos)
        sx, sy = self._start_norm
        x0, y0, x1, y1 = self._start_region

        if self._mode == "move":
            width = x1 - x0
            height = y1 - y0
            new_x0 = clamp(x0 + (nx - sx), 0.0, 1.0 - width)
            new_y0 = clamp(y0 + (ny - sy), 0.0, 1.0 - height)
            new_region: Region = (new_x0, new_y0, new_x0 + width, new_y0 + height)
        else:
            handle = int(self._mode)
            if handle in (_TL, _BL, _LEFT):
                x0 = clamp(nx, 0.0, x1 - MIN_REGION_SPAN)
            if handle in (_TR, _BR, _RIGHT):
                x1 = clamp(nx, x0 + MIN_REGION_SPAN, 1.0)
            if handle in (_TL, _TR, _TOP):
                y0 = clamp(ny, 0.0, y1 - MIN_REGION_SPAN)
            if handle in (_BL, _BR, _BOTTOM):
                y1 = clamp(ny, y0 + MIN_REGION_SPAN, 1.0)
            new_region = (x0, y0, x1, y1)

        clean: Region = (
            round(new_region[0], 4),
            round(new_region[1], 4),
            round(new_region[2], 4),
            round(new_region[3], 4),
        )
        if clean != self._region:
            self._region = clean
            self.region_changed.emit(clean)
            self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._mode is not None:
            self._mode = None
            self._update_cursor(event.position())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # ---------------------------------------------------------------- pintado
    def paintEvent(self, event: object) -> None:
        _ = event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        full = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(full, 14.0, 14.0)
        painter.setClipPath(clip)
        painter.fillRect(full, QColor("#070C12"))

        rect = self.image_rect()
        image = self._image
        if image is not None and not image.isNull():
            painter.drawImage(rect, image)
        else:
            painter.fillRect(rect, QColor("#0A111A"))
            painter.setPen(QColor(theme.MUTED))
            painter.drawText(
                rect,
                int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap),
                "Esperando la vista previa de la cámara…",
            )

        region_rect = self._region_rect()
        outside = QPainterPath()
        outside.addRect(rect)
        hole = QPainterPath()
        hole.addRect(region_rect)
        painter.fillPath(outside.subtracted(hole), QColor(4, 8, 13, 150))
        painter.fillRect(region_rect, QColor(56, 214, 190, 28))

        painter.setPen(QPen(QColor(theme.ACCENT), 2.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(region_rect)

        for index, point in enumerate(self._handle_points()):
            radius = _HANDLE_RADIUS if index < 4 else _HANDLE_RADIUS - 1.0
            painter.setPen(QPen(QColor("#06231F"), 2.0))
            painter.setBrush(QColor(theme.ACCENT if index < 4 else "#ECFFFB"))
            painter.drawEllipse(point, radius, radius)

        painter.setClipping(False)
        painter.setPen(QPen(QColor(255, 255, 255, 24), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(full.adjusted(0.5, 0.5, -0.5, -0.5), 14.0, 14.0)
        painter.end()


class ZoneEditorDialog(QDialog):
    """Diálogo modal para colocar y redimensionar la zona activa con precisión."""

    def __init__(
        self,
        controller: RuntimeController,
        frame_source: QWidget | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        current = controller.config.pointer.active_region
        self._region: Region = sanitize_region(current)
        self._syncing = False

        self.setWindowTitle("Editar zona activa · AeroPointer")
        self.setModal(True)
        self.resize(1080, 720)
        self.setMinimumSize(920, 640)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(13)

        header = QVBoxLayout()
        header.setSpacing(4)
        eyebrow = QLabel("ZONA ACTIVA")
        eyebrow.setProperty("role", "eyebrow")
        title = QLabel("Ajusta tu zona de movimiento")
        title.setProperty("role", "dialogTitle")
        subtitle = QLabel(
            "Arrastra las esquinas o los lados para redimensionar la zona, o arrastra "
            "desde dentro para moverla a cualquier parte de la vista. Cuanto más pequeña, "
            "menos recorrido hará tu mano para recorrer toda la pantalla."
        )
        subtitle.setProperty("role", "dialogSubtitle")
        subtitle.setWordWrap(True)
        header.addWidget(eyebrow)
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(16)

        self.canvas = ZoneCanvas(self._region)
        self.canvas.region_changed.connect(self._on_canvas_changed)
        body.addWidget(self.canvas, 1)

        side_card, side = card()
        side_card.setFixedWidth(280)
        side_title = QLabel("Límites de la zona")
        side_title.setProperty("role", "cardTitle")
        side.addWidget(side_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(9)
        self.x1_spin = self._make_spin("X1")
        self.x2_spin = self._make_spin("X2")
        self.y1_spin = self._make_spin("Y1")
        self.y2_spin = self._make_spin("Y2")
        fields: tuple[tuple[str, str, QDoubleSpinBox], ...] = (
            ("x0", "X1 · izquierda", self.x1_spin),
            ("x1", "X2 · derecha", self.x2_spin),
            ("y0", "Y1 · arriba", self.y1_spin),
            ("y1", "Y2 · abajo", self.y2_spin),
        )
        self._spins: dict[str, QDoubleSpinBox] = {}
        for row, (key, label_text, spin) in enumerate(fields):
            label = QLabel(label_text)
            label.setProperty("role", "small")
            grid.addWidget(label, row // 2, (row % 2) * 2)
            grid.addWidget(spin, row // 2, (row % 2) * 2 + 1)
            self._spins[key] = spin
            spin.valueChanged.connect(
                lambda value, field_key=key: self._on_spin_changed(field_key, value)
            )
        side.addLayout(grid)

        limits_hint = QLabel(
            "Mínimo 5 % por lado. La zona puede colocarse en cualquier parte de la vista "
            "(0–100 %)."
        )
        limits_hint.setProperty("role", "small")
        limits_hint.setWordWrap(True)
        side.addWidget(limits_hint)

        self.size_label = QLabel("")
        self.size_label.setProperty("role", "muted")
        self.size_label.setWordWrap(True)
        side.addWidget(self.size_label)

        self.warning_label = QLabel(
            "Zona pequeña: el puntero puede volverse muy sensible. Si notas temblor, "
            "sube la estabilización."
        )
        self.warning_label.setProperty("role", "warning")
        self.warning_label.setWordWrap(True)
        side.addWidget(self.warning_label)
        side.addStretch(1)

        self.region_summary = QLabel("")
        self.region_summary.setProperty("role", "small")
        self.region_summary.setWordWrap(True)
        side.addWidget(self.region_summary)
        body.addWidget(side_card)
        root.addLayout(body, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.reset_button = QPushButton("Restablecer")
        self.reset_button.setProperty("variant", "ghost")
        self.reset_button.clicked.connect(self._reset)
        self.cancel_button = QPushButton("Cancelar")
        self.cancel_button.clicked.connect(self.reject)
        self.apply_button = QPushButton("Aplicar zona")
        self.apply_button.setProperty("variant", "primary")
        self.apply_button.clicked.connect(self._apply)
        footer.addWidget(self.reset_button)
        footer.addStretch(1)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.apply_button)
        root.addLayout(footer)

        frame_signal = getattr(frame_source, "preview_ready", None)
        if frame_signal is not None:
            frame_signal.connect(self._on_frame)
        current_image = getattr(frame_source, "_current_image", None)
        if isinstance(current_image, QImage):
            self._on_frame(current_image)

        self._sync_spins()
        self._update_labels()
        self._controller.set_preview_region(self._region)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _make_spin(name: str) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setObjectName(f"zone{name}")
        spin.setRange(0.0, 100.0)
        spin.setDecimals(1)
        spin.setSingleStep(0.5)
        spin.setSuffix(" %")
        spin.setKeyboardTracking(False)
        return spin

    @property
    def region(self) -> Region:
        return self._region

    def _sync_spins(self) -> None:
        self._syncing = True
        try:
            x0, y0, x1, y1 = self._region
            self.x1_spin.setValue(round(x0 * 100.0, 1))
            self.x2_spin.setValue(round(x1 * 100.0, 1))
            self.y1_spin.setValue(round(y0 * 100.0, 1))
            self.y2_spin.setValue(round(y1 * 100.0, 1))
        finally:
            self._syncing = False

    def _update_labels(self) -> None:
        x0, y0, x1, y1 = self._region
        width = x1 - x0
        height = y1 - y0
        small = width < SMALL_REGION_SPAN or height < SMALL_REGION_SPAN
        self.size_label.setText(
            f"Tamaño: {round(width * 100)} % de ancho × {round(height * 100)} % de alto."
        )
        self.warning_label.setVisible(small)
        self.region_summary.setText(region_text(self._region))

    def _set_region(
        self,
        region: Region,
        *,
        update_canvas: bool = True,
        update_spins: bool = True,
        preview: bool = True,
    ) -> None:
        clean: Region = (
            round(clamp(region[0], 0.0, 1.0), 4),
            round(clamp(region[1], 0.0, 1.0), 4),
            round(clamp(region[2], 0.0, 1.0), 4),
            round(clamp(region[3], 0.0, 1.0), 4),
        )
        self._region = clean
        if update_canvas:
            self.canvas.set_region(clean)
        if update_spins:
            self._sync_spins()
        self._update_labels()
        if preview:
            self._controller.set_preview_region(clean)

    # ------------------------------------------------------------------ eventos
    def _on_frame(self, image: QImage) -> None:
        self.canvas.set_image(image)

    def _on_canvas_changed(self, region: object) -> None:
        values = cast(Sequence[float], region)
        tuple_region: Region = (
            float(values[0]),
            float(values[1]),
            float(values[2]),
            float(values[3]),
        )
        self._set_region(tuple_region, update_canvas=False)

    def _on_spin_changed(self, key: str, _value: float) -> None:
        if self._syncing:
            return
        values = {name: spin.value() / 100.0 for name, spin in self._spins.items()}
        if values["x1"] - values["x0"] < MIN_REGION_SPAN - 1e-9:
            if key == "x0":
                values["x0"] = max(0.0, values["x1"] - MIN_REGION_SPAN)
            else:
                values["x1"] = min(1.0, values["x0"] + MIN_REGION_SPAN)
        if values["y1"] - values["y0"] < MIN_REGION_SPAN - 1e-9:
            if key == "y0":
                values["y0"] = max(0.0, values["y1"] - MIN_REGION_SPAN)
            else:
                values["y1"] = min(1.0, values["y0"] + MIN_REGION_SPAN)
        self._set_region((values["x0"], values["y0"], values["x1"], values["y1"]))

    def _reset(self) -> None:
        self._set_region(sanitize_region(DEFAULT_ACTIVE_REGION))

    def _apply(self) -> None:
        self.accept()

    def done(self, result: int) -> None:
        self._controller.set_preview_region(None)
        super().done(result)
