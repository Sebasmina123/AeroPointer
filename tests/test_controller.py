from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pytest

from aeropointer.config import AppConfig, CameraSettings, load_config
from aeropointer.core.gesture_engine import ActionBindings
from aeropointer.core.keyboard import KeyboardSettings
from aeropointer.core.types import (
    Button,
    DragMode,
    Gesture,
    HandMode,
    HandObservation,
    HandSide,
    Trigger,
)
from aeropointer.platform.base import ScreenRect
from aeropointer.platform.simulation import VirtualMouseBackend
from aeropointer.runtime import controller as controller_module
from aeropointer.runtime.controller import RuntimeController, RuntimeSnapshot
from aeropointer.vision.camera import CameraError
from tests.conftest import ASPECT, SyntheticHand


def wait_until(condition: Callable[[], bool], timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


class FakeCamera:
    def __init__(self, settings: CameraSettings, error: str | None = None) -> None:
        self.settings = settings
        self.error = error
        self.opened = False
        self.closed = False

    def open(self) -> None:
        if self.error is not None:
            raise CameraError(self.error)
        self.opened = True

    def read(self) -> np.ndarray | None:
        if not self.opened or self.closed:
            return None
        return np.zeros((360, 640, 3), dtype=np.uint8)

    def close(self) -> None:
        self.closed = True


class FakeDetector:
    def __init__(self, model_path: Path) -> None:
        self.model_path = model_path
        self.current: HandObservation | None = None
        self.hands: tuple[HandObservation, ...] = ()
        self.detections = 0
        self.closed = False
        self.fail_with: str | None = None

    def _observations(self) -> tuple[HandObservation, ...]:
        if self.hands:
            return self.hands
        if self.current is not None:
            return (self.current,)
        return ()

    def detect_hands(
        self, frame_bgr: np.ndarray, timestamp_ms: int
    ) -> tuple[HandObservation, ...]:
        self.detections += 1
        if self.fail_with is not None:
            from aeropointer.vision.detector import DetectorError

            raise DetectorError(self.fail_with)
        return self._observations()

    def detect(self, frame_bgr: np.ndarray, timestamp_ms: int) -> HandObservation | None:
        hands = self.detect_hands(frame_bgr, timestamp_ms)
        return hands[0] if hands else None

    def close(self) -> None:
        self.closed = True


class FakeRealBackend(VirtualMouseBackend):
    name = "real-fake"
    simulated = False


@dataclass
class Harness:
    controller: RuntimeController
    detector: FakeDetector
    cameras: list[FakeCamera] = field(default_factory=list)
    backends: list[VirtualMouseBackend] = field(default_factory=list)
    snapshots: list[RuntimeSnapshot] = field(default_factory=list)
    previews: list[np.ndarray] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot_gesture(self, gesture: Gesture) -> bool:
        return self.controller.latest_snapshot().gesture is gesture


def make_harness(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    camera_error: str | None = None,
    fps: int = 60,
    real_backend_error: str | None = None,
    config: AppConfig | None = None,
) -> Harness:
    monkeypatch.setattr(controller_module, "ensure_model", lambda **kwargs: tmp_path / "fake.task")
    config = config or AppConfig()
    config.camera.fps = fps
    harness = Harness(controller=None, detector=None)  # type: ignore[arg-type]
    detector = FakeDetector(tmp_path / "fake.task")
    harness.detector = detector

    def on_snapshot(snapshot: RuntimeSnapshot) -> None:
        harness.snapshots.append(snapshot)

    def on_preview(preview: np.ndarray) -> None:
        with harness.lock:
            harness.previews.append(preview)

    def camera_factory(settings: CameraSettings) -> FakeCamera:
        camera = FakeCamera(settings, camera_error)
        harness.cameras.append(camera)
        return camera

    def backend_factory(simulated: bool) -> VirtualMouseBackend:
        if not simulated and real_backend_error is not None:
            raise RuntimeError(real_backend_error)
        backend: VirtualMouseBackend
        if simulated:
            backend = VirtualMouseBackend(ScreenRect(0, 0, 1000, 500), initial_cursor=(500, 250))
        else:
            backend = FakeRealBackend(ScreenRect(0, 0, 1000, 500), initial_cursor=(320, 200))
        harness.backends.append(backend)
        return backend

    harness.controller = RuntimeController(
        config,
        config_file=tmp_path / "config.json",
        on_snapshot=on_snapshot,
        on_preview=on_preview,
        backend_factory=backend_factory,
        detector_factory=lambda model_path: detector,  # type: ignore[arg-type,return-value]
        camera_factory=camera_factory,  # type: ignore[arg-type]
    )
    return harness


# ------------------------------------------------------------------ ciclo de vida
def test_controller_runs_in_simulation_and_tracks_pointer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    point = SyntheticHand(pose="point")
    h.detector.current = point.observation()
    h.controller.start()
    try:
        assert wait_until(
            lambda: (
                h.controller.latest_snapshot().running
                and not h.controller.latest_snapshot().loading
            )
        )
        snap = h.controller.latest_snapshot()
        assert snap.simulated is True
        assert snap.mode == "simulation"

        backend = h.backends[0]
        assert backend.name == "simulation"
        # El cursor simulado debe acabar en la posición mapeada de la punta del índice.
        tip_x, tip_y = point.index_tip
        nx = (tip_x - 0.18) / (0.82 - 0.18)
        ny = (tip_y - 0.14) / (0.78 - 0.14)
        expected_px = (round(nx * 999), round(ny * 499))
        assert wait_until(lambda: backend.cursor_position() == expected_px)
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        assert wait_until(lambda: h.controller.latest_snapshot().hand_present)

        assert wait_until(lambda: len(h.previews) > 3)
        preview = h.previews[-1]
        assert preview.shape == (360, 640, 3)
        assert preview.dtype == np.uint8
        assert (preview != 0).any()  # la superposición dibuja la zona activa y el puntero

        assert h.snapshots
        assert h.snapshots[0].loading is True
        assert h.cameras[0].opened is True
    finally:
        h.controller.stop()

    snap = h.controller.latest_snapshot()
    assert snap.running is False
    assert snap.loading is False
    assert snap.mode == "stopped"
    assert snap.hand_present is False
    assert h.cameras[0].closed is True
    assert h.detector.closed is True


def test_controller_start_stop_are_safe_to_repeat(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    h.controller.stop()  # detener antes de iniciar no falla
    h.controller.start()
    h.controller.start()  # segundo inicio ignorado
    assert wait_until(lambda: h.controller.latest_snapshot().running)
    h.controller.stop()
    h.controller.stop()
    assert h.controller.latest_snapshot().running is False
    assert len(h.cameras) == 1


# ----------------------------------------------------------------------- gestos
def test_controller_pinch_clicks_drags_and_releases(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    point = SyntheticHand(pose="point")
    h.detector.current = point.observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        backend = h.backends[0]

        pinched = point.with_pinch(0.1)
        h.detector.current = pinched.observation()
        assert wait_until(lambda: backend.button_is_down(Button.LEFT))
        assert wait_until(
            lambda: h.controller.latest_snapshot().gesture is Gesture.LEFT_CLICK
        )

        # Mover la mano con la pinza activa se convierte en arrastre.
        h.detector.current = pinched.moved(dx=0.2).observation()
        assert wait_until(lambda: h.controller.latest_snapshot().dragging)
        assert h.snapshot_gesture(Gesture.DRAG)
        assert backend.button_is_down(Button.LEFT)
        drag_x = backend.cursor_position()[0]

        # Soltar la pinza suelta el botón.
        h.detector.current = point.with_pinch(0.8).observation()
        assert wait_until(lambda: not backend.button_is_down(Button.LEFT))
        assert wait_until(lambda: not h.controller.latest_snapshot().dragging)
        assert backend.cursor_position()[0] != drag_x
    finally:
        h.controller.stop()


def test_controller_hand_loss_releases_button(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    point = SyntheticHand(pose="point")
    h.detector.current = point.observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        backend = h.backends[0]
        h.detector.current = point.with_pinch(0.1).observation()
        assert wait_until(lambda: backend.button_is_down(Button.LEFT))

        h.detector.current = None
        assert wait_until(lambda: not backend.button_is_down(Button.LEFT))
        assert wait_until(lambda: h.controller.latest_snapshot().gesture is Gesture.NO_HAND)
        assert wait_until(lambda: not h.controller.latest_snapshot().hand_present)
    finally:
        h.controller.stop()


# ------------------------------------------------------------------ dos manos
def test_controller_two_hands_pointer_moves_and_action_hand_clicks_drags(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = AppConfig(hand_mode=HandMode.TWO_HANDS, pointer_hand=HandSide.RIGHT)
    h = make_harness(monkeypatch, tmp_path, config=config)
    pointer = SyntheticHand(
        pose="point", cx=0.68, cy=0.55, handedness=HandSide.RIGHT
    )
    action = SyntheticHand(
        pose="point", cx=0.30, cy=0.62, handedness=HandSide.LEFT
    )
    h.detector.hands = (pointer.observation(), action.observation())
    h.controller.start()
    try:
        assert wait_until(
            lambda: (
                h.controller.latest_snapshot().pointer_present
                and h.controller.latest_snapshot().action_present
                and h.snapshot_gesture(Gesture.MOVE)
            )
        )
        snap = h.controller.latest_snapshot()
        assert snap.hand_mode is HandMode.TWO_HANDS
        assert snap.pointer_hand is HandSide.RIGHT
        assert snap.action_hand is HandSide.LEFT

        backend = h.backends[0]
        tip_x, tip_y = pointer.index_tip
        nx = (tip_x - 0.18) / (0.82 - 0.18)
        ny = (tip_y - 0.14) / (0.78 - 0.14)
        expected_px = (round(nx * 999), round(ny * 499))
        assert wait_until(lambda: backend.cursor_position() == expected_px)

        # Mover la mano de acciones no debe mover el cursor: solo manda la del puntero.
        moved_action = action.moved(dx=0.2)
        h.detector.hands = (pointer.observation(), moved_action.observation())
        time.sleep(0.15)
        assert backend.cursor_position() == expected_px

        # La pinza de la mano de acciones pulsa el botón izquierdo donde apunta la otra.
        pinched = action.with_pinch(0.1)
        h.detector.hands = (pointer.observation(), pinched.observation())
        assert wait_until(lambda: backend.button_is_down(Button.LEFT))
        assert wait_until(
            lambda: h.controller.latest_snapshot().gesture is Gesture.LEFT_CLICK
        )

        # Si el puntero se mueve con el botón pulsado, se convierte en arrastre.
        moved_pointer = pointer.moved(dx=0.05)
        h.detector.hands = (moved_pointer.observation(), pinched.observation())
        assert wait_until(lambda: h.controller.latest_snapshot().dragging)
        assert h.snapshot_gesture(Gesture.DRAG)
        new_tip_x, new_tip_y = moved_pointer.index_tip
        new_nx = (new_tip_x - 0.18) / (0.82 - 0.18)
        new_ny = (new_tip_y - 0.14) / (0.78 - 0.14)
        assert wait_until(
            lambda: backend.cursor_position()
            == (round(new_nx * 999), round(new_ny * 499))
        )

        # Soltar la pinza de la mano de acciones suelta el botón.
        h.detector.hands = (
            moved_pointer.observation(),
            action.with_pinch(0.8).observation(),
        )
        assert wait_until(lambda: not backend.button_is_down(Button.LEFT))
        assert wait_until(lambda: not h.controller.latest_snapshot().dragging)

        # Con la mano de acciones ausente, la del puntero sigue moviendo.
        h.detector.hands = (moved_pointer.observation(),)
        assert wait_until(lambda: not h.controller.latest_snapshot().action_present)
        assert wait_until(lambda: h.controller.latest_snapshot().pointer_present)
        assert h.snapshot_gesture(Gesture.MOVE)
    finally:
        h.controller.stop()


def test_controller_two_hands_swapped_pointer_hand_and_hot_switch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = AppConfig(hand_mode=HandMode.TWO_HANDS, pointer_hand=HandSide.LEFT)
    h = make_harness(monkeypatch, tmp_path, config=config)
    left_pointer = SyntheticHand(
        pose="point", cx=0.28, cy=0.55, handedness=HandSide.LEFT
    )
    right_action = SyntheticHand(
        pose="point", cx=0.72, cy=0.55, handedness=HandSide.RIGHT
    )
    h.detector.hands = (left_pointer.observation(), right_action.observation())
    h.controller.start()
    try:
        assert wait_until(
            lambda: (
                h.controller.latest_snapshot().pointer_present
                and h.controller.latest_snapshot().action_present
                and h.snapshot_gesture(Gesture.MOVE)
            )
        )
        backend = h.backends[0]
        tip_x, _ = left_pointer.index_tip
        nx = (tip_x - 0.18) / (0.82 - 0.18)
        assert wait_until(lambda: backend.cursor_position()[0] == round(nx * 999))

        # La pinza de la mano derecha (acciones) pulsa el botón.
        pinched = right_action.with_pinch(0.1)
        h.detector.hands = (left_pointer.observation(), pinched.observation())
        assert wait_until(lambda: backend.button_is_down(Button.LEFT))

        # Cambiar en caliente a modo de una mano libera el botón y actualiza el estado.
        h.controller.set_hand_mode(HandMode.SINGLE)
        assert wait_until(lambda: not backend.button_is_down(Button.LEFT))
        assert wait_until(
            lambda: h.controller.latest_snapshot().hand_mode is HandMode.SINGLE
        )
        h.controller.set_pointer_hand(HandSide.RIGHT)
        assert wait_until(
            lambda: h.controller.latest_snapshot().pointer_hand is HandSide.RIGHT
        )
        saved = load_config(h.controller.config_file)
        assert saved.hand_mode is HandMode.SINGLE
        assert saved.pointer_hand is HandSide.RIGHT
    finally:
        h.controller.stop()


# ------------------------------------------------------- control real y pausa
def test_controller_switches_to_real_backend_and_hotkey_pauses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    point = SyntheticHand(pose="point")
    h.detector.current = point.observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        sim_backend = h.backends[0]
        assert h.controller.latest_snapshot().simulated is True

        h.controller.set_simulated(False)
        assert wait_until(lambda: h.controller.latest_snapshot().simulated is False)
        assert wait_until(lambda: h.controller.latest_snapshot().mode == "live")
        real_backend = h.backends[1]
        assert real_backend.simulated is False
        assert real_backend.name == "real-fake"
        # El backend anterior se libera y deja de recibir movimiento.
        assert not sim_backend.button_is_down(Button.LEFT)
        old_moves = sim_backend.move_count
        time.sleep(0.1)
        assert sim_backend.move_count == old_moves

        # Tras cambiar de backend, una nueva pinza pulsa el botón en el backend real.
        h.detector.current = point.with_pinch(0.1).observation()
        assert wait_until(lambda: real_backend.button_is_down(Button.LEFT))

        # El atajo de emergencia libera los botones al instante y pausa.
        h.controller._on_hotkey()
        assert not real_backend.button_is_down(Button.LEFT)
        assert wait_until(lambda: h.controller.latest_snapshot().paused is True)
        assert h.controller.latest_snapshot().mode == "paused"

        # Mientras siga en pinza, reanudar no vuelve a pulsar por sorpresa.
        h.controller._on_hotkey()
        assert wait_until(lambda: h.controller.latest_snapshot().paused is False)
        time.sleep(0.15)
        assert not real_backend.button_is_down(Button.LEFT)

        # Al abrir y volver a pinzar, el clic funciona de nuevo.
        h.detector.current = point.with_pinch(0.8).observation()
        assert wait_until(lambda: h.snapshot_gesture(Gesture.NEUTRAL))
        time.sleep(0.1)
        h.detector.current = point.with_pinch(0.1).observation()
        assert wait_until(lambda: real_backend.button_is_down(Button.LEFT))

        # Volver a simulación crea un backend simulado nuevo y libera el real.
        h.detector.current = point.with_pinch(0.8).observation()
        assert wait_until(lambda: not real_backend.button_is_down(Button.LEFT))
        h.controller.set_simulated(True)
        assert wait_until(lambda: h.controller.latest_snapshot().simulated is True)
        assert h.backends[2].simulated is True
        assert h.backends[2].name == "simulation"
    finally:
        h.controller.stop()


def test_controller_keeps_simulation_when_real_backend_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path, real_backend_error="backend real no disponible")
    h.controller.start()
    try:
        assert wait_until(lambda: h.controller.latest_snapshot().running)
        h.controller.set_simulated(False)
        assert wait_until(
            lambda: "backend real no disponible" in (h.controller.latest_snapshot().error or "")
        )
        snap = h.controller.latest_snapshot()
        assert snap.simulated is True
        assert snap.running is True
        assert snap.mode == "simulation"
        assert len(h.backends) == 1
    finally:
        h.controller.stop()


def test_controller_toggle_pause_and_explicit_pause_resume(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    point = SyntheticHand(pose="point")
    h.detector.current = point.observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        backend = h.backends[0]

        h.controller.set_paused(True)
        assert wait_until(lambda: h.controller.latest_snapshot().paused)
        assert h.controller.latest_snapshot().mode == "paused"
        time.sleep(0.2)  # deja que la interpolaci?n alcance su objetivo
        moves = backend.move_count
        time.sleep(0.15)
        assert backend.move_count == moves  # en pausa no se mueve el cursor

        # set_paused(True) repetido no alterna el estado.
        h.controller.set_paused(True)
        time.sleep(0.08)
        assert h.controller.latest_snapshot().paused is True

        h.controller.set_paused(False)
        assert wait_until(lambda: not h.controller.latest_snapshot().paused)
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))

        h.controller.toggle_pause()
        assert wait_until(lambda: h.controller.latest_snapshot().paused is True)
        h.controller.toggle_pause()
        assert wait_until(lambda: h.controller.latest_snapshot().paused is False)
    finally:
        h.controller.stop()


def test_controller_gesture_pause_is_opt_in_and_applies_live(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")
    h.detector.current = point.observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        assert h.controller.latest_snapshot().pause_with_gestures is False

        # Por defecto el puño mantenido no pausa.
        h.detector.current = fist.observation()
        time.sleep(0.9)
        snap = h.controller.latest_snapshot()
        assert snap.paused is False
        assert snap.pause_with_gestures is False

        # Al activar la opción, el puño mantenido pausa y se guarda.
        h.controller.set_pause_with_gestures(True)
        assert wait_until(lambda: h.controller.latest_snapshot().pause_with_gestures)
        assert wait_until(lambda: h.controller.latest_snapshot().paused, timeout=3.0)
        assert load_config(tmp_path / "config.json").gesture.pause_with_gestures is True
        assert h.controller.latest_snapshot().gesture is Gesture.PAUSED

        # Al desactivarla y reanudar desde el control, el puño ya no pausa.
        h.controller.set_pause_with_gestures(False)
        h.controller.set_paused(False)
        assert wait_until(lambda: not h.controller.latest_snapshot().paused)
        assert wait_until(lambda: not h.controller.latest_snapshot().pause_with_gestures)
        time.sleep(0.4)
        assert h.controller.latest_snapshot().paused is False
        assert load_config(tmp_path / "config.json").gesture.pause_with_gestures is False
    finally:
        h.controller.stop()


def test_controller_keyboard_manual_dwell_and_two_fist_gesture(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = AppConfig(keyboard=KeyboardSettings(dwell_ms=250))
    h = make_harness(monkeypatch, tmp_path, config=config)
    # Punta del indice sobre la tecla "a" del teclado por defecto: la region
    # activa (0.18-0.82, 0.14-0.78) y la pantalla falsa 1000x500 llevan la
    # punta al centro de la primera tecla de la fila de letras.
    typing_hand = SyntheticHand(
        pose="point",
        cx=0.3195 + 0.085 / ASPECT,
        cy=0.606 + 0.325,
        handedness=HandSide.RIGHT,
    )
    h.detector.current = typing_hand.observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        backend = h.backends[0]
        snap = h.controller.latest_snapshot()
        assert snap.keyboard_open is False
        assert snap.finger_points == ()

        # Apertura manual: aparecen los 5 puntos de la mano y se escribe «a».
        h.controller.set_keyboard_open(True)
        assert wait_until(lambda: h.controller.latest_snapshot().keyboard_open)
        assert wait_until(lambda: len(h.controller.latest_snapshot().finger_points) == 5)
        assert wait_until(lambda: backend.typed_text == "a")

        # El dictado por voz entrega el texto reconocido al mismo backend.
        h.controller._on_voice_text("hola")
        assert backend.typed_text == "ahola "

        h.controller.set_keyboard_open(False)
        assert wait_until(lambda: not h.controller.latest_snapshot().keyboard_open)
        assert h.controller.latest_snapshot().finger_points == ()

        # Dos puños durante 2 s: abre; repetir el gesto lo cierra.
        left_fist = SyntheticHand(pose="fist", cx=0.3, handedness=HandSide.LEFT)
        right_fist = SyntheticHand(pose="fist", cx=0.7, handedness=HandSide.RIGHT)
        h.detector.hands = (left_fist.observation(), right_fist.observation())
        assert wait_until(lambda: h.controller.latest_snapshot().keyboard_open, timeout=5.0)
        assert wait_until(
            lambda: len(h.controller.latest_snapshot().finger_points) == 10, timeout=2.0
        )
        assert wait_until(
            lambda: not h.controller.latest_snapshot().keyboard_open, timeout=5.0
        )
    finally:
        h.detector.hands = ()
        h.controller.stop()


# ------------------------------------------------------------- calibración
def test_controller_calibration_pauses_and_exposes_probe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    point = SyntheticHand(pose="point")
    h.detector.current = point.observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        backend = h.backends[0]
        assert wait_until(lambda: backend.move_count > 0)

        h.controller.set_calibration_mode(True)
        assert wait_until(lambda: h.controller.latest_snapshot().paused)
        assert wait_until(lambda: h.controller.get_probe().hand_present)
        probe = h.controller.get_probe()
        assert probe.pointing is True
        assert probe.index_tip is not None
        assert probe.index_tip == pytest.approx(point.index_tip, abs=0.01)

        time.sleep(0.12)
        moves = backend.move_count
        time.sleep(0.15)
        assert backend.move_count == moves  # calibrar no mueve el cursor

        # Aunque aparezca la palma, la calibración no se reanuda sola.
        h.detector.current = SyntheticHand(pose="palm").observation()
        time.sleep(0.2)
        assert h.controller.latest_snapshot().paused is True
        assert wait_until(lambda: not h.controller.get_probe().pointing)
        assert h.controller.get_probe().hand_present is True

        # Al salir se reanuda porque antes de calibrar no estaba en pausa.
        h.detector.current = point.observation()
        h.controller.set_calibration_mode(False)
        assert wait_until(lambda: not h.controller.latest_snapshot().paused)
        assert wait_until(lambda: h.controller.get_probe().pointing)
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
    finally:
        h.controller.stop()


def test_controller_calibration_respects_previous_manual_pause(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    h.detector.current = SyntheticHand(pose="point").observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        h.controller.set_paused(True)
        assert wait_until(lambda: h.controller.latest_snapshot().paused)

        h.controller.set_calibration_mode(True)
        time.sleep(0.15)
        assert h.controller.latest_snapshot().paused is True
        h.controller.set_calibration_mode(False)
        time.sleep(0.2)
        # Seguía en pausa manual: al salir de calibrar no debe reanudarse.
        assert h.controller.latest_snapshot().paused is True
    finally:
        h.controller.stop()


# ---------------------------------------------------------------------- errores
def test_controller_reports_camera_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    h = make_harness(monkeypatch, tmp_path, camera_error="No se pudo abrir la cámara 0")
    h.controller.start()
    try:
        assert wait_until(lambda: h.controller.latest_snapshot().mode == "error")
        snap = h.controller.latest_snapshot()
        assert snap.running is False
        assert snap.loading is False
        assert snap.error is not None and "cámara" in snap.error
        assert h.cameras[0].closed is True
    finally:
        h.controller.stop()


def test_controller_survives_detector_failures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    h.detector.current = SyntheticHand(pose="point").observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        h.detector.fail_with = "Fallo simulado del detector"
        assert wait_until(
            lambda: "Fallo simulado del detector" in (h.controller.latest_snapshot().error or "")
        )
        snap = h.controller.latest_snapshot()
        # Un fallo puntual no detiene la cámara; se sigue informando del error.
        assert snap.running is True
        assert snap.hand_present is False
        h.detector.fail_with = None
        assert wait_until(lambda: h.controller.latest_snapshot().error is None)
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
    finally:
        h.controller.stop()


# ------------------------------------------------------------ ajustes en vivo
def test_controller_settings_are_applied_and_persisted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    h.controller.set_smoothing(77)
    h.controller.set_scroll_gain(24.0)
    h.controller.set_active_region((0.2, 0.2, 0.8, 0.8))
    h.controller.set_show_hud(False)

    saved = load_config(h.controller.config_file)
    assert saved.pointer.smoothing == 77
    assert saved.pointer.active_region == (0.2, 0.2, 0.8, 0.8)
    assert saved.gesture.scroll_gain == 24.0
    assert saved.show_hud is False
    assert saved.start_in_simulation is True

    h.controller.reset_pointer_settings()
    saved = load_config(h.controller.config_file)
    assert saved.pointer.smoothing == 50
    assert saved.pointer.active_region == (0.18, 0.14, 0.82, 0.78)
    assert saved.gesture.scroll_gain == 18.0
    assert saved.show_hud is False


def test_controller_applies_settings_live(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    point = SyntheticHand(pose="point")
    h.detector.current = point.observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        backend = h.backends[0]

        # Con suavizado cero y zona activa casi completa, el cursor llega rápido a su destino.
        h.controller.set_smoothing(0)
        h.controller.set_active_region((0.02, 0.02, 0.98, 0.98))
        tip_x, tip_y = point.index_tip
        nx = (tip_x - 0.02) / (0.98 - 0.02)
        ny = (tip_y - 0.02) / (0.98 - 0.02)
        expected = (round(nx * 999), round(ny * 499))
        assert wait_until(lambda: backend.cursor_position() == expected, timeout=6.0)
        snap = h.controller.latest_snapshot()
        assert wait_until(lambda: h.controller.latest_snapshot().active_region == (0.02, 0.02, 0.98, 0.98))
        assert snap.running is True
    finally:
        h.controller.stop()


def test_controller_stabilization_and_actions_persist_and_reset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    h.controller.set_stabilization(72)
    actions = ActionBindings(
        left_click=Trigger.VERTICAL_TAP,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.INDEX_HOLD,
    )
    h.controller.set_actions(actions)
    saved = load_config(h.controller.config_file)
    assert saved.pointer.stabilization == 72
    assert saved.actions == actions.sanitized()
    assert saved.pointer.active_region == (0.18, 0.14, 0.82, 0.78)

    # Las acciones se sanean antes de guardarse (no pueden compartir disparador).
    h.controller.set_actions(
        ActionBindings(
            left_click=Trigger.VERTICAL_TAP,
            right_click=Trigger.VERTICAL_TAP,
            drag=DragMode.PINCH,
        )
    )
    saved = load_config(h.controller.config_file)
    assert saved.actions.left_click is Trigger.VERTICAL_TAP
    assert saved.actions.right_click is Trigger.TWO_FINGER_TAP
    assert saved.actions.drag is DragMode.INDEX_HOLD

    h.controller.reset_pointer_settings()
    saved = load_config(h.controller.config_file)
    assert saved.pointer.stabilization == 35
    assert saved.pointer.smoothing == 50
    assert saved.pointer.active_region == (0.18, 0.14, 0.82, 0.78)
    assert saved.actions == h.controller.config.actions  # Restablecer no borra acciones.


def test_controller_preview_region_is_shown_but_not_persisted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    point = SyntheticHand(pose="point")
    h.detector.current = point.observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        h.controller.set_calibration_mode(True)
        preview = (0.30, 0.20, 0.60, 0.70)
        h.controller.set_preview_region(preview)
        assert wait_until(
            lambda: h.controller.latest_snapshot().active_region == preview
        )
        assert h.controller.config.pointer.active_region == (0.18, 0.14, 0.82, 0.78)
        saved = load_config(h.controller.config_file)
        assert saved.pointer.active_region == (0.18, 0.14, 0.82, 0.78)

        h.controller.set_preview_region(None)
        assert wait_until(
            lambda: h.controller.latest_snapshot().active_region
            == (0.18, 0.14, 0.82, 0.78)
        )
    finally:
        h.controller.stop()


def test_controller_actions_change_live_releases_and_rebinds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    point = SyntheticHand(pose="point")
    pinched = point.with_pinch(0.1)
    h.detector.current = point.observation()
    h.controller.start()
    try:
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        backend = h.backends[0]

        h.detector.current = pinched.observation()
        assert wait_until(lambda: backend.button_is_down(Button.LEFT))

        actions = ActionBindings(
            left_click=Trigger.VERTICAL_TAP,
            right_click=Trigger.TWO_FINGER_TAP,
            drag=DragMode.NONE,
        )
        h.controller.set_actions(actions)
        # El botón que estaba pulsado se libera al cambiar los enlaces.
        assert wait_until(lambda: not backend.button_is_down(Button.LEFT))
        assert wait_until(
            lambda: h.controller.latest_snapshot().actions == actions.sanitized()
        )

        # La pinza ya no hace clic; el toque vertical sí.
        h.detector.current = point.with_pinch(0.8).observation()
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        time.sleep(0.12)
        h.detector.current = pinched.observation()
        time.sleep(0.18)
        assert not backend.button_is_down(Button.LEFT)

        h.detector.current = point.observation()
        assert wait_until(lambda: h.snapshot_gesture(Gesture.MOVE))
        time.sleep(0.08)
        history_len = len(backend.history)
        h.detector.current = point.moved(dy=0.07).observation()
        time.sleep(0.07)
        h.detector.current = point.observation()
        assert wait_until(
            lambda: any(
                entry[:2] == ("down", Button.LEFT)
                for entry in list(backend.history)[history_len:]
            )
        )
    finally:
        h.controller.stop()


def test_controller_restart_recreates_camera(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    h.controller.start()
    try:
        assert wait_until(lambda: h.controller.latest_snapshot().running)
        assert len(h.cameras) == 1
        h.controller.restart()
        assert wait_until(lambda: len(h.cameras) == 2)
        assert wait_until(lambda: h.controller.latest_snapshot().running)
        assert h.cameras[0].closed is True
    finally:
        h.controller.stop()


def test_controller_config_property_returns_copy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    h = make_harness(monkeypatch, tmp_path)
    config = h.controller.config
    config.pointer.smoothing = 3
    config.show_hud = False
    assert h.controller.config.pointer.smoothing != 3
    assert h.controller.config.show_hud is True
    assert h.controller.config_file == tmp_path / "config.json"


def test_snapshot_modes() -> None:
    assert RuntimeSnapshot(loading=True).actions == ActionBindings()
    assert RuntimeSnapshot(loading=True).mode == "loading"
    assert RuntimeSnapshot(running=True, loading=False, simulated=True).mode == "simulation"
    assert RuntimeSnapshot(running=True, loading=False, simulated=False).mode == "live"
    assert RuntimeSnapshot(running=True, loading=False, paused=True).mode == "paused"
    assert RuntimeSnapshot(running=False, loading=False).mode == "stopped"
    assert RuntimeSnapshot(running=False, loading=False, error="x").mode == "error"
    # Un error transitorio con la cámara en marcha no cambia el modo.
    assert RuntimeSnapshot(running=True, loading=False, simulated=True, error="x").mode == "simulation"
