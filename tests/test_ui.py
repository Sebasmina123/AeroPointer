from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QObject, QPointF, Qt, Signal
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from aeropointer.config import AppConfig, load_config
from aeropointer.core.keyboard import (
    FingerPoint,
    KeyboardLanguage,
    KeyboardPosition,
    KeyboardSize,
)
from aeropointer.core.types import DragMode, Gesture, HandMode, HandSide, HoldAction, Trigger
from aeropointer.runtime.controller import CalibrationProbe, RuntimeController, RuntimeSnapshot
from aeropointer.ui import calibration as calibration_module
from aeropointer.ui.calibration import CalibrationDialog
from aeropointer.ui.hud import HUD
from aeropointer.ui.main_window import MainWindow, RuntimeBridge
from aeropointer.ui.theme import apply_theme, make_app_icon, make_app_pixmap
from aeropointer.ui.zone_editor import ZoneCanvas, ZoneEditorDialog


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    apply_theme(app)
    return app


# --------------------------------------------------------------------- tema
def test_theme_pixmap_and_icon_are_generated(qapp: QApplication) -> None:
    pixmap = make_app_pixmap(128)
    assert not pixmap.isNull()
    assert pixmap.width() == 128
    icon = make_app_icon()
    assert not icon.isNull()
    assert not icon.pixmap(64, 64).isNull()
    assert "QPushButton" in qapp.styleSheet()


# ---------------------------------------------------------------------- HUD
def test_hud_updates_snapshot(qapp: QApplication) -> None:
    hud = HUD()
    try:
        hud.show()
        snap = RuntimeSnapshot(
            running=True,
            loading=False,
            simulated=True,
            hand_present=True,
            gesture=Gesture.SCROLL,
            scroll_direction=-1,
        )
        hud.update_snapshot(snap)
        qapp.processEvents()
        assert hud.mode_pill.text() == "Simulación"
        assert hud.gesture_title.text() == "Scroll ↓"
        assert hud.hold_box.isHidden()

        paused = replace(
            snap,
            paused=True,
            gesture=Gesture.PAUSED,
            hold_action=HoldAction.RESUME,
            hold_progress=0.5,
            pause_with_gestures=True,
        )
        hud.update_snapshot(paused)
        qapp.processEvents()
        assert hud.mode_pill.text() == "En pausa"
        assert not hud.hold_box.isHidden()
        assert hud.hold_bar.value() == 50

        # Sin pausa por gestos, la pausa no muestra barra de palma.
        paused_control = replace(
            snap, paused=True, gesture=Gesture.PAUSED, hand_present=False
        )
        hud.update_snapshot(paused_control)
        qapp.processEvents()
        assert hud.mode_pill.text() == "En pausa"
        assert hud.hold_box.isHidden()
        assert "Reanudar" in hud.gesture_hint.text()

        hud.update_snapshot(RuntimeSnapshot(running=False, loading=False, error="Sin cámara"))
        qapp.processEvents()
        assert hud.mode_pill.text() == "Sin conexión"
    finally:
        hud.close()


# ------------------------------------------------------------- ventana principal
def test_main_window_builds_and_reacts_to_snapshots(
    qapp: QApplication, tmp_path: Path
) -> None:
    config = AppConfig()
    config.pointer.smoothing = 60
    config.gesture = replace(config.gesture, scroll_gain=22.0)
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    bridge = RuntimeBridge()
    window = MainWindow(controller, bridge, config)
    try:
        assert window.real_toggle.isChecked() is False
        assert window.hud_toggle.isChecked() is True
        assert window.pause_gestures_toggle.isChecked() is False
        assert window.shutdown_button.text() == "Cerrar app"
        assert window.shutdown_button.isEnabled() is True
        assert "por completo" in window.shutdown_button.toolTip()
        assert window.keyboard_gesture_toggle.isChecked() is True
        assert window.keyboard_button.text() == "Mostrar teclado"
        assert window.keyboard_language_combo.currentData() == KeyboardLanguage.ES_ES.value
        assert window.keyboard_size_combo.currentData() == KeyboardSize.STANDARD.value
        assert window.keyboard_scale_slider.value() == 100
        assert window.keyboard_opacity_slider.value() == 82
        assert window.keyboard_dwell_slider.value() == 450
        assert window.keyboard_single_finger_toggle.isChecked() is True
        assert window.keyboard_voice_toggle.isChecked() is True
        assert window.keyboard_voice_button.text() == "🎙 Escuchar"
        assert window._keyboard_overlay.isHidden()
        assert window._hud.isVisible() is True
        assert window.smoothing_slider.value() == 60
        assert window.smoothing_value.text() == "60"
        assert window.stabilization_slider.value() == 35
        assert window.stabilization_value.text() == "35"
        assert window.scroll_slider.value() == 22
        assert window.scroll_value.text() == "22"
        assert "18" in window.region_label.text() and "82" in window.region_label.text()
        assert window.left_action_combo.currentData() == Trigger.PINCH.value
        assert window.right_action_combo.currentData() == Trigger.TWO_FINGER_TAP.value
        assert window.drag_action_combo.currentData() == DragMode.PINCH.value
        assert window.drag_action_combo.isEnabled() is False
        assert len(window._guide_rows) == 7
        assert window._guide_rows[-2].title_label.text() == "Teclado y voz"
        # Por defecto la guía indica cómo pausar desde los controles, no con señas.
        assert window._guide_rows[-1].title_label.text() == "Pausa"
        assert "Ctrl + Alt + Espacio" in window._guide_rows[-1].hint_label.text()
        assert "puño" not in window._guide_rows[-1].hint_label.text().lower()

        loading = RuntimeSnapshot(
            running=False, loading=True, notice="Abriendo la cámara…", simulated=True
        )
        window.on_snapshot(loading)
        qapp.processEvents()
        assert window.mode_pill.text() == "Iniciando…"
        assert window.real_toggle.isEnabled() is False
        assert window.calibrate_button.isEnabled() is False
        # El cierre definitivo debe estar disponible incluso al cargar o fallar.
        assert window.shutdown_button.isEnabled() is True

        live = RuntimeSnapshot(
            running=True,
            loading=False,
            notice="",
            simulated=False,
            gesture=Gesture.MOVE,
            hand_present=True,
            fps=30.0,
            inference_ms=8.5,
            pointer_norm=(0.4, 0.5),
            active_region=(0.2, 0.2, 0.8, 0.8),
        )
        window.on_snapshot(live)
        qapp.processEvents()
        assert window.mode_pill.text() == "En vivo"
        assert window.real_toggle.isChecked() is True
        assert window.real_toggle.isEnabled() is True
        assert window.gesture_title.text() == "Mover puntero"
        assert window.fps_tile._value.text() == "30 FPS"
        assert window.inference_tile._value.text() == "8.5 ms"
        assert window.output_tile._value.text() == "Mouse real"
        assert window.hold_box.isHidden()
        assert window.fps_warning.isHidden()
        assert "20" in window.region_label.text()
        assert window._hud.mode_pill.text() == "En vivo"
        assert window._hud.gesture_title.text() == "Mover puntero"

        hold = replace(
            live,
            simulated=True,
            gesture=Gesture.NEUTRAL,
            hold_action=HoldAction.PAUSE,
            hold_progress=0.5,
        )
        window.on_snapshot(hold)
        qapp.processEvents()
        assert not window.hold_box.isHidden()
        assert window.hold_label.text() == "Mantén el puño para pausar"
        assert window.hold_bar.value() == 50
        assert not window._hud.hold_box.isHidden()
        assert window._hud.hold_bar.value() == 50
        assert window.real_toggle.isChecked() is False

        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        frame[:, :, 2] = 200  # canal rojo en BGR
        window.on_frame(frame)
        qapp.processEvents()
        assert window._current_image is not None
        assert not window._current_image.isNull()
        assert window._current_image.width() == 640
        assert window._current_image.height() == 360
        assert window._current_image.pixelColor(10, 10).red() == 200

        paused = replace(
            hold,
            paused=True,
            gesture=Gesture.PAUSED,
            hold_action=None,
            hand_present=False,
        )
        window.on_snapshot(paused)
        qapp.processEvents()
        assert window.pause_button.text() == "Reanudar"
        assert window.mode_pill.text() == "En pausa"
        assert window.gesture_title.text() == "En pausa"
        assert "Reanudar" in window.gesture_hint.text()
        assert window.hold_box.isHidden()
        window._hud.update_snapshot(paused)
        assert window._hud.mode_pill.text() == "En pausa"

        error = RuntimeSnapshot(
            running=False, loading=False, error="No se pudo abrir la cámara 0", simulated=True
        )
        window.on_snapshot(error)
        qapp.processEvents()
        assert window.mode_pill.text() == "Sin conexión"
        assert window.output_tile._value.text() == "Sin salida"
        assert window.real_toggle.isEnabled() is False
        assert window.calibrate_button.isEnabled() is False
    finally:
        window.shutdown()
        window._hud.close()


def test_main_window_sliders_commit_to_config(
    qapp: QApplication, tmp_path: Path
) -> None:
    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    bridge = RuntimeBridge()
    window = MainWindow(controller, bridge, config)
    try:
        window.smoothing_slider.setValue(85)
        assert window.smoothing_value.text() == "85"
        window._commit_smoothing()
        assert controller.config.pointer.smoothing == 85

        window.scroll_slider.setValue(30)
        assert window.scroll_value.text() == "30"
        window._commit_scroll()
        assert controller.config.gesture.scroll_gain == 30.0

        window._on_reset_clicked()
        assert window.smoothing_slider.value() == 50
        assert window.stabilization_slider.value() == 35
        assert window.stabilization_value.text() == "35"
        assert window.scroll_slider.value() == 18
        assert window.scroll_value.text() == "18"
        assert "18" in window.region_label.text()

        window.stabilization_slider.setValue(70)
        assert window.stabilization_value.text() == "70"
        window._commit_stabilization()
        assert controller.config.pointer.stabilization == 70
        window._on_reset_clicked()
        assert window.stabilization_slider.value() == 35

        window._apply_hud_visibility(False)
        assert window._hud.isVisible() is False
        assert controller.config.show_hud is False
        window._apply_hud_visibility(True)
        assert window._hud.isVisible() is True
        assert controller.config.show_hud is True
    finally:
        window.shutdown()
        window._hud.close()


def test_main_window_pause_button_toggles_controller(
    qapp: QApplication, tmp_path: Path
) -> None:
    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    bridge = RuntimeBridge()
    window = MainWindow(controller, bridge, config)
    try:
        live = RuntimeSnapshot(running=True, loading=False, simulated=True)
        window.on_snapshot(live)
        window._on_pause_clicked()
        assert window.pause_button.isEnabled() is False
        assert controller._pause_ops  # se encoló la orden de pausa
        qapp.processEvents()
    finally:
        window.shutdown()
        window._hud.close()


def test_main_window_close_button_quits_app_completely(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    bridge = RuntimeBridge()
    window = MainWindow(controller, bridge, config)
    calls: list[str] = []

    def fake_quit(self: QApplication) -> None:
        calls.append("app.quit")

    monkeypatch.setattr(controller, "shutdown", lambda: calls.append("controller.shutdown"))
    monkeypatch.setattr(QApplication, "quit", fake_quit)
    try:
        window._hud.show()
        window.shutdown_button.click()
        qapp.processEvents()

        assert calls == ["controller.shutdown", "app.quit"]
        assert window._quitting is True
        assert window._hud.isHidden()
    finally:
        window.shutdown()
        window._hud.close()


def test_main_window_pause_gestures_toggle_updates_config_and_guide(
    qapp: QApplication, tmp_path: Path
) -> None:
    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    bridge = RuntimeBridge()
    window = MainWindow(controller, bridge, config)
    try:
        pause_row = window._guide_rows[-1]
        assert pause_row.title_label.text() == "Pausa"
        assert "Ctrl + Alt + Espacio" in pause_row.hint_label.text()

        # Activar la pausa opcional por gestos la guarda y actualiza la guía.
        window.pause_gestures_toggle.setChecked(True)
        qapp.processEvents()
        assert controller.config.gesture.pause_with_gestures is True
        assert load_config(tmp_path / "config.json").gesture.pause_with_gestures is True
        pause_row = window._guide_rows[-1]
        assert pause_row.title_label.text() == "Pausa / reanudar"
        pause_text = pause_row.hint_label.text().lower()
        assert "puño" in pause_text and "palma" in pause_text

        # Desactivarla vuelve a dejar la pausa solo en los controles.
        window.pause_gestures_toggle.setChecked(False)
        qapp.processEvents()
        assert controller.config.gesture.pause_with_gestures is False
        assert load_config(tmp_path / "config.json").gesture.pause_with_gestures is False
        pause_row = window._guide_rows[-1]
        assert pause_row.title_label.text() == "Pausa"
        assert "Ctrl + Alt + Espacio" in pause_row.hint_label.text()
    finally:
        window.shutdown()
        window._hud.close()


def test_main_window_keyboard_controls_update_config_guide_and_overlay(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    bridge = RuntimeBridge()
    window = MainWindow(controller, bridge, config)
    try:
        live = RuntimeSnapshot(running=True, loading=False, simulated=True, hand_present=True)
        window.on_snapshot(live)
        qapp.processEvents()
        assert window.keyboard_button.isEnabled() is True

        window.keyboard_language_combo.setCurrentIndex(
            window.keyboard_language_combo.findData(KeyboardLanguage.EN_US.value)
        )
        window.keyboard_size_combo.setCurrentIndex(
            window.keyboard_size_combo.findData(KeyboardSize.COMPACT.value)
        )
        qapp.processEvents()
        assert controller.config.keyboard.language is KeyboardLanguage.EN_US
        assert controller.config.keyboard.size is KeyboardSize.COMPACT

        window.keyboard_position_combo.setCurrentIndex(
            window.keyboard_position_combo.findData(KeyboardPosition.CENTER.value)
        )
        qapp.processEvents()
        assert controller.config.keyboard.position is KeyboardPosition.CENTER

        window.keyboard_scale_slider.setValue(125)
        window.keyboard_opacity_slider.setValue(64)
        window.keyboard_dwell_slider.setValue(700)
        window._commit_keyboard_sliders()
        saved = load_config(tmp_path / "config.json").keyboard
        assert saved.scale == 1.25
        assert saved.opacity == 64
        assert saved.dwell_ms == 700

        window._keyboard_color_buttons[2].click()
        qapp.processEvents()
        assert controller.config.keyboard.accent == "#FF5CAA"
        assert window.keyboard_color_label.text() == "#FF5CAA"

        window.keyboard_lock_toggle.setChecked(True)
        window.keyboard_trails_toggle.setChecked(False)
        window.keyboard_single_finger_toggle.setChecked(False)
        qapp.processEvents()
        assert controller.config.keyboard.lock_position is True
        assert controller.config.keyboard.show_trails is False
        assert controller.config.keyboard.single_finger is False

        # El botón manual encola la apertura en el controlador.
        window.keyboard_button.click()
        qapp.processEvents()
        assert list(controller._keyboard_ops) == ["toggle"]

        # Con el teclado abierto, el overlay se muestra y guarda los puntos;
        # al cerrarse vuelve a ocultarse.
        point = FingerPoint(
            side=HandSide.RIGHT,
            finger="index",
            camera_x=0.5,
            camera_y=0.5,
            screen_x=0.5,
            screen_y=0.7,
            key_id="char:a",
            dwell_progress=0.4,
        )
        opened = replace(
            live,
            keyboard_open=True,
            keyboard_rect=(0.19, 0.5, 0.62, 0.4),
            finger_points=(point,),
            keyboard_highlight="char:a",
            keyboard_highlight_progress=0.4,
        )
        window.on_snapshot(opened)
        qapp.processEvents()
        assert not window._keyboard_overlay.isHidden()
        assert window._keyboard_overlay._points == (point,)
        assert window.keyboard_button.text() == "Ocultar teclado"

        # El mini botón de micrófono del overlay se pulsa con el mouse real.
        voice_calls: list[str] = []
        monkeypatch.setattr(
            controller, "toggle_voice", lambda: voice_calls.append("toggle")
        )
        mic_center = window._keyboard_overlay._mic_rect().center()
        window._keyboard_overlay.mousePressEvent(
            _mouse_event(QEvent.Type.MouseButtonPress, mic_center)
        )
        qapp.processEvents()
        assert voice_calls == ["toggle"]

        window.on_snapshot(live)
        qapp.processEvents()
        assert window._keyboard_overlay.isHidden()
        assert window._keyboard_overlay._points == ()

        # Desactivar el gesto retira la fila de la guía.
        rows_before = len(window._guide_rows)
        window.keyboard_gesture_toggle.setChecked(False)
        qapp.processEvents()
        assert controller.config.keyboard.gesture_enabled is False
        assert len(window._guide_rows) == rows_before - 1

        window.keyboard_voice_toggle.setChecked(False)
        qapp.processEvents()
        assert controller.config.keyboard.voice_enabled is False
        window.on_snapshot(live)
        qapp.processEvents()
        assert window.keyboard_voice_button.isEnabled() is False

        window.keyboard_reset_button.click()
        qapp.processEvents()
        assert controller.config.keyboard.gesture_enabled is True
        assert controller.config.keyboard.single_finger is True
        assert controller.config.keyboard.voice_enabled is True
        assert controller.config.keyboard.scale == 1.0
        assert len(window._guide_rows) == rows_before
    finally:
        window.shutdown()
        window._hud.close()
        window._keyboard_overlay.close()


def test_real_toggle_requires_confirmation_and_requests_correct_mode(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    bridge = RuntimeBridge()
    window = MainWindow(controller, bridge, config)
    try:
        live = RuntimeSnapshot(running=True, loading=False, simulated=True)
        window.on_snapshot(live)
        assert window.real_toggle.isChecked() is False
        assert window.real_toggle.isEnabled() is True

        # 1) El usuario pulsa el interruptor, pero cancela el aviso.
        monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
        monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: None)
        window.real_toggle.setChecked(True)
        qapp.processEvents()
        assert window.real_toggle.isChecked() is False
        assert controller._desired_simulated is True  # sigue en simulación
        assert window._pending_simulated is None

        # 2) El usuario confirma: se pide control real (simulated=False).
        def accept_exec(self: QMessageBox) -> int:
            for button in self.buttons():
                if self.buttonRole(button) == QMessageBox.ButtonRole.AcceptRole:
                    self._test_accept_button = button
            return 0

        monkeypatch.setattr(QMessageBox, "exec", accept_exec)
        monkeypatch.setattr(
            QMessageBox, "clickedButton", lambda self: getattr(self, "_test_accept_button", None)
        )
        window.on_snapshot(live)
        window.real_toggle.setChecked(True)
        qapp.processEvents()
        assert controller._desired_simulated is False
        assert window._pending_simulated is False
        assert window.real_toggle.isEnabled() is False
        assert window.real_hint.text() == "Activando control real…"

        # Llega el estado real: el interruptor queda sincronizado y activo.
        window.on_snapshot(RuntimeSnapshot(running=True, loading=False, simulated=False))
        qapp.processEvents()
        assert window._pending_simulated is None
        assert window.real_toggle.isChecked() is True
        assert window.real_toggle.isEnabled() is True
        assert "Activo" in window.real_hint.text()

        # 3) Desactivar el interruptor vuelve a simulación sin preguntar.
        window.real_toggle.setChecked(False)
        qapp.processEvents()
        assert controller._desired_simulated is True
        assert window._pending_simulated is True
        window.on_snapshot(RuntimeSnapshot(running=True, loading=False, simulated=True))
        qapp.processEvents()
        assert window.real_toggle.isChecked() is False
        assert window.real_toggle.isEnabled() is True
        assert "simulación" in window.real_hint.text().lower()
    finally:
        window.shutdown()
        window._hud.close()


def test_main_window_actions_combos_update_config_and_guide(
    qapp: QApplication, tmp_path: Path
) -> None:
    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    bridge = RuntimeBridge()
    window = MainWindow(controller, bridge, config)
    try:
        # La tijera es una opción de clic izquierdo y actualiza la guía.
        window.left_action_combo.setCurrentIndex(
            window.left_action_combo.findData(Trigger.SCISSOR.value)
        )
        qapp.processEvents()
        actions = controller.config.actions
        assert actions.left_click is Trigger.SCISSOR
        assert actions.right_click is Trigger.TWO_FINGER_TAP
        assert window.drag_action_combo.isEnabled() is True
        assert window.drag_action_combo.currentData() == DragMode.INDEX_HOLD.value
        assert "separa y junta" in window._guide_rows[1].hint_label.text().lower()
        assert "doble cierre" in window._guide_rows[1].hint_label.text().lower()

        # Cambiar el clic izquierdo a toque vertical habilita el arrastre con
        # índice plegado o ninguno (sin opción de pinza).
        window.left_action_combo.setCurrentIndex(
            window.left_action_combo.findData(Trigger.VERTICAL_TAP.value)
        )
        qapp.processEvents()
        actions = controller.config.actions
        assert actions.left_click is Trigger.VERTICAL_TAP
        assert actions.right_click is Trigger.TWO_FINGER_TAP
        assert window.drag_action_combo.isEnabled() is True
        assert window.drag_action_combo.currentData() == DragMode.INDEX_HOLD.value
        assert window.drag_action_combo.findData(DragMode.PINCH.value) == -1
        assert window.guide_layout.count() == 7
        assert "baja y sube" in window._guide_rows[1].hint_label.text().lower()

        # Cambiar el arrastre a ninguno elimina la fila de arrastre de la guía.
        window.drag_action_combo.setCurrentIndex(
            window.drag_action_combo.findData(DragMode.NONE.value)
        )
        qapp.processEvents()
        assert controller.config.actions.drag is DragMode.NONE
        assert window.guide_layout.count() == 6

        # Elegir un disparador que ya usa el clic derecho los intercambia.
        window.left_action_combo.setCurrentIndex(
            window.left_action_combo.findData(Trigger.TWO_FINGER_TAP.value)
        )
        qapp.processEvents()
        actions = controller.config.actions
        assert actions.left_click is Trigger.TWO_FINGER_TAP
        assert actions.right_click is Trigger.VERTICAL_TAP
        assert window.right_action_combo.currentData() == Trigger.VERTICAL_TAP.value

        # Volver al clic izquierdo con pinza fuerza el arrastre con pinza.
        window.left_action_combo.setCurrentIndex(
            window.left_action_combo.findData(Trigger.PINCH.value)
        )
        qapp.processEvents()
        actions = controller.config.actions
        assert actions.left_click is Trigger.PINCH
        assert actions.drag is DragMode.PINCH
        assert window.drag_action_combo.isEnabled() is False
        assert window.drag_action_combo.currentData() == DragMode.PINCH.value
        assert controller.config.actions == actions

        # Cambiar solo el clic derecho no rompe la unicidad de disparadores.
        window.right_action_combo.setCurrentIndex(
            window.right_action_combo.findData(Trigger.INDEX_TAP.value)
        )
        qapp.processEvents()
        assert controller.config.actions.right_click is Trigger.INDEX_TAP
    finally:
        window.shutdown()
        window._hud.close()


def test_main_window_fps_warning_and_zone_editor_button(
    qapp: QApplication, tmp_path: Path
) -> None:
    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    bridge = RuntimeBridge()
    window = MainWindow(controller, bridge, config)
    try:
        live = RuntimeSnapshot(running=True, loading=False, simulated=True, fps=10.0)
        window.on_snapshot(live)
        qapp.processEvents()
        assert not window.fps_warning.isHidden()
        assert "10 FPS" in window.fps_warning.text()
        assert window.edit_zone_button.isEnabled() is True

        window.on_snapshot(replace(live, fps=30.0))
        qapp.processEvents()
        assert window.fps_warning.isHidden()

        window.on_snapshot(RuntimeSnapshot(running=False, loading=False))
        qapp.processEvents()
        assert window.edit_zone_button.isEnabled() is False
    finally:
        window.shutdown()
        window._hud.close()


# ------------------------------------------------------------------ calibración
def _drive_calibration(
    dialog: CalibrationDialog,
    probe_box: dict[str, CalibrationProbe],
    clock: dict[str, float],
    corners: list[tuple[float, float]],
) -> None:
    def point_to(x: float, y: float, pointing: bool = True) -> None:
        probe_box["probe"] = CalibrationProbe(
            hand_present=True, index_tip=(x, y), pointing=pointing
        )

    t = 102.0
    for i, (x, y) in enumerate(corners):
        point_to(x, y)
        clock["now"] = t
        dialog._tick()  # arma y empieza a muestrear
        assert dialog._armed is True
        assert dialog._step == i

        clock["now"] = t + 0.1
        point_to(x + 0.01, y - 0.01)
        dialog._tick()
        assert dialog._step == i
        assert dialog.stability_bar.value() > 0

        clock["now"] = t + 0.7
        point_to(x - 0.01, y + 0.01)
        dialog._tick()
        assert dialog._step == i + 1
        t = clock["now"] + 1.0  # deja pasar el destello y da tiempo a alejarse


def _make_dialog(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[CalibrationDialog, dict[str, CalibrationProbe], dict[str, float], list[bool]]:
    controller = RuntimeController(AppConfig(), config_file=tmp_path / "config.json")
    clock = {"now": 100.0}
    probe_box = {"probe": CalibrationProbe()}
    mode_calls: list[bool] = []
    monkeypatch.setattr(calibration_module.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(controller, "get_probe", lambda: probe_box["probe"])
    monkeypatch.setattr(controller, "set_calibration_mode", lambda active: mode_calls.append(active))
    dialog = CalibrationDialog(controller, QObject())
    dialog._timer.stop()
    return dialog, probe_box, clock, mode_calls


def test_calibration_dialog_captures_four_corners(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dialog, probe_box, clock, mode_calls = _make_dialog(monkeypatch, tmp_path)
    try:
        # Durante el periodo de gracia no se muestrea nada.
        dialog._tick()
        assert dialog._samples == []
        assert dialog._step == 0
        assert dialog._rows[0]._state == "active"

        # Sin mano detectada se avisa y no avanza.
        clock["now"] = 102.0
        dialog._tick()
        assert "No se detecta" in dialog.status_pill.text()
        assert dialog._step == 0

        # Con la mano en pinza (no apuntando) tampoco se captura.
        probe_box["probe"] = CalibrationProbe(
            hand_present=True, index_tip=(0.25, 0.25), pointing=False
        )
        dialog._tick()
        assert "índice" in dialog.status_pill.text()
        assert dialog._step == 0

        # Movimiento inestable: la muestra se reinicia.
        probe_box["probe"] = CalibrationProbe(
            hand_present=True, index_tip=(0.25, 0.25), pointing=True
        )
        dialog._tick()
        assert dialog._armed is True
        clock["now"] = 102.2
        probe_box["probe"] = CalibrationProbe(
            hand_present=True, index_tip=(0.45, 0.25), pointing=True
        )
        dialog._tick()
        assert dialog._step == 0
        assert dialog.stability_bar.value() == 0

        corners = [(0.25, 0.25), (0.8, 0.25), (0.8, 0.8), (0.25, 0.8)]
        _drive_calibration(dialog, probe_box, clock, corners)
        assert dialog._finished is True
        assert dialog._region is not None
        assert dialog._region == pytest.approx((0.25, 0.25, 0.8, 0.8), abs=0.01)
        assert dialog.apply_button.isEnabled() is True
        assert all(row._state == "done" for row in dialog._rows)
        assert "Zona activa" in dialog.summary.text()

        dialog._apply()
        assert dialog.result() == CalibrationDialog.DialogCode.Accepted
        assert dialog.region == dialog._region
        assert mode_calls == [False]
    finally:
        dialog.close()


def test_calibration_dialog_rejects_tiny_region(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dialog, probe_box, clock, _ = _make_dialog(monkeypatch, tmp_path)
    try:
        corners = [(0.48, 0.48), (0.52, 0.48), (0.52, 0.52), (0.48, 0.52)]
        _drive_calibration(dialog, probe_box, clock, corners)
        assert dialog._region is None
        assert dialog.region is None
        assert dialog.apply_button.isEnabled() is False
        assert "demasiado pequeña" in dialog.status_pill.text()
        assert "Repetir" in dialog.summary.text()

        # Repetir vuelve al primer paso y limpia el estado.
        dialog._reset()
        assert dialog._step == 0
        assert dialog._rows[0]._state == "active"
        assert dialog._samples == []
        assert dialog._region is None
    finally:
        dialog.close()


# --------------------------------------------------------------- editor de zona
def _mouse_event(
    event_type: QEvent.Type,
    pos: QPointF,
    *,
    button: Qt.MouseButton = Qt.MouseButton.LeftButton,
    buttons: Qt.MouseButton = Qt.MouseButton.LeftButton,
) -> QMouseEvent:
    return QMouseEvent(
        event_type,
        pos,
        pos,
        button,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )


def test_zone_canvas_handles_drag_resize_and_move(qapp: QApplication) -> None:
    canvas = ZoneCanvas((0.2, 0.2, 0.8, 0.8))
    canvas.resize(800, 600)
    image = QImage(640, 360, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.darkGray)
    canvas.set_image(image)
    qapp.processEvents()
    changes: list[tuple[float, float, float, float]] = []
    canvas.region_changed.connect(changes.append)

    # El lienzo de la imagen mantiene el aspecto 16:9 dentro del widget.
    rect = canvas.image_rect()
    assert rect.width() == pytest.approx(800.0)
    assert rect.height() == pytest.approx(450.0)
    assert rect.top() == pytest.approx(75.0)

    # Arrastrar el tirador derecho hacia la izquierda reduce el ancho.
    right = next(
        point
        for index, point in enumerate(canvas._handle_points())
        if index == 5  # lateral derecho
    )
    canvas.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, right))
    canvas.mouseMoveEvent(
        _mouse_event(QEvent.Type.MouseMove, QPointF(right.x() - 160, right.y()))
    )
    canvas.mouseReleaseEvent(
        _mouse_event(
            QEvent.Type.MouseButtonRelease,
            QPointF(right.x() - 160, right.y()),
            buttons=Qt.MouseButton.NoButton,
        )
    )
    assert changes
    assert canvas.region[0] == pytest.approx(0.2)
    assert canvas.region[2] == pytest.approx(0.6, abs=0.01)

    # Arrastrar desde el interior mueve toda la zona sin cambiar su tamaño.
    before = canvas.region
    center = canvas._to_widget((before[0] + before[2]) / 2, (before[1] + before[3]) / 2)
    canvas.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, center))
    canvas.mouseMoveEvent(
        _mouse_event(QEvent.Type.MouseMove, QPointF(center.x() + 80, center.y() + 45))
    )
    canvas.mouseReleaseEvent(
        _mouse_event(
            QEvent.Type.MouseButtonRelease,
            QPointF(center.x() + 80, center.y() + 45),
            buttons=Qt.MouseButton.NoButton,
        )
    )
    moved = canvas.region
    assert moved[0] - before[0] == pytest.approx(80.0 / 800.0, abs=0.01)
    assert moved[1] - before[1] == pytest.approx(45.0 / 450.0, abs=0.01)
    assert moved[2] - moved[0] == pytest.approx(before[2] - before[0], abs=0.01)
    assert moved[3] - moved[1] == pytest.approx(before[3] - before[1], abs=0.01)

    # El redimensionado respeta el mínimo del 5 % y los límites 0 a 100 %.
    top_left = canvas._handle_points()[0]
    canvas.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, top_left))
    canvas.mouseMoveEvent(
        _mouse_event(QEvent.Type.MouseMove, QPointF(top_left.x() + 5000, top_left.y() + 5000))
    )
    canvas.mouseReleaseEvent(
        _mouse_event(
            QEvent.Type.MouseButtonRelease,
            QPointF(top_left.x() + 5000, top_left.y() + 5000),
            buttons=Qt.MouseButton.NoButton,
        )
    )
    x0, y0, x1, y1 = canvas.region
    assert x1 - x0 == pytest.approx(0.05, abs=0.001)
    assert y1 - y0 == pytest.approx(0.05, abs=0.001)
    assert x0 <= x1 and y0 <= y1

    # El pintado con imagen y sin imagen no debe lanzar errores.
    assert not canvas.grab().isNull()
    canvas.set_image(None)
    assert not canvas.grab().isNull()


def test_zone_editor_dialog_preview_apply_reset_and_cancel(
    qapp: QApplication, tmp_path: Path
) -> None:
    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    previews: list[tuple[float, float, float, float] | None] = []
    original_set_preview = controller.set_preview_region

    def spy_preview(region: tuple[float, float, float, float] | None) -> None:
        previews.append(region)
        original_set_preview(region)

    controller.set_preview_region = spy_preview  # type: ignore[method-assign]

    class FrameSource(QObject):
        preview_ready = Signal(object)

        def __init__(self) -> None:
            super().__init__()
            self._current_image: QImage | None = None

    source = FrameSource()
    dialog = ZoneEditorDialog(controller, source)
    try:
        # Estado inicial sincronizado con la configuración y vista previa activa.
        assert dialog.x1_spin.value() == pytest.approx(18.0)
        assert dialog.x2_spin.value() == pytest.approx(82.0)
        assert dialog.y1_spin.value() == pytest.approx(14.0)
        assert dialog.y2_spin.value() == pytest.approx(78.0)
        assert previews[-1] == (0.18, 14 / 100, 0.82, 0.78)
        assert dialog.warning_label.isHidden() is True
        assert "64 %" in dialog.size_label.text()

        # Una imagen nueva se envía al lienzo.
        image = QImage(640, 360, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.black)
        source.preview_ready.emit(image)
        qapp.processEvents()
        assert dialog.canvas._image is image

        # X1 no puede acercarse a menos del 5 % de X2: se recorta a 77 %.
        dialog.x1_spin.setValue(90.0)
        assert dialog.x1_spin.value() == pytest.approx(77.0)
        assert dialog.x2_spin.value() == pytest.approx(82.0)
        assert dialog.region[0] == pytest.approx(0.77)
        assert dialog.region[2] == pytest.approx(0.82)
        assert dialog.warning_label.isHidden() is False  # zona pequeña
        assert "pequeña" in dialog.region_summary.text()

        # Se puede colocar en el borde derecho de la vista (0 a 100 %) con un
        # ancho mínimo del 5 %.
        dialog.x2_spin.setValue(100.0)
        dialog.x1_spin.setValue(95.0)
        dialog.y1_spin.setValue(0.0)
        dialog.y2_spin.setValue(100.0)
        clean = dialog.region
        assert clean[0] == pytest.approx(0.95)
        assert clean[2] == pytest.approx(1.0)
        assert clean[1] == pytest.approx(0.0)
        assert clean[3] == pytest.approx(1.0)
        assert dialog.warning_label.isHidden() is False  # ancho 5 %
        assert previews[-1] == clean
        assert controller.config.pointer.active_region == (0.18, 0.14, 0.82, 0.78)

        # Restablecer recupera la zona por defecto sin aplicarla aún.
        dialog._reset()
        assert dialog.region == (0.18, 0.14, 0.82, 0.78)
        assert dialog.x2_spin.value() == pytest.approx(82.0)
        assert dialog.warning_label.isHidden() is True

        # Cancelar restaura la zona anterior y limpia la vista previa.
        dialog.x2_spin.setValue(70.0)
        dialog.reject()
        assert dialog.result() == ZoneEditorDialog.DialogCode.Rejected
        assert previews[-1] is None
        assert controller.config.pointer.active_region == (0.18, 0.14, 0.82, 0.78)
    finally:
        dialog.close()

    # Aplicar devuelve la zona elegida y el diálogo principal la persiste.
    dialog2 = ZoneEditorDialog(controller, source)
    try:
        dialog2.x1_spin.setValue(40.0)
        dialog2.x2_spin.setValue(60.0)
        dialog2.y1_spin.setValue(30.0)
        dialog2.y2_spin.setValue(50.0)
        chosen = dialog2.region
        dialog2._apply()
        assert dialog2.result() == ZoneEditorDialog.DialogCode.Accepted
        assert previews[-1] is None
        controller.set_active_region(chosen)
        assert controller.config.pointer.active_region == pytest.approx(chosen)
    finally:
        dialog2.close()


def test_zone_editor_dialog_drag_updates_spins_and_controller_preview(
    qapp: QApplication, tmp_path: Path
) -> None:
    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    dialog = ZoneEditorDialog(controller, None)
    try:
        dialog.canvas.resize(800, 600)
        qapp.processEvents()
        handle = dialog.canvas._handle_points()[2]  # esquina inferior derecha
        dialog.canvas.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, handle))
        dialog.canvas.mouseMoveEvent(
            _mouse_event(QEvent.Type.MouseMove, QPointF(handle.x() - 120, handle.y() - 90))
        )
        dialog.canvas.mouseReleaseEvent(
            _mouse_event(
                QEvent.Type.MouseButtonRelease,
                QPointF(handle.x() - 120, handle.y() - 90),
                buttons=Qt.MouseButton.NoButton,
            )
        )
        qapp.processEvents()
        # Los campos numéricos reflejan el arrastre en vivo.
        assert dialog.x2_spin.value() == pytest.approx(dialog.region[2] * 100.0, abs=0.1)
        assert dialog.y2_spin.value() == pytest.approx(dialog.region[3] * 100.0, abs=0.1)
        assert dialog.region[2] < 0.82
        assert dialog.region[3] < 0.78

        # Volver a mostrar la vista previa tras cerrar no deja residuos.
        dialog.reject()
        assert controller._preview_region is None
    finally:
        dialog.close()


def test_main_window_two_hands_controls_update_config_and_guide(
    qapp: QApplication, tmp_path: Path
) -> None:
    from aeropointer.config import load_config

    config = AppConfig()
    controller = RuntimeController(config, config_file=tmp_path / "config.json")
    window = MainWindow(controller, RuntimeBridge(), config)
    try:
        assert window.two_hands_toggle.isChecked() is False
        assert window.pointer_hand_combo.isEnabled() is False
        assert window.pointer_hand_combo.currentData() == HandSide.RIGHT.value
        assert "Una sola mano" in window.hands_hint.text()

        window.two_hands_toggle.setChecked(True)
        qapp.processEvents()
        assert controller.config.hand_mode is HandMode.TWO_HANDS
        assert window.pointer_hand_combo.isEnabled() is True
        hint = window.hands_hint.text().lower()
        assert "derecha" in hint and "izquierda" in hint
        guide_text = " ".join(row.hint_label.text().lower() for row in window._guide_rows)
        assert "mano derecha" in guide_text
        assert "mano izquierda" in guide_text

        # Elegir la izquierda como mano del puntero intercambia los papeles.
        window.pointer_hand_combo.setCurrentIndex(
            window.pointer_hand_combo.findData(HandSide.LEFT.value)
        )
        qapp.processEvents()
        assert controller.config.pointer_hand is HandSide.LEFT
        assert controller.config.action_hand is HandSide.RIGHT
        assert "izquierda mueve" in window.hands_hint.text().lower()
        guide_text = " ".join(row.hint_label.text().lower() for row in window._guide_rows)
        assert "con la mano derecha" in guide_text

        saved = load_config(controller.config_file)
        assert saved.hand_mode is HandMode.TWO_HANDS
        assert saved.pointer_hand is HandSide.LEFT

        # Volver a una mano deshabilita el selector pero conserva la preferencia.
        window.two_hands_toggle.setChecked(False)
        qapp.processEvents()
        assert controller.config.hand_mode is HandMode.SINGLE
        assert window.pointer_hand_combo.isEnabled() is False
        saved = load_config(controller.config_file)
        assert saved.hand_mode is HandMode.SINGLE
        assert saved.pointer_hand is HandSide.LEFT

        # Una ventana nueva refleja el estado guardado.
        window2 = MainWindow(controller, RuntimeBridge(), saved)
        try:
            assert window2.two_hands_toggle.isChecked() is False
            assert window2.pointer_hand_combo.currentData() == HandSide.LEFT.value
        finally:
            window2.close()
    finally:
        window.close()

