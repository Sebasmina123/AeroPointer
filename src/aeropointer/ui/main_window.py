"""Ventana principal (panel de control) de AeroPointer."""

from __future__ import annotations

import time
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QObject, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QColor, QImage
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStyle,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from aeropointer import __version__
from aeropointer.config import AppConfig
from aeropointer.core.gesture_engine import ActionBindings, rebind_actions
from aeropointer.core.keyboard import (
    KeyboardLanguage,
    KeyboardPosition,
    KeyboardPressMode,
    KeyboardSettings,
    KeyboardSize,
    build_layout,
    with_position_preset,
)
from aeropointer.core.types import DragMode, HandMode, HandSide, Trigger
from aeropointer.runtime.controller import RuntimeController, RuntimeSnapshot
from aeropointer.ui.calibration import CalibrationDialog
from aeropointer.ui.hud import HUD
from aeropointer.ui.keyboard_overlay import KeyboardOverlay
from aeropointer.ui.presentation import (
    HOTKEY_LABEL,
    gesture_display,
    mode_pill,
    output_label,
    region_text,
    side_label,
)
from aeropointer.ui.theme import make_app_icon, make_app_pixmap
from aeropointer.ui.widgets import (
    CameraView,
    GestureRow,
    MetricTile,
    StatusPill,
    ToggleSwitch,
    card,
    key_cap,
)
from aeropointer.ui.zone_editor import ZoneEditorDialog

_TRIGGER_LABELS: dict[Trigger, str] = {
    Trigger.PINCH: "Pinza",
    Trigger.SCISSOR: "Tijera (✌️)",
    Trigger.VERTICAL_TAP: "Toque vertical",
    Trigger.INDEX_TAP: "Toque de índice",
    Trigger.TWO_FINGER_TAP: "Toque de dos dedos",
}
_LEFT_TRIGGER_ORDER = (
    Trigger.PINCH,
    Trigger.SCISSOR,
    Trigger.VERTICAL_TAP,
    Trigger.INDEX_TAP,
    Trigger.TWO_FINGER_TAP,
)
_RIGHT_TRIGGER_ORDER = (
    Trigger.TWO_FINGER_TAP,
    Trigger.PINCH,
    Trigger.SCISSOR,
    Trigger.VERTICAL_TAP,
    Trigger.INDEX_TAP,
)
_TRIGGER_ICONS: dict[Trigger, str] = {
    Trigger.PINCH: "🤏",
    Trigger.SCISSOR: "✂️",
    Trigger.VERTICAL_TAP: "👆",
    Trigger.INDEX_TAP: "☝️",
    Trigger.TWO_FINGER_TAP: "✌️",
}
_TRIGGER_CLICK_HINTS: dict[Trigger, str] = {
    Trigger.PINCH: "Pinza pulgar–índice",
    Trigger.SCISSOR: "Con ✌️, separa y junta índice y medio",
    Trigger.VERTICAL_TAP: "Baja y sube el índice en el sitio",
    Trigger.INDEX_TAP: "Pliega y extiende el índice rápido",
    Trigger.TWO_FINGER_TAP: "Con ✌️, ciérralos y vuelve a abrirlos",
}
_TRIGGER_DOUBLE_HINTS: dict[Trigger, str] = {
    Trigger.PINCH: " · doble pinza = doble clic",
    Trigger.SCISSOR: " · doble cierre = doble clic",
    Trigger.VERTICAL_TAP: " · doble toque = doble clic",
    Trigger.INDEX_TAP: " · doble toque = doble clic",
    Trigger.TWO_FINGER_TAP: "",
}


class RuntimeBridge(QObject):
    """Convierte los callbacks del worker (hilo aparte) en señales de Qt."""

    snapshot_received = Signal(object)
    frame_received = Signal(object)

    def handle_snapshot(self, snapshot: RuntimeSnapshot) -> None:
        self.snapshot_received.emit(snapshot)

    def handle_preview(self, preview: np.ndarray) -> None:
        self.frame_received.emit(preview)


class MainWindow(QMainWindow):
    """Panel de control con vista previa, estado, ajustes y guía de gestos."""

    preview_ready = Signal(object)

    def __init__(
        self,
        controller: RuntimeController,
        bridge: RuntimeBridge,
        config: AppConfig,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._bridge = bridge
        self._config = config
        self._snap: RuntimeSnapshot = controller.latest_snapshot()
        self._current_image: QImage | None = None
        self._pending_simulated: bool | None = None
        self._pause_cooldown_until = 0.0
        self._tray: QSystemTrayIcon | None = None
        self._tray_pause_action: QAction | None = None
        self._tray_hud_action: QAction | None = None
        self._tray_keyboard_action: QAction | None = None
        self._tray_voice_action: QAction | None = None
        self._syncing_keyboard = False
        self._tray_hint_shown = False
        self._quitting = False
        self._syncing_actions = False

        self.setWindowTitle("AeroPointer")
        self.setWindowIcon(make_app_icon())
        self.resize(1260, 840)
        self.setMinimumSize(1100, 740)

        self._hud = HUD()
        self._hud.close_requested.connect(self._on_hud_close_requested)
        self._keyboard_overlay = KeyboardOverlay()
        self._keyboard_overlay.geometry_changed.connect(self._on_keyboard_geometry_changed)
        self._keyboard_overlay.close_requested.connect(self._on_keyboard_close_requested)
        self._keyboard_overlay.voice_toggle_requested.connect(
            self._on_keyboard_voice_toggle_requested
        )

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self._refresh_controls)

        self._smoothing_timer = QTimer(self)
        self._smoothing_timer.setSingleShot(True)
        self._smoothing_timer.timeout.connect(self._commit_smoothing)

        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.timeout.connect(self._commit_scroll)

        self._stabilization_timer = QTimer(self)
        self._stabilization_timer.setSingleShot(True)
        self._stabilization_timer.timeout.connect(self._commit_stabilization)

        self._keyboard_timer = QTimer(self)
        self._keyboard_timer.setSingleShot(True)
        self._keyboard_timer.timeout.connect(self._commit_keyboard_sliders)

        self._build_ui()
        self._init_controls_from_config()

        self._bridge.snapshot_received.connect(self.on_snapshot)
        self._bridge.frame_received.connect(self.on_frame)

        self._setup_tray()

        if config.show_hud:
            self._hud.show()
            self._position_hud()
        self.on_snapshot(self._snap)

    # ------------------------------------------------------------------ montaje
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(24, 18, 24, 14)
        root.setSpacing(13)

        root.addLayout(self._build_header())

        body = QHBoxLayout()
        body.setSpacing(16)
        body.addLayout(self._build_left_column(), 1)
        body.addWidget(self._build_right_column())
        root.addLayout(body, 1)

        root.addLayout(self._build_footer())

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(12)
        logo = QLabel()
        logo.setFixedSize(44, 44)
        logo.setPixmap(
            make_app_pixmap(88).scaled(
                44,
                44,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        header.addWidget(logo)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel("AeroPointer")
        title.setProperty("role", "appTitle")
        subtitle = QLabel("Tu mano, tu puntero.")
        subtitle.setProperty("role", "appSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)

        self.mode_pill = StatusPill("Iniciando…", "neutral")
        header.addWidget(self.mode_pill)
        return header

    def _build_left_column(self) -> QVBoxLayout:
        left = QVBoxLayout()
        left.setSpacing(12)

        camera_card, cl = card()
        camera_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        top = QHBoxLayout()
        top.setSpacing(8)
        top_title = QLabel("Vista de cámara")
        top_title.setProperty("role", "cardTitle")
        top.addWidget(top_title)
        top.addStretch(1)
        mirror_note = QLabel("Espejo activado")
        mirror_note.setProperty("role", "small")
        top.addWidget(mirror_note)
        cl.addLayout(top)

        self.camera_view = CameraView(
            "Iniciando cámara…",
            "La vista previa aparecerá en unos segundos.",
            radius=14,
        )
        self.camera_view.setMinimumHeight(280)
        cl.addWidget(self.camera_view, 1)
        left.addWidget(camera_card, 1)

        # Tira de gesto actual
        strip = QFrame()
        strip.setObjectName("gestureStrip")
        strip_layout = QHBoxLayout(strip)
        strip_layout.setContentsMargins(18, 13, 18, 13)
        strip_layout.setSpacing(16)

        gesture_text = QVBoxLayout()
        gesture_text.setSpacing(1)
        self.gesture_title = QLabel("Preparando todo")
        self.gesture_title.setProperty("role", "gestureTitle")
        self.gesture_hint = QLabel("Iniciando…")
        self.gesture_hint.setProperty("role", "gestureHint")
        self.gesture_hint.setWordWrap(True)
        gesture_text.addWidget(self.gesture_title)
        gesture_text.addWidget(self.gesture_hint)
        strip_layout.addLayout(gesture_text, 1)

        self.hold_box = QWidget()
        hold_layout = QVBoxLayout(self.hold_box)
        hold_layout.setContentsMargins(0, 0, 0, 0)
        hold_layout.setSpacing(5)
        self.hold_label = QLabel("Mantén el puño para pausar")
        self.hold_label.setProperty("role", "small")
        self.hold_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.hold_bar = QProgressBar()
        self.hold_bar.setObjectName("holdBar")
        self.hold_bar.setRange(0, 100)
        self.hold_bar.setTextVisible(False)
        self.hold_bar.setFixedWidth(190)
        self.hold_bar.setFixedHeight(8)
        hold_layout.addWidget(self.hold_label, 0, Qt.AlignmentFlag.AlignRight)
        hold_layout.addWidget(self.hold_bar, 0, Qt.AlignmentFlag.AlignRight)
        self.hold_box.hide()
        strip_layout.addWidget(self.hold_box)
        left.addWidget(strip)

        metrics = QHBoxLayout()
        metrics.setSpacing(10)
        self.fps_tile = MetricTile("Rendimiento")
        self.inference_tile = MetricTile("Inferencia")
        self.output_tile = MetricTile("Salida")
        metrics.addWidget(self.fps_tile, 1)
        metrics.addWidget(self.inference_tile, 1)
        metrics.addWidget(self.output_tile, 1)
        left.addLayout(metrics)

        self.fps_warning = QLabel("")
        self.fps_warning.setProperty("role", "warning")
        self.fps_warning.setWordWrap(True)
        self.fps_warning.hide()
        left.addWidget(self.fps_warning)
        return left

    def _build_right_column(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(410)
        scroll.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        # ------------------------------------------------------------ Control
        control_card, ctl = card()
        control_title = QLabel("Control del mouse")
        control_title.setProperty("role", "cardTitle")
        ctl.addWidget(control_title)

        real_row = QHBoxLayout()
        real_row.setSpacing(10)
        real_text = QVBoxLayout()
        real_text.setSpacing(1)
        real_label = QLabel("Control real del mouse")
        real_label.setProperty("role", "controlLabel")
        self.real_hint = QLabel("")
        self.real_hint.setProperty("role", "controlHint")
        self.real_hint.setWordWrap(True)
        real_text.addWidget(real_label)
        real_text.addWidget(self.real_hint)
        real_row.addLayout(real_text, 1)
        self.real_toggle = ToggleSwitch(False)
        self.real_toggle.setToolTip("Activar o desactivar el control real del mouse")
        real_row.addWidget(self.real_toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        ctl.addLayout(real_row)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.pause_button = QPushButton("Pausar")
        self.pause_button.setMinimumHeight(38)
        self.pause_button.clicked.connect(self._on_pause_clicked)
        self.restart_button = QPushButton("Reiniciar cámara")
        self.restart_button.setMinimumHeight(38)
        self.restart_button.clicked.connect(self._on_restart_clicked)
        buttons.addWidget(self.pause_button, 1)
        buttons.addWidget(self.restart_button, 1)
        ctl.addLayout(buttons)

        self.shutdown_button = QPushButton("Cerrar app")
        self.shutdown_button.setMinimumHeight(38)
        self.shutdown_button.setProperty("variant", "danger")
        self.shutdown_button.setToolTip(
            "Cerrar AeroPointer por completo; no se queda en la bandeja del sistema"
        )
        self.shutdown_button.clicked.connect(self._quit_app)
        ctl.addWidget(self.shutdown_button)

        pause_gestures_row = QHBoxLayout()
        pause_gestures_row.setSpacing(10)
        pause_gestures_text = QVBoxLayout()
        pause_gestures_text.setSpacing(1)
        pause_gestures_label = QLabel("Pausar con gestos")
        pause_gestures_label.setProperty("role", "controlLabel")
        pause_gestures_hint = QLabel("Opcional: puño 0,6 s para pausar y palma 0,6 s para reanudar")
        pause_gestures_hint.setProperty("role", "controlHint")
        pause_gestures_hint.setWordWrap(True)
        pause_gestures_text.addWidget(pause_gestures_label)
        pause_gestures_text.addWidget(pause_gestures_hint)
        pause_gestures_row.addLayout(pause_gestures_text, 1)
        self.pause_gestures_toggle = ToggleSwitch(False)
        self.pause_gestures_toggle.setToolTip(
            "Desactivado: la pausa solo se controla desde el botón, la bandeja o el atajo. "
            "Activado: el puño mantenido pausa y la palma mantenida reanuda."
        )
        pause_gestures_row.addWidget(
            self.pause_gestures_toggle, 0, Qt.AlignmentFlag.AlignVCenter
        )
        ctl.addLayout(pause_gestures_row)

        hud_row = QHBoxLayout()
        hud_row.setSpacing(10)
        hud_label = QLabel("HUD flotante")
        hud_label.setProperty("role", "controlLabel")
        hud_hint = QLabel("Vista previa siempre encima")
        hud_hint.setProperty("role", "controlHint")
        hud_row.addWidget(hud_label)
        hud_row.addWidget(hud_hint)
        hud_row.addStretch(1)
        self.hud_toggle = ToggleSwitch(True)
        self.hud_toggle.setToolTip("Mostrar u ocultar el HUD flotante")
        hud_row.addWidget(self.hud_toggle)
        ctl.addLayout(hud_row)
        layout.addWidget(control_card)

        # --------------------------------------------------------------- Manos
        hands_card, hnd = card()
        hands_title = QLabel("Manos")
        hands_title.setProperty("role", "cardTitle")
        hnd.addWidget(hands_title)

        two_row = QHBoxLayout()
        two_row.setSpacing(10)
        two_text = QVBoxLayout()
        two_text.setSpacing(1)
        two_label = QLabel("Modo dos manos")
        two_label.setProperty("role", "controlLabel")
        two_hint = QLabel("Una mano mueve el puntero y la otra hace las acciones")
        two_hint.setProperty("role", "controlHint")
        two_hint.setWordWrap(True)
        two_text.addWidget(two_label)
        two_text.addWidget(two_hint)
        two_row.addLayout(two_text, 1)
        self.two_hands_toggle = ToggleSwitch(False)
        self.two_hands_toggle.setToolTip(
            "Separar el movimiento del puntero y los clics en dos manos distintas"
        )
        two_row.addWidget(self.two_hands_toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        hnd.addLayout(two_row)

        self.pointer_hand_combo = QComboBox()
        self.pointer_hand_combo.setToolTip(
            "Mano que mueve el puntero; la otra hace clic, arrastre y scroll"
        )
        self.pointer_hand_combo.addItem("Derecha", HandSide.RIGHT.value)
        self.pointer_hand_combo.addItem("Izquierda", HandSide.LEFT.value)
        hnd.addLayout(self._combo_row("Mano del puntero", self.pointer_hand_combo))

        self.hands_hint = QLabel("")
        self.hands_hint.setProperty("role", "small")
        self.hands_hint.setWordWrap(True)
        hnd.addWidget(self.hands_hint)
        layout.addWidget(hands_card)

        # ------------------------------------------------------------ Acciones
        actions_card, act = card()
        actions_title = QLabel("Acciones")
        actions_title.setProperty("role", "cardTitle")
        act.addWidget(actions_title)

        self.left_action_combo = QComboBox()
        self.left_action_combo.setToolTip("Gesto que hace clic izquierdo")
        for trigger in _LEFT_TRIGGER_ORDER:
            self.left_action_combo.addItem(_TRIGGER_LABELS[trigger], trigger.value)
        self.left_action_combo.currentIndexChanged.connect(self._on_left_action_changed)
        act.addLayout(self._combo_row("Clic izquierdo", self.left_action_combo))

        self.right_action_combo = QComboBox()
        self.right_action_combo.setToolTip("Gesto que hace clic derecho")
        for trigger in _RIGHT_TRIGGER_ORDER:
            self.right_action_combo.addItem(_TRIGGER_LABELS[trigger], trigger.value)
        self.right_action_combo.currentIndexChanged.connect(self._on_right_action_changed)
        act.addLayout(self._combo_row("Clic derecho", self.right_action_combo))

        self.drag_action_combo = QComboBox()
        self.drag_action_combo.setToolTip("Cómo se mantiene pulsado el botón al arrastrar")
        self.drag_action_combo.currentIndexChanged.connect(self._on_drag_action_changed)
        act.addLayout(self._combo_row("Arrastrar", self.drag_action_combo))

        actions_hint = QLabel("Los cambios se aplican al instante y se guardan.")
        actions_hint.setProperty("role", "small")
        actions_hint.setWordWrap(True)
        act.addWidget(actions_hint)
        layout.addWidget(actions_card)

        # ------------------------------------------------------------ Teclado
        keyboard_card, kbd = card()
        keyboard_title = QLabel("Teclado en pantalla")
        keyboard_title.setProperty("role", "cardTitle")
        kbd.addWidget(keyboard_title)

        kb_gesture_row = QHBoxLayout()
        kb_gesture_row.setSpacing(10)
        kb_gesture_text = QVBoxLayout()
        kb_gesture_text.setSpacing(1)
        kb_gesture_label = QLabel("Abrir con dos puños")
        kb_gesture_label.setProperty("role", "controlLabel")
        kb_gesture_hint = QLabel("Mantén los dos puños 2 s para mostrarlo u ocultarlo")
        kb_gesture_hint.setProperty("role", "controlHint")
        kb_gesture_hint.setWordWrap(True)
        kb_gesture_text.addWidget(kb_gesture_label)
        kb_gesture_text.addWidget(kb_gesture_hint)
        kb_gesture_row.addLayout(kb_gesture_text, 1)
        self.keyboard_gesture_toggle = ToggleSwitch(True)
        self.keyboard_gesture_toggle.setToolTip(
            "Abrir y cerrar el teclado manteniendo los dos puños durante 2 segundos"
        )
        kb_gesture_row.addWidget(self.keyboard_gesture_toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        kbd.addLayout(kb_gesture_row)

        self.keyboard_button = QPushButton("Mostrar teclado")
        self.keyboard_button.setMinimumHeight(36)
        self.keyboard_button.setProperty("variant", "outline")
        self.keyboard_button.setToolTip("Mostrar u ocultar el teclado en pantalla al instante")
        kbd.addWidget(self.keyboard_button)

        self.keyboard_voice_button = QPushButton("🎙 Escuchar")
        self.keyboard_voice_button.setMinimumHeight(36)
        self.keyboard_voice_button.setProperty("variant", "outline")
        self.keyboard_voice_button.setToolTip(
            "Escuchar por el micrófono y escribir lo que hables (reconocimiento en local)"
        )
        kbd.addWidget(self.keyboard_voice_button)
        self.keyboard_voice_status = QLabel("Dictado por voz apagado")
        self.keyboard_voice_status.setProperty("role", "small")
        self.keyboard_voice_status.setWordWrap(True)
        kbd.addWidget(self.keyboard_voice_status)

        self.keyboard_language_combo = QComboBox()
        self.keyboard_language_combo.addItem("Español (España)", KeyboardLanguage.ES_ES.value)
        self.keyboard_language_combo.addItem("Español (Latinoamérica)", KeyboardLanguage.ES_LATAM.value)
        self.keyboard_language_combo.addItem("English (US)", KeyboardLanguage.EN_US.value)
        self.keyboard_language_combo.addItem("English (UK)", KeyboardLanguage.EN_UK.value)
        kbd.addLayout(self._combo_row("Idioma", self.keyboard_language_combo))

        self.keyboard_size_combo = QComboBox()
        self.keyboard_size_combo.addItem("Compacto (menos teclas)", KeyboardSize.COMPACT.value)
        self.keyboard_size_combo.addItem("Estándar", KeyboardSize.STANDARD.value)
        self.keyboard_size_combo.addItem("Extendida (más teclas)", KeyboardSize.EXTENDED.value)
        kbd.addLayout(self._combo_row("Tamaño", self.keyboard_size_combo))

        self.keyboard_position_combo = QComboBox()
        self.keyboard_position_combo.addItem("Inferior centrado", KeyboardPosition.BOTTOM.value)
        self.keyboard_position_combo.addItem("Centro", KeyboardPosition.CENTER.value)
        self.keyboard_position_combo.addItem("Superior centrado", KeyboardPosition.TOP.value)
        self.keyboard_position_combo.addItem("Inferior izquierda", KeyboardPosition.BOTTOM_LEFT.value)
        self.keyboard_position_combo.addItem("Inferior derecha", KeyboardPosition.BOTTOM_RIGHT.value)
        self.keyboard_position_combo.addItem("Superior izquierda", KeyboardPosition.TOP_LEFT.value)
        self.keyboard_position_combo.addItem("Superior derecha", KeyboardPosition.TOP_RIGHT.value)
        self.keyboard_position_combo.addItem("Personalizada", KeyboardPosition.CUSTOM.value)
        kbd.addLayout(self._combo_row("Posición", self.keyboard_position_combo))

        self.keyboard_press_combo = QComboBox()
        self.keyboard_press_combo.addItem("Mantener sobre la tecla", KeyboardPressMode.DWELL.value)
        self.keyboard_press_combo.addItem("Pinza sobre la tecla", KeyboardPressMode.PINCH.value)
        kbd.addLayout(self._combo_row("Pulsar tecla", self.keyboard_press_combo))

        def _keyboard_slider(
            label_text: str, low: int, high: int, suffix: str
        ) -> tuple[QSlider, QLabel, str]:
            top = QHBoxLayout()
            label = QLabel(label_text)
            label.setProperty("role", "controlLabel")
            value = QLabel("")
            value.setProperty("role", "sliderValue")
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            top.addWidget(label)
            top.addStretch(1)
            top.addWidget(value)
            kbd.addLayout(top)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(low, high)
            kbd.addWidget(slider)
            return slider, value, suffix

        self.keyboard_scale_slider, self.keyboard_scale_value, _ = _keyboard_slider("Escala", 60, 160, "%")
        self.keyboard_opacity_slider, self.keyboard_opacity_value, _ = _keyboard_slider("Opacidad", 35, 98, "%")
        self.keyboard_dwell_slider, self.keyboard_dwell_value, _ = _keyboard_slider("Permanencia", 200, 1200, " ms")

        color_row = QHBoxLayout()
        color_row.setSpacing(8)
        color_label = QLabel("Color")
        color_label.setProperty("role", "controlLabel")
        color_row.addWidget(color_label)
        self._keyboard_color_buttons: list[QPushButton] = []
        for color_name, hex_value in (
            ("turquesa", "#38D6BE"),
            ("azul", "#5B9DFF"),
            ("magenta", "#FF5CAA"),
            ("ámbar", "#FFB454"),
            ("verde", "#7BE382"),
        ):
            button = QPushButton("")
            button.setFixedSize(28, 28)
            button.setToolTip(f"Color {color_name} ({hex_value})")
            button.setStyleSheet(
                f"QPushButton {{ background: {hex_value}; border: 2px solid #223041; border-radius: 14px; }}"
            )
            button.clicked.connect(
                lambda _checked=False, value=hex_value: self._on_keyboard_color_changed(value)
            )
            self._keyboard_color_buttons.append(button)
            color_row.addWidget(button)
        self.keyboard_color_label = QLabel("#38D6BE")
        self.keyboard_color_label.setProperty("role", "sliderValue")
        color_row.addWidget(self.keyboard_color_label)
        self.keyboard_color_button = QPushButton("Color…")
        self.keyboard_color_button.setToolTip("Elegir un color personalizado para el teclado")
        color_row.addWidget(self.keyboard_color_button)
        kbd.addLayout(color_row)

        def _keyboard_toggle_row(label_text: str, hint_text: str) -> ToggleSwitch:
            row = QHBoxLayout()
            row.setSpacing(10)
            text = QVBoxLayout()
            text.setSpacing(1)
            label = QLabel(label_text)
            label.setProperty("role", "controlLabel")
            hint = QLabel(hint_text)
            hint.setProperty("role", "controlHint")
            hint.setWordWrap(True)
            text.addWidget(label)
            text.addWidget(hint)
            row.addLayout(text, 1)
            toggle = ToggleSwitch(False)
            row.addWidget(toggle, 0, Qt.AlignmentFlag.AlignVCenter)
            kbd.addLayout(row)
            return toggle

        self.keyboard_lock_toggle = _keyboard_toggle_row(
            "Bloquear posición", "Impide arrastrar o redimensionar el teclado"
        )
        self.keyboard_trails_toggle = _keyboard_toggle_row(
            "Estelas de dedos", "Dibuja la trayectoria de cada punta en el teclado"
        )
        self.keyboard_trails_toggle.set_checked_silently(True)
        self.keyboard_single_finger_toggle = _keyboard_toggle_row(
            "Un solo dedo",
            "Solo escribe el índice de la mano del puntero; el resto de dedos "
            "solo muestran su punto y no pulsan teclas",
        )
        self.keyboard_voice_toggle = _keyboard_toggle_row(
            "Dictado por voz",
            "Permite escuchar con el micrófono y escribir lo que hables "
            "(modelo en local; el audio no se guarda ni se envía)",
        )

        self.keyboard_reset_button = QPushButton("Restablecer teclado")
        self.keyboard_reset_button.setProperty("variant", "ghost")
        kbd.addWidget(self.keyboard_reset_button)

        keyboard_hint = QLabel(
            "Los cambios se aplican al instante. Arrastra el teclado desde su barra "
            "superior y redimensiónalo desde la esquina inferior derecha."
        )
        keyboard_hint.setProperty("role", "small")
        keyboard_hint.setWordWrap(True)
        kbd.addWidget(keyboard_hint)
        layout.addWidget(keyboard_card)

        # ------------------------------------------------------------ Ajustes
        adjust_card, adj = card()
        adjust_title = QLabel("Sensación de uso")
        adjust_title.setProperty("role", "cardTitle")
        adj.addWidget(adjust_title)

        smooth_top = QHBoxLayout()
        smooth_label = QLabel("Suavizado")
        smooth_label.setProperty("role", "controlLabel")
        self.smoothing_value = QLabel("50")
        self.smoothing_value.setProperty("role", "sliderValue")
        self.smoothing_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        smooth_top.addWidget(smooth_label)
        smooth_top.addStretch(1)
        smooth_top.addWidget(self.smoothing_value)
        adj.addLayout(smooth_top)
        self.smoothing_slider = QSlider(Qt.Orientation.Horizontal)
        self.smoothing_slider.setRange(0, 100)
        self.smoothing_slider.setToolTip("Más suavizado reduce el temblor; menos suavizado responde antes.")
        adj.addWidget(self.smoothing_slider)
        smooth_ends = QHBoxLayout()
        reactive = QLabel("Reactivo")
        reactive.setProperty("role", "small")
        stable = QLabel("Estable")
        stable.setProperty("role", "small")
        smooth_ends.addWidget(reactive)
        smooth_ends.addStretch(1)
        smooth_ends.addWidget(stable)
        adj.addLayout(smooth_ends)

        stab_top = QHBoxLayout()
        stab_label = QLabel("Estabilización")
        stab_label.setProperty("role", "controlLabel")
        self.stabilization_value = QLabel("35")
        self.stabilization_value.setProperty("role", "sliderValue")
        self.stabilization_value.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        stab_top.addWidget(stab_label)
        stab_top.addStretch(1)
        stab_top.addWidget(self.stabilization_value)
        adj.addLayout(stab_top)
        self.stabilization_slider = QSlider(Qt.Orientation.Horizontal)
        self.stabilization_slider.setRange(0, 100)
        self.stabilization_slider.setToolTip(
            "Banda muerta que ignora los micro-temblores de la mano sin añadir retraso."
        )
        adj.addWidget(self.stabilization_slider)
        stab_ends = QHBoxLayout()
        stab_low = QLabel("Poco")
        stab_low.setProperty("role", "small")
        stab_high = QLabel("Mucho")
        stab_high.setProperty("role", "small")
        stab_ends.addWidget(stab_low)
        stab_ends.addStretch(1)
        stab_ends.addWidget(stab_high)
        adj.addLayout(stab_ends)

        scroll_top = QHBoxLayout()
        scroll_label = QLabel("Velocidad de scroll")
        scroll_label.setProperty("role", "controlLabel")
        self.scroll_value = QLabel("18")
        self.scroll_value.setProperty("role", "sliderValue")
        self.scroll_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        scroll_top.addWidget(scroll_label)
        scroll_top.addStretch(1)
        scroll_top.addWidget(self.scroll_value)
        adj.addLayout(scroll_top)
        self.scroll_slider = QSlider(Qt.Orientation.Horizontal)
        self.scroll_slider.setRange(6, 36)
        self.scroll_slider.setToolTip("Notchas de rueda por cada movimiento de la mano con tres dedos.")
        adj.addWidget(self.scroll_slider)

        self.region_label = QLabel("")
        self.region_label.setProperty("role", "small")
        self.region_label.setWordWrap(True)
        adj.addWidget(self.region_label)

        adjust_buttons = QHBoxLayout()
        adjust_buttons.setSpacing(8)
        self.calibrate_button = QPushButton("Calibrar zona")
        self.calibrate_button.setProperty("variant", "outline")
        self.calibrate_button.clicked.connect(self._open_calibration)
        self.edit_zone_button = QPushButton("Editar zona")
        self.edit_zone_button.setProperty("variant", "outline")
        self.edit_zone_button.setToolTip("Colocar y redimensionar la zona manualmente")
        self.edit_zone_button.clicked.connect(self._open_zone_editor)
        self.reset_button = QPushButton("Restablecer")
        self.reset_button.setProperty("variant", "ghost")
        self.reset_button.clicked.connect(self._on_reset_clicked)
        adjust_buttons.addWidget(self.calibrate_button, 1)
        adjust_buttons.addWidget(self.edit_zone_button, 1)
        adjust_buttons.addWidget(self.reset_button)
        adj.addLayout(adjust_buttons)
        layout.addWidget(adjust_card)

        # ------------------------------------------------------------ Guía
        guide_card, gd = card()
        guide_title = QLabel("Guía de gestos")
        guide_title.setProperty("role", "cardTitle")
        gd.addWidget(guide_title)
        gd.setSpacing(4)
        self.guide_layout = QVBoxLayout()
        self.guide_layout.setContentsMargins(0, 0, 0, 0)
        self.guide_layout.setSpacing(4)
        gd.addLayout(self.guide_layout)
        self._guide_rows: list[GestureRow] = []
        layout.addWidget(guide_card)
        layout.addStretch(1)

        scroll.setWidget(content)
        return scroll

    @staticmethod
    def _combo_row(label_text: str, combo: QComboBox) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        label = QLabel(label_text)
        label.setProperty("role", "controlLabel")
        label.setMinimumWidth(98)
        row.addWidget(label)
        row.addWidget(combo, 1)
        return row

    def _build_footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(6)
        emergency = QLabel("Emergencia:")
        emergency.setProperty("role", "small")
        footer.addWidget(emergency)
        for part in ("Ctrl", "Alt", "Espacio"):
            footer.addWidget(key_cap(part))
        emergency_hint = QLabel("pausa o reanuda al instante")
        emergency_hint.setProperty("role", "small")
        footer.addWidget(emergency_hint)
        footer.addStretch(1)
        privacy = QLabel(f"◉  Todo se procesa en tu equipo  ·  v{__version__}")
        privacy.setProperty("role", "small")
        footer.addWidget(privacy)
        return footer

    # ------------------------------------------------------------- configuración
    def _init_controls_from_config(self) -> None:
        cfg = self._config
        self.smoothing_slider.blockSignals(True)
        self.smoothing_slider.setValue(cfg.pointer.smoothing)
        self.smoothing_slider.blockSignals(False)
        self.smoothing_value.setText(str(cfg.pointer.smoothing))
        self.smoothing_slider.valueChanged.connect(self._on_smoothing_changed)

        self.stabilization_slider.blockSignals(True)
        self.stabilization_slider.setValue(cfg.pointer.stabilization)
        self.stabilization_slider.blockSignals(False)
        self.stabilization_value.setText(str(cfg.pointer.stabilization))
        self.stabilization_slider.valueChanged.connect(self._on_stabilization_changed)

        self.scroll_slider.blockSignals(True)
        self.scroll_slider.setValue(round(cfg.gesture.scroll_gain))
        self.scroll_slider.blockSignals(False)
        self.scroll_value.setText(str(round(cfg.gesture.scroll_gain)))
        self.scroll_slider.valueChanged.connect(self._on_scroll_changed)

        self.hud_toggle.set_checked_silently(cfg.show_hud)
        self.hud_toggle.toggled.connect(self._on_hud_toggled)
        self.pause_gestures_toggle.set_checked_silently(cfg.gesture.pause_with_gestures)
        self.pause_gestures_toggle.toggled.connect(self._on_pause_gestures_toggled)
        self.real_toggle.toggled.connect(self._on_real_toggled)
        self.two_hands_toggle.toggled.connect(self._on_two_hands_toggled)
        self.pointer_hand_combo.currentIndexChanged.connect(self._on_pointer_hand_changed)
        self._sync_hands_controls()
        self.region_label.setText(region_text(cfg.pointer.active_region))
        self._sync_action_controls()
        self._init_keyboard_controls_from_config()
        self._rebuild_guide()

    # ------------------------------------------------------------- teclado (UI)
    def _init_keyboard_controls_from_config(self) -> None:
        self._sync_keyboard_controls()
        self.keyboard_gesture_toggle.toggled.connect(self._on_keyboard_gesture_toggled)
        self.keyboard_button.clicked.connect(self._on_keyboard_button_clicked)
        self.keyboard_language_combo.currentIndexChanged.connect(
            self._on_keyboard_language_changed
        )
        self.keyboard_size_combo.currentIndexChanged.connect(self._on_keyboard_size_changed)
        self.keyboard_position_combo.currentIndexChanged.connect(
            self._on_keyboard_position_changed
        )
        self.keyboard_press_combo.currentIndexChanged.connect(
            self._on_keyboard_press_mode_changed
        )
        self.keyboard_scale_slider.valueChanged.connect(self._on_keyboard_slider_changed)
        self.keyboard_opacity_slider.valueChanged.connect(self._on_keyboard_slider_changed)
        self.keyboard_dwell_slider.valueChanged.connect(self._on_keyboard_slider_changed)
        self.keyboard_color_button.clicked.connect(self._on_keyboard_custom_color)
        self.keyboard_lock_toggle.toggled.connect(self._on_keyboard_lock_toggled)
        self.keyboard_trails_toggle.toggled.connect(self._on_keyboard_trails_toggled)
        self.keyboard_single_finger_toggle.toggled.connect(
            self._on_keyboard_single_finger_toggled
        )
        self.keyboard_voice_toggle.toggled.connect(self._on_keyboard_voice_toggled)
        self.keyboard_voice_button.clicked.connect(self._on_keyboard_voice_clicked)
        self.keyboard_reset_button.clicked.connect(self._on_keyboard_reset_clicked)

    def _sync_keyboard_controls(self) -> None:
        kb = self._config.keyboard
        self._syncing_keyboard = True
        try:
            self.keyboard_gesture_toggle.set_checked_silently(kb.gesture_enabled)
            for combo, value in (
                (self.keyboard_language_combo, kb.language.value),
                (self.keyboard_size_combo, kb.size.value),
                (self.keyboard_position_combo, kb.position.value),
                (self.keyboard_press_combo, kb.press_mode.value),
            ):
                combo.blockSignals(True)
                try:
                    index = combo.findData(value)
                    if index >= 0:
                        combo.setCurrentIndex(index)
                finally:
                    combo.blockSignals(False)
            for slider, slider_value in (
                (self.keyboard_scale_slider, round(kb.scale * 100)),
                (self.keyboard_opacity_slider, kb.opacity),
                (self.keyboard_dwell_slider, kb.dwell_ms),
            ):
                slider.blockSignals(True)
                try:
                    slider.setValue(int(slider_value))
                finally:
                    slider.blockSignals(False)
            self.keyboard_scale_value.setText(f"{round(kb.scale * 100)} %")
            self.keyboard_opacity_value.setText(f"{kb.opacity} %")
            self.keyboard_dwell_value.setText(f"{kb.dwell_ms} ms")
            self.keyboard_color_label.setText(kb.accent)
            self.keyboard_lock_toggle.set_checked_silently(kb.lock_position)
            self.keyboard_trails_toggle.set_checked_silently(kb.show_trails)
            self.keyboard_single_finger_toggle.set_checked_silently(kb.single_finger)
            self.keyboard_voice_toggle.set_checked_silently(kb.voice_enabled)
            self.keyboard_button.setText(
                "Ocultar teclado" if self._snap.keyboard_open else "Mostrar teclado"
            )
        finally:
            self._syncing_keyboard = False

    def _apply_keyboard_settings(self, settings: KeyboardSettings) -> None:
        self._controller.set_keyboard_settings(settings)
        self._config = self._controller.config
        self._sync_keyboard_controls()
        self._rebuild_guide()

    def _keyboard_combo_value(self, combo: QComboBox) -> str:
        data = combo.currentData()
        return str(data) if data else ""

    def _on_keyboard_gesture_toggled(self, checked: bool) -> None:
        if self._syncing_keyboard:
            return
        self._apply_keyboard_settings(replace(self._config.keyboard, gesture_enabled=checked))

    def _on_keyboard_button_clicked(self) -> None:
        self._controller.toggle_keyboard()
        self._refresh_timer.start(300)

    def _on_keyboard_close_requested(self) -> None:
        self._controller.set_keyboard_open(False)
        self._refresh_timer.start(300)

    def _on_keyboard_voice_toggle_requested(self) -> None:
        # Clic en el mini botón de micrófono del propio teclado (mouse real).
        self._controller.toggle_voice()
        self._refresh_timer.start(300)

    def _on_keyboard_geometry_changed(self, anchor_x: float, anchor_y: float, scale: float) -> None:
        self._controller.set_keyboard_anchor(anchor_x, anchor_y, scale)
        self._config = self._controller.config
        self._sync_keyboard_controls()

    def _on_keyboard_language_changed(self, _index: int) -> None:
        if self._syncing_keyboard:
            return
        try:
            language = KeyboardLanguage(self._keyboard_combo_value(self.keyboard_language_combo))
        except ValueError:
            return
        self._apply_keyboard_settings(replace(self._config.keyboard, language=language))

    def _on_keyboard_size_changed(self, _index: int) -> None:
        if self._syncing_keyboard:
            return
        try:
            size = KeyboardSize(self._keyboard_combo_value(self.keyboard_size_combo))
        except ValueError:
            return
        self._apply_keyboard_settings(replace(self._config.keyboard, size=size))

    def _on_keyboard_position_changed(self, _index: int) -> None:
        if self._syncing_keyboard:
            return
        try:
            preset = KeyboardPosition(self._keyboard_combo_value(self.keyboard_position_combo))
        except ValueError:
            return
        if preset is KeyboardPosition.CUSTOM:
            return
        screen = QApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else None
        screen_aspect = (area.width() / area.height()) if area is not None and area.height() > 0 else 16 / 9
        kb = self._config.keyboard
        layout = build_layout(kb.language, kb.size, self._snap.keyboard_layer, self._snap.keyboard_shifted)
        self._apply_keyboard_settings(with_position_preset(kb, preset, screen_aspect, layout.aspect()))

    def _on_keyboard_press_mode_changed(self, _index: int) -> None:
        if self._syncing_keyboard:
            return
        try:
            mode = KeyboardPressMode(self._keyboard_combo_value(self.keyboard_press_combo))
        except ValueError:
            return
        self._apply_keyboard_settings(replace(self._config.keyboard, press_mode=mode))

    def _on_keyboard_slider_changed(self, _value: int) -> None:
        if self._syncing_keyboard:
            return
        self.keyboard_scale_value.setText(f"{self.keyboard_scale_slider.value()} %")
        self.keyboard_opacity_value.setText(f"{self.keyboard_opacity_slider.value()} %")
        self.keyboard_dwell_value.setText(f"{self.keyboard_dwell_slider.value()} ms")
        self._keyboard_timer.start(180)

    def _commit_keyboard_sliders(self) -> None:
        self._apply_keyboard_settings(
            replace(
                self._config.keyboard,
                scale=self.keyboard_scale_slider.value() / 100.0,
                opacity=self.keyboard_opacity_slider.value(),
                dwell_ms=self.keyboard_dwell_slider.value(),
            )
        )

    def _on_keyboard_color_changed(self, value: str) -> None:
        self._apply_keyboard_settings(replace(self._config.keyboard, accent=value.upper()))

    def _on_keyboard_custom_color(self) -> None:
        chosen = QColorDialog.getColor(
            QColor(self._config.keyboard.accent), self, "Color del teclado"
        )
        if chosen.isValid():
            self._on_keyboard_color_changed(chosen.name().upper())

    def _on_keyboard_lock_toggled(self, checked: bool) -> None:
        if self._syncing_keyboard:
            return
        self._apply_keyboard_settings(replace(self._config.keyboard, lock_position=checked))

    def _on_keyboard_trails_toggled(self, checked: bool) -> None:
        if self._syncing_keyboard:
            return
        self._apply_keyboard_settings(replace(self._config.keyboard, show_trails=checked))

    def _on_keyboard_single_finger_toggled(self, checked: bool) -> None:
        if self._syncing_keyboard:
            return
        self._apply_keyboard_settings(replace(self._config.keyboard, single_finger=checked))

    def _on_keyboard_voice_toggled(self, checked: bool) -> None:
        if self._syncing_keyboard:
            return
        self._apply_keyboard_settings(replace(self._config.keyboard, voice_enabled=checked))
        if not checked:
            self._controller.set_voice_listening(False)

    def _on_keyboard_voice_clicked(self) -> None:
        self._controller.toggle_voice()
        self._refresh_timer.start(300)

    def _on_keyboard_reset_clicked(self) -> None:
        self._controller.reset_keyboard_settings()
        self._config = self._controller.config
        self._sync_keyboard_controls()
        self._rebuild_guide()

    # ------------------------------------------------------------------ bandeja
    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(make_app_icon(), self)
        tray.setToolTip("AeroPointer")

        menu = QMenu()
        open_action = menu.addAction("Abrir panel")
        open_action.triggered.connect(self._show_window)
        self._tray_pause_action = menu.addAction("Pausar")
        self._tray_pause_action.triggered.connect(self._on_pause_clicked)
        self._tray_hud_action = menu.addAction("Mostrar HUD")
        self._tray_hud_action.setCheckable(True)
        self._tray_hud_action.setChecked(self._config.show_hud)
        self._tray_hud_action.triggered.connect(self._on_tray_hud_toggled)
        self._tray_keyboard_action = menu.addAction("Teclado en pantalla")
        self._tray_keyboard_action.setCheckable(True)
        self._tray_keyboard_action.setChecked(self._config.keyboard.gesture_enabled)
        self._tray_keyboard_action.triggered.connect(self._on_tray_keyboard_toggled)
        self._tray_voice_action = menu.addAction("Dictado por voz")
        self._tray_voice_action.setCheckable(True)
        self._tray_voice_action.triggered.connect(self._on_tray_voice_toggled)
        menu.addSeparator()
        quit_action = menu.addAction("Salir")
        quit_action.triggered.connect(self._quit_app)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show_window()

    def _on_tray_hud_toggled(self, checked: bool) -> None:
        self.hud_toggle.set_checked_silently(checked)
        self._apply_hud_visibility(checked)

    def _on_tray_keyboard_toggled(self, checked: bool) -> None:
        self._controller.set_keyboard_open(checked)
        self._refresh_timer.start(300)

    def _on_tray_voice_toggled(self, checked: bool) -> None:
        self._controller.set_voice_listening(checked)
        self._refresh_timer.start(300)

    def _show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_app(self) -> None:
        self._quitting = True
        self._controller.shutdown()
        self._hud.close()
        self._keyboard_overlay.close()
        if self._tray is not None:
            self._tray.hide()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def shutdown(self) -> None:
        """Llamado al salir de la aplicación."""
        self._controller.shutdown()
        self._hud.close()
        self._keyboard_overlay.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        tray_available = self._tray is not None and self._tray.isVisible()
        if self._quitting or not tray_available:
            self._quitting = True
            self._controller.shutdown()
            self._hud.close()
            self._keyboard_overlay.close()
            super().closeEvent(event)
            return
        event.ignore()
        self.hide()
        if not self._tray_hint_shown and self._tray is not None:
            self._tray_hint_shown = True
            self._tray.showMessage(
                "AeroPointer sigue activo",
                "El panel se ocultó en la bandeja del sistema. El HUD flotante permanece visible.",
                QSystemTrayIcon.MessageIcon.Information,
                3500,
            )

    # ----------------------------------------------------------- señales runtime
    def on_frame(self, preview_bgr: np.ndarray) -> None:
        try:
            height, width = preview_bgr.shape[:2]
            image = QImage(
                preview_bgr.data,
                width,
                height,
                int(preview_bgr.strides[0]),
                QImage.Format.Format_BGR888,
            ).copy()
        except Exception:
            return
        self._current_image = image
        self.camera_view.set_image(image)
        self._hud.set_frame(image)
        self.preview_ready.emit(image)

    def on_snapshot(self, snapshot: RuntimeSnapshot) -> None:
        self._snap = snapshot
        mode = snapshot.mode
        label, tone = mode_pill(snapshot)
        self.mode_pill.set_state(label, tone)

        info = gesture_display(snapshot)
        self.gesture_title.setText(info.title)
        self.gesture_hint.setText(info.hint)
        if info.hold_text:
            self.hold_box.show()
            self.hold_label.setText(info.hold_text)
            self._set_property(self.hold_bar, "tone", info.hold_tone)
            self.hold_bar.setValue(round(info.hold_progress * 100))
            self._repolish(self.hold_bar)
        else:
            self.hold_box.hide()

        # Vista previa / placeholder
        if mode == "loading":
            self._current_image = None
            detail = (
                "La primera vez se descarga el modelo de manos (unos 8 MB)."
                if "Descargando" in (snapshot.notice or "")
                else ""
            )
            self.camera_view.set_placeholder(snapshot.notice or "Iniciando…", detail)
        elif mode == "error":
            self._current_image = None
            self.camera_view.set_placeholder(
                "No se pudo iniciar la cámara",
                f"{snapshot.error}\n\nComprueba que la webcam esté conectada y libre, y pulsa «Reiniciar cámara».",
            )
        elif not snapshot.running:
            self._current_image = None
            self.camera_view.set_placeholder(
                "Cámara detenida",
                "Pulsa «Reiniciar cámara» para volver a empezar.",
            )

        # Interruptor de control real (sincronizado sin pisar una solicitud pendiente)
        if self._pending_simulated is not None and (
            snapshot.simulated == self._pending_simulated
            or snapshot.error is not None
            or (not snapshot.running and not snapshot.loading)
        ):
            self._pending_simulated = None
        if self._pending_simulated is None:
            desired = not snapshot.simulated
            if self.real_toggle.isChecked() != desired:
                self.real_toggle.set_checked_silently(desired)
        self.real_toggle.setEnabled(
            snapshot.running and not snapshot.loading and self._pending_simulated is None
        )

        if self._pending_simulated is False:
            hint = "Activando control real…"
            hint_state = "pending"
        elif self._pending_simulated is True:
            hint = "Volviendo a simulación…"
            hint_state = "pending"
        elif snapshot.error and not snapshot.running:
            hint = "Sin conexión con la cámara."
            hint_state = "error"
        elif snapshot.simulated:
            hint = "Desactivado = simulación segura. El mouse no se mueve."
            hint_state = "idle"
        else:
            hint = f"Activo: tu mano controla el mouse. Emergencia: {HOTKEY_LABEL}."
            hint_state = "live"
        self.real_hint.setText(hint)
        self._set_property(self.real_hint, "state", hint_state)

        # Botones
        now = time.monotonic()
        can_control = snapshot.running and not snapshot.loading and snapshot.error is None
        self.pause_button.setText("Reanudar" if snapshot.paused else "Pausar")
        style = self.style()
        if style is not None:
            pixmap = style.standardIcon(
                QStyle.StandardPixmap.SP_MediaPlay if snapshot.paused else QStyle.StandardPixmap.SP_MediaPause
            )
            self.pause_button.setIcon(pixmap)
            self.pause_button.setIconSize(QSize(14, 14))
        self.pause_button.setEnabled(can_control and now >= self._pause_cooldown_until)
        self.restart_button.setEnabled(not snapshot.loading)
        self.calibrate_button.setEnabled(can_control)
        self.edit_zone_button.setEnabled(can_control)
        self.keyboard_button.setText(
            "Ocultar teclado" if snapshot.keyboard_open else "Mostrar teclado"
        )
        self.keyboard_button.setEnabled(can_control)
        if snapshot.voice_state == "listening":
            self.keyboard_voice_button.setText("⏹ Detener escucha")
            status = (
                f"Escuchando: «{snapshot.voice_partial}»"
                if snapshot.voice_partial
                else (snapshot.voice_status or "Te escucho. Habla cerca del micrófono.")
            )
        elif snapshot.voice_state == "starting":
            self.keyboard_voice_button.setText("Preparando…")
            status = snapshot.voice_status or "Preparando el micrófono…"
        elif snapshot.voice_state == "error":
            self.keyboard_voice_button.setText("🎙 Reintentar escucha")
            status = snapshot.voice_status or "El dictado por voz falló."
        else:
            self.keyboard_voice_button.setText("🎙 Escuchar")
            status = "Dictado por voz apagado"
        self.keyboard_voice_status.setText(status)
        self.keyboard_voice_button.setEnabled(
            can_control
            and snapshot.keyboard.voice_enabled
            and self._config.keyboard.voice_enabled
        )

        # Métricas
        if snapshot.running:
            self.fps_tile.set_value(f"{snapshot.fps:.0f} FPS" if snapshot.fps > 0.5 else "—")
            self.inference_tile.set_value(f"{snapshot.inference_ms:.1f} ms")
            self.output_tile.set_value(output_label(snapshot))
        else:
            self.fps_tile.set_value("—")
            self.inference_tile.set_value("—")
            self.output_tile.set_value(output_label(snapshot))

        if (
            snapshot.running
            and not snapshot.loading
            and snapshot.fps > 0.5
            and snapshot.fps < 15.0
        ):
            self.fps_warning.setText(
                f"⚠ Cámara lenta ({snapshot.fps:.0f} FPS): el puntero puede ir a tirones. "
                "Cierra otras aplicaciones o baja la resolución de la cámara."
            )
            self.fps_warning.show()
        else:
            self.fps_warning.hide()

        self.region_label.setText(region_text(snapshot.active_region))

        # Bandeja
        if self._tray_pause_action is not None:
            self._tray_pause_action.setText("Reanudar" if snapshot.paused else "Pausar")
        if self._tray_hud_action is not None:
            self._tray_hud_action.setChecked(self.hud_toggle.isChecked())
        if self._tray_keyboard_action is not None:
            self._tray_keyboard_action.setChecked(snapshot.keyboard_open)
        if self._tray_voice_action is not None:
            self._tray_voice_action.setChecked(snapshot.voice_state == "listening")

        self._keyboard_overlay.update_snapshot(snapshot)
        self._hud.update_snapshot(snapshot)

    @staticmethod
    def _set_property(widget: QWidget, name: str, value: object) -> None:
        if widget.property(name) != value:
            widget.setProperty(name, value)
            style = widget.style()
            if style is not None:
                style.unpolish(widget)
                style.polish(widget)
            widget.update()

    @staticmethod
    def _repolish(widget: QWidget) -> None:
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)
        widget.update()

    # -------------------------------------------------------------- interacciones
    def _refresh_controls(self) -> None:
        self.on_snapshot(self._snap)

    def _on_pause_clicked(self) -> None:
        self._pause_cooldown_until = time.monotonic() + 0.28
        self.pause_button.setEnabled(False)
        self._controller.toggle_pause()
        self._refresh_timer.start(300)

    def _on_pause_gestures_toggled(self, checked: bool) -> None:
        self._controller.set_pause_with_gestures(checked)
        self._config = self._controller.config
        self._rebuild_guide()

    def _on_restart_clicked(self) -> None:
        self._pending_simulated = None
        self._current_image = None
        self.camera_view.set_placeholder("Reiniciando cámara…", "Puede tardar unos segundos.")
        self._hud.preview.set_placeholder("Reiniciando cámara…", "")
        self.pause_button.setEnabled(False)
        self.calibrate_button.setEnabled(False)
        self.edit_zone_button.setEnabled(False)
        self._controller.restart()

    def _on_real_toggled(self, checked: bool) -> None:
        if not checked:
            self._pending_simulated = True
            self.real_toggle.setEnabled(False)
            self._controller.set_simulated(True)
            return

        box = QMessageBox(self)
        box.setWindowTitle("Activar control real del mouse")
        box.setIcon(QMessageBox.Icon.Information)
        box.setText("¿Quieres que tu mano empiece a controlar el mouse?")
        box.setInformativeText(
            "Mientras esté activo, tus gestos moverán el cursor y harán clic en las aplicaciones "
            "que tengas abiertas.\n\n"
            f"Para detenerlo al instante pulsa {HOTKEY_LABEL}, o desactiva el interruptor "
            "«Control real del mouse» en este panel.\n\n"
            "Si es tu primera vez, prueba antes el modo simulación y calibra tu zona."
        )
        activate = box.addButton("Activar control real", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() is not activate:
            self.real_toggle.set_checked_silently(False)
            return
        # El interruptor activado significa "control real" → simulated=False.
        self._pending_simulated = False
        self.real_toggle.setEnabled(False)
        self.real_hint.setText("Activando control real…")
        self._set_property(self.real_hint, "state", "pending")
        self._controller.set_simulated(False)

    def _on_smoothing_changed(self, value: int) -> None:
        self.smoothing_value.setText(str(value))
        self._smoothing_timer.start(180)

    def _commit_smoothing(self) -> None:
        self._controller.set_smoothing(self.smoothing_slider.value())
        self._config = self._controller.config

    def _on_stabilization_changed(self, value: int) -> None:
        self.stabilization_value.setText(str(value))
        self._stabilization_timer.start(180)

    def _commit_stabilization(self) -> None:
        self._controller.set_stabilization(self.stabilization_slider.value())
        self._config = self._controller.config

    def _on_scroll_changed(self, value: int) -> None:
        self.scroll_value.setText(str(value))
        self._scroll_timer.start(180)

    def _commit_scroll(self) -> None:
        self._controller.set_scroll_gain(float(self.scroll_slider.value()))
        self._config = self._controller.config

    def _on_reset_clicked(self) -> None:
        self._controller.reset_pointer_settings()
        self._config = self._controller.config
        self.smoothing_slider.blockSignals(True)
        self.smoothing_slider.setValue(self._config.pointer.smoothing)
        self.smoothing_slider.blockSignals(False)
        self.smoothing_value.setText(str(self._config.pointer.smoothing))
        self.stabilization_slider.blockSignals(True)
        self.stabilization_slider.setValue(self._config.pointer.stabilization)
        self.stabilization_slider.blockSignals(False)
        self.stabilization_value.setText(str(self._config.pointer.stabilization))
        self.scroll_slider.blockSignals(True)
        self.scroll_slider.setValue(round(self._config.gesture.scroll_gain))
        self.scroll_slider.blockSignals(False)
        self.scroll_value.setText(str(round(self._config.gesture.scroll_gain)))
        self.region_label.setText(region_text(self._config.pointer.active_region))

    # ------------------------------------------------------------------ manos
    def _sync_hands_controls(self) -> None:
        cfg = self._config
        self.two_hands_toggle.set_checked_silently(cfg.two_hands)
        self.pointer_hand_combo.blockSignals(True)
        try:
            index = self.pointer_hand_combo.findData(cfg.pointer_hand.value)
            if index >= 0:
                self.pointer_hand_combo.setCurrentIndex(index)
        finally:
            self.pointer_hand_combo.blockSignals(False)
        self.pointer_hand_combo.setEnabled(cfg.two_hands)
        pointer = side_label(cfg.pointer_hand)
        action = side_label(cfg.action_hand)
        if cfg.two_hands:
            self.hands_hint.setText(
                f"La mano {pointer} mueve el puntero · la {action} hace clic, "
                "arrastre y scroll."
            )
        else:
            self.hands_hint.setText(
                "Una sola mano mueve y hace clic. Actívalo para separar las tareas."
            )

    def _on_two_hands_toggled(self, checked: bool) -> None:
        mode = HandMode.TWO_HANDS if checked else HandMode.SINGLE
        self._controller.set_hand_mode(mode)
        self._config = self._controller.config
        self._sync_hands_controls()
        self._rebuild_guide()

    def _on_pointer_hand_changed(self, index: int) -> None:
        if index < 0:
            return
        data = self.pointer_hand_combo.itemData(index)
        if not data:
            return
        try:
            side = HandSide(str(data))
        except ValueError:
            return
        self._controller.set_pointer_hand(side)
        self._config = self._controller.config
        self._sync_hands_controls()
        self._rebuild_guide()

    # ---------------------------------------------------------- acciones / guía
    def _sync_action_controls(self) -> None:
        actions = self._config.actions
        self._syncing_actions = True
        try:
            left_index = self.left_action_combo.findData(actions.left_click.value)
            if left_index >= 0:
                self.left_action_combo.setCurrentIndex(left_index)
            right_index = self.right_action_combo.findData(actions.right_click.value)
            if right_index >= 0:
                self.right_action_combo.setCurrentIndex(right_index)

            self.drag_action_combo.clear()
            if actions.left_click is Trigger.PINCH:
                self.drag_action_combo.addItem("Pinza (automático)", DragMode.PINCH.value)
                self.drag_action_combo.setEnabled(False)
            else:
                self.drag_action_combo.addItem("Índice plegado", DragMode.INDEX_HOLD.value)
                self.drag_action_combo.addItem("Ninguno", DragMode.NONE.value)
                self.drag_action_combo.setEnabled(True)
                drag_index = self.drag_action_combo.findData(actions.drag.value)
                if drag_index >= 0:
                    self.drag_action_combo.setCurrentIndex(drag_index)
        finally:
            self._syncing_actions = False

    def _apply_actions(self, actions: ActionBindings) -> None:
        self._controller.set_actions(actions)
        self._config = self._controller.config
        self._sync_action_controls()
        self._rebuild_guide()

    def _on_left_action_changed(self, index: int) -> None:
        if self._syncing_actions or index < 0:
            return
        data = self.left_action_combo.itemData(index)
        if not data:
            return
        self._apply_actions(rebind_actions(self._config.actions, left_click=Trigger(str(data))))

    def _on_right_action_changed(self, index: int) -> None:
        if self._syncing_actions or index < 0:
            return
        data = self.right_action_combo.itemData(index)
        if not data:
            return
        self._apply_actions(rebind_actions(self._config.actions, right_click=Trigger(str(data))))

    def _on_drag_action_changed(self, index: int) -> None:
        if self._syncing_actions or index < 0 or not self.drag_action_combo.isEnabled():
            return
        data = self.drag_action_combo.itemData(index)
        if not data:
            return
        self._apply_actions(rebind_actions(self._config.actions, drag=DragMode(str(data))))

    def _guide_entries(self) -> list[tuple[str, str, str]]:
        actions = self._config.actions
        left = actions.left_click
        right = actions.right_click
        left_hint = _TRIGGER_CLICK_HINTS[left] + _TRIGGER_DOUBLE_HINTS[left]
        two_hands = self._config.two_hands
        pointer = side_label(self._config.pointer_hand)
        action = side_label(self._config.action_hand)
        move_hint = "Solo el índice extendido"
        drag_pinch = "Mantén la pinza y mueve la mano"
        drag_fold = "Pliega el índice, mueve y extiéndelo"
        right_hint = _TRIGGER_CLICK_HINTS[right]
        scroll_hint = "Tres dedos · mueve arriba o abajo"
        if self._config.gesture.pause_with_gestures:
            pause_icon = "✊"
            pause_title = "Pausa / reanudar"
            pause_hint = "Puño 0,6 s para pausar · palma 0,6 s para volver"
        else:
            pause_icon = "⏸️"
            pause_title = "Pausa"
            pause_hint = "Botón «Pausar», bandeja o Ctrl + Alt + Espacio"
        if two_hands:
            move_hint = f"Solo el índice extendido con la mano {pointer}"
            left_hint = f"Con la mano {action}: {left_hint}"
            drag_pinch = f"Con la mano {action}: {drag_pinch[0].lower()}{drag_pinch[1:]}"
            drag_fold = f"Con la mano {action}: {drag_fold[0].lower()}{drag_fold[1:]}"
            right_hint = f"Con la mano {action}: {right_hint[0].lower()}{right_hint[1:]}"
            scroll_hint = f"Con la mano {action}: {scroll_hint[0].lower()}{scroll_hint[1:]}"
            if self._config.gesture.pause_with_gestures:
                pause_hint = f"Con la mano {action}: {pause_hint[0].lower()}{pause_hint[1:]}"
        entries: list[tuple[str, str, str]] = [
            ("☝️", "Mover puntero", move_hint),
            (_TRIGGER_ICONS[left], "Clic izquierdo", left_hint),
        ]
        if actions.drag is DragMode.PINCH:
            entries.append(("🤏", "Arrastrar", drag_pinch))
        elif actions.drag is DragMode.INDEX_HOLD:
            entries.append(("☝️", "Arrastrar", drag_fold))
        entries.extend(
            [
                (_TRIGGER_ICONS[right], "Clic derecho", right_hint),
                ("🖐️", "Scroll", scroll_hint),
            ]
        )
        if self._config.keyboard.gesture_enabled:
            entries.append(
                (
                    "⌨️",
                    "Teclado y voz",
                    "Dos puños 2 s para el teclado · un dedo para escribir · 🎙 dictado por voz",
                )
            )
        entries.append((pause_icon, pause_title, pause_hint))
        return entries

    def _rebuild_guide(self) -> None:
        while self.guide_layout.count():
            item = self.guide_layout.takeAt(0)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._guide_rows = []
        for icon, title, hint in self._guide_entries():
            row = GestureRow(icon, title, hint)
            self.guide_layout.addWidget(row)
            self._guide_rows.append(row)

    # ------------------------------------------------------------------- HUD
    def _on_hud_toggled(self, checked: bool) -> None:
        self._apply_hud_visibility(checked)

    def _apply_hud_visibility(self, visible: bool) -> None:
        if visible:
            self._hud.update_snapshot(self._snap)
            if self._current_image is not None:
                self._hud.set_frame(self._current_image)
            self._position_hud()
            self._hud.show()
            self._hud.raise_()
        else:
            self._hud.hide()
        self._controller.set_show_hud(visible)
        self._config = self._controller.config
        if self._tray_hud_action is not None:
            self._tray_hud_action.setChecked(visible)

    def _on_hud_close_requested(self) -> None:
        self.hud_toggle.set_checked_silently(False)
        self._apply_hud_visibility(False)

    def _position_hud(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self._hud.adjustSize()
        x = area.right() - self._hud.width() - 18
        y = area.top() + 24
        self._hud.move(QPoint(max(area.left(), x), y))

    # ---------------------------------------------------------- calibración
    def _open_calibration(self) -> None:
        snapshot = self._snap
        if not snapshot.running or snapshot.loading:
            return
        dialog = CalibrationDialog(self._controller, self)
        self._controller.set_calibration_mode(True)
        try:
            result = dialog.exec()
        finally:
            self._controller.set_calibration_mode(False)
        if result == QDialog.DialogCode.Accepted and dialog.region is not None:
            self._controller.set_active_region(dialog.region)
            self._config = self._controller.config
            self.region_label.setText(region_text(dialog.region))

    def _open_zone_editor(self) -> None:
        snapshot = self._snap
        if not snapshot.running or snapshot.loading:
            return
        self._controller.set_calibration_mode(True)
        try:
            dialog = ZoneEditorDialog(self._controller, self)
            result = dialog.exec()
            if result == QDialog.DialogCode.Accepted:
                self._controller.set_active_region(dialog.region)
                self._config = self._controller.config
                self.region_label.setText(region_text(dialog.region))
        finally:
            self._controller.set_preview_region(None)
            self._controller.set_calibration_mode(False)
