"""HUD flotante siempre visible con la vista previa y el gesto actual."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from aeropointer.runtime.controller import RuntimeSnapshot
from aeropointer.ui.presentation import HOTKEY_LABEL, gesture_display, mode_pill
from aeropointer.ui.widgets import CameraView, StatusPill


class HUD(QWidget):
    """Panel compacto, sin marco y siempre encima. Se arrastra desde el fondo."""

    close_requested = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("AeroPointer HUD")
        self.setFixedWidth(348)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(0)

        card = QFrame()
        card.setObjectName("hudCard")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(38)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(0, 0, 0, 180))
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(9)

        top = QHBoxLayout()
        top.setSpacing(8)
        title = QLabel("AeroPointer")
        title.setProperty("role", "hudTitle")
        self.mode_pill = StatusPill("Iniciando…", "neutral")
        close_button = QPushButton("×")
        close_button.setObjectName("hudClose")
        close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        close_button.setToolTip("Ocultar el HUD")
        close_button.clicked.connect(self.close_requested.emit)
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(self.mode_pill)
        top.addWidget(close_button)
        layout.addLayout(top)

        self.preview = CameraView("Iniciando cámara…", "", radius=12)
        self.preview.setFixedHeight(166)
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.preview)

        self.gesture_title = QLabel("Preparando todo")
        self.gesture_title.setProperty("role", "hudGesture")
        layout.addWidget(self.gesture_title)

        self.gesture_hint = QLabel("Iniciando…")
        self.gesture_hint.setProperty("role", "hudHint")
        self.gesture_hint.setWordWrap(True)
        self.gesture_hint.setMinimumHeight(30)
        layout.addWidget(self.gesture_hint)

        self.hold_box = QWidget()
        hold_layout = QVBoxLayout(self.hold_box)
        hold_layout.setContentsMargins(0, 0, 0, 0)
        hold_layout.setSpacing(4)
        self.hold_label = QLabel("")
        self.hold_label.setProperty("role", "hudHint")
        self.hold_bar = QProgressBar()
        self.hold_bar.setObjectName("holdBar")
        self.hold_bar.setRange(0, 100)
        self.hold_bar.setTextVisible(False)
        self.hold_bar.setFixedHeight(6)
        hold_layout.addWidget(self.hold_label)
        hold_layout.addWidget(self.hold_bar)
        self.hold_box.hide()
        layout.addWidget(self.hold_box)

        footer = QHBoxLayout()
        footer.setSpacing(4)
        hotkey = QLabel(f"{HOTKEY_LABEL}: pausa")
        hotkey.setProperty("role", "small")
        drag_hint = QLabel("Arrastra este panel")
        drag_hint.setProperty("role", "small")
        footer.addWidget(hotkey)
        footer.addStretch(1)
        footer.addWidget(drag_hint)
        layout.addLayout(footer)

        self.adjustSize()

    def update_snapshot(self, snapshot: RuntimeSnapshot) -> None:
        label, tone = mode_pill(snapshot)
        self.mode_pill.set_state(label, tone)

        info = gesture_display(snapshot)
        self.gesture_title.setText(info.title)
        self.gesture_hint.setText(info.hint)

        if info.hold_text:
            self.hold_box.show()
            self.hold_label.setText(info.hold_text)
            self.hold_bar.setProperty("tone", info.hold_tone)
            self.hold_bar.setValue(round(info.hold_progress * 100))
            style = self.hold_bar.style()
            if style is not None:
                style.unpolish(self.hold_bar)
                style.polish(self.hold_bar)
        else:
            self.hold_box.hide()

        if snapshot.loading or not snapshot.running:
            self.preview.set_placeholder(info.title, info.hint if snapshot.error else "")
        elif snapshot.error:
            self.preview.set_placeholder("Aviso", snapshot.error)

    def set_frame(self, image: QImage) -> None:
        self.preview.set_image(image)

    def showEvent(self, event: object) -> None:
        super().showEvent(event)  # type: ignore[arg-type]
        self.adjustSize()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
        super().mousePressEvent(event)
