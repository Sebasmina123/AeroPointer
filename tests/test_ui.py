from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication, QMessageBox

from aeropointer.config import AppConfig
from aeropointer.core.types import Gesture, HoldAction
from aeropointer.runtime.controller import CalibrationProbe, RuntimeController, RuntimeSnapshot
from aeropointer.ui import calibration as calibration_module
from aeropointer.ui.calibration import CalibrationDialog
from aeropointer.ui.hud import HUD
from aeropointer.ui.main_window import MainWindow, RuntimeBridge
from aeropointer.ui.theme import apply_theme, make_app_icon, make_app_pixmap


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
        )
        hud.update_snapshot(paused)
        qapp.processEvents()
        assert hud.mode_pill.text() == "En pausa"
        assert not hud.hold_box.isHidden()
        assert hud.hold_bar.value() == 50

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
        assert window._hud.isVisible() is True
        assert window.smoothing_slider.value() == 60
        assert window.smoothing_value.text() == "60"
        assert window.scroll_slider.value() == 22
        assert window.scroll_value.text() == "22"
        assert "18" in window.region_label.text() and "82" in window.region_label.text()

        loading = RuntimeSnapshot(
            running=False, loading=True, notice="Abriendo la cámara…", simulated=True
        )
        window.on_snapshot(loading)
        qapp.processEvents()
        assert window.mode_pill.text() == "Iniciando…"
        assert window.real_toggle.isEnabled() is False
        assert window.calibrate_button.isEnabled() is False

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

        paused = replace(hold, paused=True, gesture=Gesture.PAUSED, hold_action=None)
        window.on_snapshot(paused)
        qapp.processEvents()
        assert window.pause_button.text() == "Reanudar"
        assert window.mode_pill.text() == "En pausa"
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
        assert window.scroll_slider.value() == 18
        assert window.scroll_value.text() == "18"
        assert "18" in window.region_label.text()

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
        corners = [(0.35, 0.35), (0.55, 0.35), (0.55, 0.55), (0.35, 0.55)]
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
