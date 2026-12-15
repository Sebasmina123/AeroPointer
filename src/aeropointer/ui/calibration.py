"""Asistente de calibración: aprende cuatro esquinas de la zona de movimiento."""

from __future__ import annotations

import math
import statistics
import time

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from aeropointer.core.mathutil import clamp
from aeropointer.runtime.controller import RuntimeController
from aeropointer.ui.presentation import region_text
from aeropointer.ui.widgets import CameraView, StatusPill, card

HOLD_SECONDS = 0.65
MIN_SPAN = 0.05
MAX_SPREAD = 0.07
# Menor que MIN_SPAN para permitir calibrar zonas del 5 % sin que dos
# esquinas consecutivas se confundan.
MOVE_AWAY_DISTANCE = 0.03
GRACE_SECONDS = 1.2

CORNERS: tuple[tuple[str, str, str], ...] = (
    ("↖", "Arriba a la izquierda", "Apunta alto y a tu izquierda, con el codo cómodo."),
    ("↗", "Arriba a la derecha", "Sin bajar la mano, apunta alto y a tu derecha."),
    ("↘", "Abajo a la derecha", "Ahora apunta bajo y a tu derecha."),
    ("↙", "Abajo a la izquierda", "Por último, apunta bajo y a tu izquierda."),
)


class _StepRow(QFrame):
    def __init__(self, number: str, symbol: str, title: str, hint: str) -> None:
        super().__init__()
        self.setObjectName("stepRow")
        self._number = number
        self._state = "pending"
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(11)

        self.index_label = QLabel(number)
        self.index_label.setProperty("role", "stepIndex")
        self.index_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.index_label.setFixedWidth(24)
        layout.addWidget(self.index_label)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(1)
        symbol_label = QLabel(symbol)
        symbol_label.setProperty("role", "guideIcon")
        title_label = QLabel(title)
        title_label.setProperty("role", "stepTitle")
        hint_label = QLabel(hint)
        hint_label.setProperty("role", "stepHint")
        hint_label.setWordWrap(True)
        text_layout.addWidget(title_label)
        text_layout.addWidget(hint_label)
        layout.addLayout(text_layout, 1)

    def set_state(self, state: str) -> None:
        self._state = state
        self.setProperty("state", state)
        if state == "done":
            self.index_label.setText("✓")
        else:
            self.index_label.setText(self._number)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
            style.unpolish(self.index_label)
            style.polish(self.index_label)
        self.update()


class CalibrationDialog(QDialog):
    """Diálogo modal que guía al usuario para capturar las cuatro esquinas."""

    def __init__(
        self,
        controller: RuntimeController,
        frame_source: QObject,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._step = 0
        self._points: list[tuple[float, float]] = []
        self._samples: list[tuple[float, float]] = []
        self._sample_started = 0.0
        self._armed = False
        self._last_corner: tuple[float, float] | None = None
        self._region: tuple[float, float, float, float] | None = None
        self._flash_until = 0.0
        self._flash_text = ""
        self._grace_until = time.monotonic() + GRACE_SECONDS
        self._finished = False

        self.setWindowTitle("Calibrar zona de movimiento · AeroPointer")
        self.setModal(True)
        self.resize(940, 680)
        self.setMinimumSize(860, 620)

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 20)
        root.setSpacing(14)

        header = QVBoxLayout()
        header.setSpacing(4)
        eyebrow = QLabel("CALIBRACIÓN")
        eyebrow.setProperty("role", "eyebrow")
        title = QLabel("Enseña tu zona de movimiento")
        title.setProperty("role", "dialogTitle")
        subtitle = QLabel(
            "Apunta con el índice a cuatro esquinas cómodas para tu brazo. "
            f"Mantén cada posición {str(HOLD_SECONDS).replace('.', ',')} s y la capturaremos automáticamente."
        )
        subtitle.setProperty("role", "dialogSubtitle")
        subtitle.setWordWrap(True)
        header.addWidget(eyebrow)
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(16)

        # ------------------------------------------------------- columna izquierda
        left = QVBoxLayout()
        left.setSpacing(10)
        self.preview = CameraView("Esperando la vista previa…", "", radius=14)
        self.preview.setFixedHeight(300)
        left.addWidget(self.preview)

        status_row = QHBoxLayout()
        status_row.setSpacing(10)
        self.status_pill = StatusPill("Prepara la mano", "neutral")
        self.status_detail = QLabel("")
        self.status_detail.setProperty("role", "muted")
        self.status_detail.setWordWrap(True)
        status_row.addWidget(self.status_pill)
        status_row.addWidget(self.status_detail, 1)
        left.addLayout(status_row)

        stability_row = QHBoxLayout()
        stability_row.setSpacing(10)
        stability_label = QLabel("Estabilidad")
        stability_label.setProperty("role", "small")
        self.stability_bar = QProgressBar()
        self.stability_bar.setObjectName("holdBar")
        self.stability_bar.setRange(0, 100)
        self.stability_bar.setTextVisible(False)
        self.stability_bar.setFixedHeight(8)
        self.stability_value = QLabel("0 %")
        self.stability_value.setProperty("role", "small")
        self.stability_value.setFixedWidth(38)
        self.stability_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        stability_row.addWidget(stability_label)
        stability_row.addWidget(self.stability_bar, 1)
        stability_row.addWidget(self.stability_value)
        left.addLayout(stability_row)

        help_label = QLabel(
            "Mueve la mano despacio y mantén el índice apuntando. Si la barra se reinicia, "
            "significa que te has movido demasiado: quédate quieto un instante."
        )
        help_label.setProperty("role", "small")
        help_label.setWordWrap(True)
        left.addWidget(help_label)
        left.addStretch(1)
        body.addLayout(left, 3)

        # -------------------------------------------------------- columna derecha
        steps_card, steps_layout = card()
        steps_layout.setContentsMargins(18, 16, 18, 16)
        steps_layout.setSpacing(9)
        steps_title = QLabel("Cuatro esquinas")
        steps_title.setProperty("role", "cardTitle")
        steps_layout.addWidget(steps_title)
        self._rows = [
            _StepRow(str(i + 1), symbol, title, hint)
            for i, (symbol, title, hint) in enumerate(CORNERS)
        ]
        for row in self._rows:
            steps_layout.addWidget(row)
        steps_layout.addStretch(1)

        self.summary = QLabel("Aún no hay una zona capturada.")
        self.summary.setProperty("role", "small")
        self.summary.setWordWrap(True)
        steps_layout.addWidget(self.summary)
        body.addWidget(steps_card, 2)
        root.addLayout(body, 1)

        # ------------------------------------------------------------------ footer
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.footer_hint = QLabel(
            "La zona debe medir al menos un 5 % del ancho y del alto de la vista. "
            "Puedes repetir la calibración siempre que quieras."
        )
        self.footer_hint.setProperty("role", "small")
        self.footer_hint.setWordWrap(True)
        self.retry_button = QPushButton("Repetir")
        self.retry_button.setProperty("variant", "ghost")
        self.retry_button.clicked.connect(self._reset)
        self.cancel_button = QPushButton("Cancelar")
        self.cancel_button.clicked.connect(self.reject)
        self.apply_button = QPushButton("Aplicar zona")
        self.apply_button.setProperty("variant", "primary")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self._apply)
        footer.addWidget(self.footer_hint, 1)
        footer.addWidget(self.retry_button)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.apply_button)
        root.addLayout(footer)

        # La vista previa llega desde la ventana principal ya convertida a QImage.
        frame_signal = getattr(frame_source, "preview_ready", None)
        if frame_signal is not None:
            frame_signal.connect(self._on_frame)

        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        self._set_active_row()
        self._timer.start()

    # ------------------------------------------------------------------ acciones
    @property
    def region(self) -> tuple[float, float, float, float] | None:
        return self._region

    def _apply(self) -> None:
        if self._region is not None:
            self.accept()

    def done(self, result: int) -> None:
        self._timer.stop()
        self._controller.set_calibration_mode(False)
        super().done(result)

    def _on_frame(self, image: QImage) -> None:
        self.preview.set_image(image)

    # --------------------------------------------------------------- máquina de pasos
    def _reset(self) -> None:
        self._step = 0
        self._points = []
        self._samples = []
        self._sample_started = 0.0
        self._armed = False
        self._last_corner = None
        self._region = None
        self._finished = False
        self._flash_until = 0.0
        self._grace_until = time.monotonic() + GRACE_SECONDS
        self.apply_button.setEnabled(False)
        self.summary.setText("Aún no hay una zona capturada.")
        self.stability_bar.setValue(0)
        self.stability_value.setText("0 %")
        self.status_pill.set_state("Prepara la mano", "neutral")
        self.status_detail.setText("Cuando quieras, apunta a la primera esquina.")
        for row in self._rows:
            row.set_state("pending")
        self._set_active_row()

    def _set_active_row(self) -> None:
        for i, row in enumerate(self._rows):
            if i < self._step:
                row.set_state("done")
            elif i == self._step:
                row.set_state("active")
            else:
                row.set_state("pending")

    def _set_progress(self, progress: float) -> None:
        value = round(clamp(progress, 0.0, 1.0) * 100)
        self.stability_bar.setValue(value)
        self.stability_value.setText(f"{value} %")

    def _tick(self) -> None:
        now = time.monotonic()
        probe = self._controller.get_probe()

        if self._finished:
            return

        if now < self._flash_until:
            self.status_pill.set_state(self._flash_text, "light")
            return

        if now < self._grace_until:
            self.status_pill.set_state("Prepara la mano", "neutral")
            self.status_detail.setText("Cuando quieras, apunta a la primera esquina.")
            return

        _symbol, corner_title, corner_hint = CORNERS[self._step]

        if not probe.hand_present or probe.index_tip is None:
            self._samples.clear()
            self._sample_started = 0.0
            self._set_progress(0.0)
            self.status_pill.set_state("No se detecta la mano", "warning")
            self.status_detail.setText("Coloca la mano frente a la cámara y vuelve a intentarlo.")
            return

        x, y = probe.index_tip

        if not self._armed:
            far_away = self._last_corner is None or math.hypot(
                x - self._last_corner[0], y - self._last_corner[1]
            ) > MOVE_AWAY_DISTANCE
            if not probe.pointing or far_away:
                self._armed = True
                self._samples.clear()
                self._sample_started = 0.0
            else:
                self._set_progress(0.0)
                self.status_pill.set_state("Mueve el dedo a la nueva esquina", "neutral")
                self.status_detail.setText(corner_hint)
                return

        if not probe.pointing:
            self._samples.clear()
            self._sample_started = 0.0
            self._set_progress(0.0)
            self.status_pill.set_state("Levanta solo el índice", "warning")
            self.status_detail.setText("Extiende el índice y recoge los demás dedos para apuntar.")
            return

        if self._samples:
            # Incluye la muestra actual: si la mano se movió demasiado, se reinicia.
            xs = [p[0] for p in self._samples] + [x]
            ys = [p[1] for p in self._samples] + [y]
            if max(xs) - min(xs) > MAX_SPREAD or max(ys) - min(ys) > MAX_SPREAD:
                self._samples.clear()
                self._sample_started = 0.0
        if not self._samples:
            self._sample_started = now
        self._samples.append((x, y))

        elapsed = now - self._sample_started
        self._set_progress(elapsed / HOLD_SECONDS)
        if elapsed >= HOLD_SECONDS:
            self._capture(now)
            return

        self.status_pill.set_state(f"Apunta a: {corner_title}", "light")
        self.status_detail.setText(corner_hint)

    def _capture(self, now: float) -> None:
        xs = [p[0] for p in self._samples]
        ys = [p[1] for p in self._samples]
        point = (statistics.median(xs), statistics.median(ys))
        self._points.append(point)
        self._last_corner = point
        self._samples.clear()
        self._sample_started = 0.0
        self._armed = False
        self._step += 1
        self.stability_bar.setValue(0)
        self.stability_value.setText("0 %")

        if self._step < len(CORNERS):
            self._set_active_row()
            self._flash_text = "¡Esquina capturada! Ahora busca la siguiente."
            self._flash_until = now + 0.9
            self.status_pill.set_state(self._flash_text, "light")
            next_title = CORNERS[self._step][1]
            self.status_detail.setText(f"Siguiente: {next_title.lower()}.")
            return

        self._set_active_row()
        self._finish(now)

    def _finish(self, now: float) -> None:
        self._finished = True
        (tlx, tly), (trx, try_), (brx, bry), (blx, bly) = self._points
        x_min = clamp((tlx + blx) / 2.0, 0.0, 1.0)
        x_max = clamp((trx + brx) / 2.0, 0.0, 1.0)
        y_min = clamp((tly + try_) / 2.0, 0.0, 1.0)
        y_max = clamp((bly + bry) / 2.0, 0.0, 1.0)

        if x_max - x_min < MIN_SPAN or y_max - y_min < MIN_SPAN:
            self._region = None
            self.apply_button.setEnabled(False)
            self.status_pill.set_state("La zona es demasiado pequeña", "error")
            self.status_detail.setText(
                "Acerca un poco más la mano y repite la calibración, o pulsa «Cancelar» "
                "para conservar la zona actual."
            )
            self.summary.setText(
                "No se pudo crear la zona: el ancho o el alto capturados son menores del 5 % "
                "de la vista. Pulsa «Repetir» para intentarlo de nuevo."
            )
            return

        self._region = (x_min, y_min, x_max, y_max)
        self.apply_button.setEnabled(True)
        self.status_pill.set_state("¡Zona lista!", "live")
        self.status_detail.setText(
            "Pulsa «Aplicar zona». El puntero usará esta zona para recorrer toda la pantalla."
        )
        self.summary.setText(
            region_text(self._region)
            + ". Se guardará en tu configuración y podrás recalibrarla cuando quieras."
        )
        _ = now
