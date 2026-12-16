"""Controlador de ejecución: cámara → detector → gestos → puntero.

El controlador es independiente de Qt. La interfaz se suscribe con dos
callbacks: uno recibe ``RuntimeSnapshot`` (estado ligero) y otro la vista
previa (imagen BGR ya con la superposición dibujada).
"""

from __future__ import annotations

import copy
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np

from aeropointer.config import (
    DEFAULT_STABILIZATION,
    AppConfig,
    CameraSettings,
    config_path,
    load_config,
    save_config,
)
from aeropointer.core.gesture_engine import (
    ActionBindings,
    GestureRouter,
    observation_side,
    route_observations,
)
from aeropointer.core.keyboard import (
    FingerPoint,
    KeyboardEngine,
    KeyboardLayer,
    KeyboardPosition,
    KeyboardResult,
    KeyboardSettings,
    keyboard_rect_norm,
)
from aeropointer.core.landmarks import HandFeatures, HandGeometry
from aeropointer.core.types import (
    ButtonDown,
    ButtonUp,
    Click,
    EngineResult,
    Gesture,
    HandMode,
    HandObservation,
    HandSide,
    HoldAction,
    MoveTo,
    PointerCommand,
    Scroll,
    Trigger,
)
from aeropointer.platform.base import MouseBackend
from aeropointer.platform.factory import create_backend, create_emergency_hotkey
from aeropointer.platform.hotkey import HotkeyPoller
from aeropointer.runtime.pointer import ActiveRegion, PointerMapper, PointerOutput
from aeropointer.runtime.voice import VoiceListener, voice_code
from aeropointer.vision.camera import CameraError, CameraStream
from aeropointer.vision.detector import DetectorError, MediaPipeHandDetector
from aeropointer.vision.model import ModelError, ensure_model
from aeropointer.vision.overlay import PreviewHand, ScissorGuide, render_preview

logger = logging.getLogger(__name__)

PREVIEW_WIDTH = 640
PREVIEW_HEIGHT = 360
DEFAULT_REGION: ActiveRegion = (0.18, 0.14, 0.82, 0.78)

SnapshotCallback = Callable[["RuntimeSnapshot"], None]
PreviewCallback = Callable[[np.ndarray], None]
BackendFactory = Callable[[bool], MouseBackend]
DetectorFactory = Callable[[Path], MediaPipeHandDetector]


def _side_label(side: HandSide) -> str:
    return "derecha" if side is HandSide.RIGHT else "izquierda"


@dataclass(frozen=True, slots=True)
class CalibrationProbe:
    """Última posición del índice para el asistente de calibración."""

    hand_present: bool = False
    index_tip: tuple[float, float] | None = None
    pointing: bool = False


@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:
    """Estado ligero que consume la interfaz."""

    running: bool = False
    loading: bool = True
    error: str | None = None
    notice: str = "Iniciando…"
    simulated: bool = True
    paused: bool = False
    gesture: Gesture = Gesture.NO_HAND
    hold_action: HoldAction | None = None
    hold_progress: float = 0.0
    pause_with_gestures: bool = False
    hand_present: bool = False
    hand_mode: HandMode = HandMode.SINGLE
    pointer_hand: HandSide = HandSide.RIGHT
    pointer_present: bool = False
    action_present: bool = False
    fps: float = 0.0
    inference_ms: float = 0.0
    scroll_direction: int = 0
    pointer_norm: tuple[float, float] = (0.5, 0.5)
    active_region: ActiveRegion = DEFAULT_REGION
    dragging: bool = False
    actions: ActionBindings = field(default_factory=ActionBindings)
    keyboard: KeyboardSettings = field(default_factory=KeyboardSettings)
    keyboard_open: bool = False
    keyboard_rect: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    keyboard_summon_progress: float = 0.0
    finger_points: tuple[FingerPoint, ...] = ()
    keyboard_highlight: str | None = None
    keyboard_highlight_progress: float = 0.0
    keyboard_layer: KeyboardLayer = KeyboardLayer.LETTERS
    keyboard_shifted: bool = False
    keyboard_caps: bool = False
    voice_state: str = "off"  # off | starting | listening | error
    voice_partial: str = ""
    voice_status: str = ""

    @property
    def mode(self) -> str:
        if self.error and not self.running:
            return "error"
        if self.loading:
            return "loading"
        if not self.running:
            return "stopped"
        if self.paused:
            return "paused"
        return "simulation" if self.simulated else "live"

    @property
    def two_hands(self) -> bool:
        return self.hand_mode is HandMode.TWO_HANDS

    @property
    def action_hand(self) -> HandSide:
        """Mano que hace clic, arrastre y scroll en el modo dos manos."""
        return self.pointer_hand.opposite


class RuntimeController:
    """Orquesta todos los componentes en un hilo de trabajo."""

    def __init__(
        self,
        config: AppConfig | None = None,
        *,
        config_file: Path | None = None,
        on_snapshot: SnapshotCallback | None = None,
        on_preview: PreviewCallback | None = None,
        backend_factory: BackendFactory = create_backend,
        detector_factory: DetectorFactory = MediaPipeHandDetector,
        camera_factory: Callable[[CameraSettings], CameraStream] = CameraStream,
    ) -> None:
        self._lock = threading.RLock()
        self._config = (config or load_config()).sanitized()
        self._config_file = config_file or config_path()
        self._desired_simulated = self._config.start_in_simulation
        self._calibrating = False
        self._preview_region: ActiveRegion | None = None
        self._pause_ops: deque[str] = deque()
        self._keyboard_ops: deque[str] = deque()
        self._settings_dirty = False
        self._probe = CalibrationProbe()
        self._output: PointerOutput | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._hotkey: HotkeyPoller | None = None
        self._on_snapshot = on_snapshot
        self._on_preview = on_preview
        self._backend_factory = backend_factory
        self._detector_factory = detector_factory
        self._camera_factory = camera_factory
        self._snapshot = RuntimeSnapshot(
            loading=True,
            notice="Iniciando…",
            simulated=self._desired_simulated,
            hand_mode=self._config.hand_mode,
            pointer_hand=self._config.pointer_hand,
            active_region=self._config.pointer.active_region,
            actions=self._config.actions,
            keyboard=self._config.keyboard,
        )
        self._last_progress_emit = 0.0
        self._voice = VoiceListener(
            on_text=self._on_voice_text,
            on_partial=self._on_voice_partial,
            on_state=self._on_voice_state,
        )

    # ------------------------------------------------------------- propiedades
    @property
    def config(self) -> AppConfig:
        with self._lock:
            return copy.deepcopy(self._config)

    @property
    def config_file(self) -> Path:
        return self._config_file

    def latest_snapshot(self) -> RuntimeSnapshot:
        with self._lock:
            return self._snapshot

    def get_probe(self) -> CalibrationProbe:
        with self._lock:
            return self._probe

    # ----------------------------------------------------------- ciclo de vida
    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            if self._hotkey is None:
                self._hotkey = create_emergency_hotkey(self._on_hotkey)
            self._thread = threading.Thread(target=self._run, name="AeroPointerWorker", daemon=True)
            self._thread.start()
        if self._hotkey is not None:
            self._hotkey.start()

    def stop(self, timeout: float = 4.0) -> None:
        self._voice.stop(flush=False)
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)
            if thread.is_alive():
                logger.warning("El hilo de trabajo no terminó en %.1f s", timeout)
        self._thread = None
        hotkey = self._hotkey
        if hotkey is not None:
            hotkey.stop()

    def restart(self) -> None:
        self.stop()
        self.start()

    def shutdown(self) -> None:
        self.stop()

    # ------------------------------------------------------------- comandos UI
    def set_simulated(self, simulated: bool) -> None:
        with self._lock:
            self._desired_simulated = bool(simulated)

    def toggle_pause(self) -> None:
        self._enqueue_pause_op("toggle")
        self._emergency_release()

    def set_paused(self, paused: bool) -> None:
        self._enqueue_pause_op("pause" if paused else "resume")
        if paused:
            self._emergency_release()

    def set_calibration_mode(self, active: bool) -> None:
        with self._lock:
            self._calibrating = bool(active)
            if active:
                self._pause_ops.clear()
        if active:
            self._emergency_release()

    def _enqueue_pause_op(self, op: str) -> None:
        with self._lock:
            self._pause_ops.append(op)

    def _drain_pause_ops(self) -> list[str]:
        with self._lock:
            ops = list(self._pause_ops)
            self._pause_ops.clear()
            return ops

    def _emergency_release(self) -> None:
        with self._lock:
            output = self._output
        if output is not None:
            try:
                output.release_all()
            except Exception:  # pragma: no cover - protección defensiva
                logger.exception("No se pudieron liberar los botones")

    def _on_hotkey(self) -> None:
        self.toggle_pause()

    # -------------------------------------------------------- cambios de ajustes
    def _commit(self, config: AppConfig) -> AppConfig:
        clean = config.sanitized()
        with self._lock:
            self._config = clean
            self._settings_dirty = True
        try:
            save_config(clean, self._config_file)
        except OSError:
            logger.exception("No se pudo guardar la configuración")
        return clean

    def update_config(self, config: AppConfig) -> None:
        self._commit(config)

    def set_smoothing(self, smoothing: int) -> None:
        config = self.config
        config.pointer.smoothing = int(smoothing)
        self._commit(config)

    def set_stabilization(self, stabilization: int) -> None:
        config = self.config
        config.pointer.stabilization = int(stabilization)
        self._commit(config)

    def set_scroll_gain(self, gain: float) -> None:
        config = self.config
        config.gesture = replace(config.gesture, scroll_gain=float(gain))
        self._commit(config)

    def set_pause_with_gestures(self, enabled: bool) -> None:
        """Activa o desactiva la pausa opcional por puño/palma."""
        config = self.config
        config.gesture = replace(config.gesture, pause_with_gestures=bool(enabled))
        self._commit(config)

    # ------------------------------------------------------- teclado en pantalla
    def set_keyboard_settings(self, settings: KeyboardSettings) -> None:
        config = self.config
        config.keyboard = settings.sanitized()
        self._commit(config)

    def set_keyboard_anchor(
        self, anchor_x: float, anchor_y: float, scale: float | None = None
    ) -> None:
        """Guarda una nueva posición (y opcionalmente escala) del teclado."""
        config = self.config
        keyboard = config.keyboard
        updated = replace(
            keyboard,
            position=KeyboardPosition.CUSTOM,
            anchor_x=float(anchor_x),
            anchor_y=float(anchor_y),
            scale=float(scale) if scale is not None else keyboard.scale,
        )
        config.keyboard = updated.sanitized()
        self._commit(config)

    def reset_keyboard_settings(self) -> None:
        config = self.config
        config.keyboard = KeyboardSettings()
        self._commit(config)

    def toggle_keyboard(self) -> None:
        with self._lock:
            self._keyboard_ops.append("toggle")

    def set_keyboard_open(self, is_open: bool) -> None:
        with self._lock:
            self._keyboard_ops.append("open" if is_open else "close")

    def _drain_keyboard_ops(self) -> list[str]:
        with self._lock:
            ops = list(self._keyboard_ops)
            self._keyboard_ops.clear()
            return ops

    # ------------------------------------------------------------- dictado por voz
    def set_voice_listening(self, enabled: bool) -> None:
        code = voice_code(self.config.keyboard.language)
        if enabled:
            if self.config.keyboard.voice_enabled:
                self._voice.start(code)
        else:
            self._voice.stop()

    def toggle_voice(self) -> None:
        keyboard = self.config.keyboard
        if not keyboard.voice_enabled:
            return
        self._voice.toggle(voice_code(keyboard.language))

    def _publish_voice_snapshot(self) -> None:
        snap = replace(
            self.latest_snapshot(),
            voice_state=self._voice.state,
            voice_partial=self._voice.partial,
            voice_status=self._voice.message,
        )
        self._publish(snap)

    def _on_voice_state(self, _state: str, _message: str) -> None:
        self._publish_voice_snapshot()

    def _on_voice_partial(self, _partial: str) -> None:
        self._publish_voice_snapshot()

    def _on_voice_text(self, text: str) -> None:
        clean = text.strip()
        if not clean:
            return
        with self._lock:
            output = self._output
        if output is None:
            return
        suffix = "" if clean[-1] in " \t\n.,;:!?¡¿" else " "
        output.type_text(clean + suffix)

    def set_active_region(self, region: ActiveRegion) -> None:
        config = self.config
        config.pointer = config.pointer.with_region(region).sanitized()
        with self._lock:
            self._preview_region = None
        self._commit(config)

    def set_preview_region(self, region: ActiveRegion | None) -> None:
        """Muestra una zona provisional en la vista previa sin guardarla."""
        with self._lock:
            if region is None:
                self._preview_region = None
            else:
                clean = self.config.pointer.with_region(region).active_region
                self._preview_region = clean

    def set_actions(self, actions: ActionBindings) -> None:
        config = self.config
        config.actions = actions.sanitized()
        self._commit(config)

    def set_show_hud(self, show: bool) -> None:
        config = self.config
        config.show_hud = bool(show)
        self._commit(config)

    def set_hand_mode(self, mode: HandMode) -> None:
        config = self.config
        config.hand_mode = mode if isinstance(mode, HandMode) else HandMode.SINGLE
        self._commit(config)

    def set_pointer_hand(self, side: HandSide) -> None:
        config = self.config
        config.pointer_hand = side if isinstance(side, HandSide) else HandSide.RIGHT
        self._commit(config)

    def reset_pointer_settings(self) -> None:
        config = self.config
        config.pointer = config.pointer.with_region(DEFAULT_REGION)
        config.pointer.smoothing = 50
        config.pointer.stabilization = DEFAULT_STABILIZATION
        config.gesture = replace(config.gesture, scroll_gain=18.0)
        self._commit(config)

    # -------------------------------------------------------------- callbacks
    def _publish(self, snapshot: RuntimeSnapshot) -> None:
        with self._lock:
            self._snapshot = snapshot
        callback = self._on_snapshot
        if callback is not None:
            try:
                callback(snapshot)
            except Exception:  # pragma: no cover - la UI no debe tumbar el worker
                logger.exception("Error en el callback de estado")

    def _publish_preview(self, preview: np.ndarray) -> None:
        callback = self._on_preview
        if callback is not None:
            try:
                callback(preview)
            except Exception:  # pragma: no cover - la UI no debe tumbar el worker
                logger.exception("Error en el callback de vista previa")

    def _loading_snapshot(self, notice: str) -> RuntimeSnapshot:
        with self._lock:
            simulated = self._desired_simulated
            region = self._preview_region or self._config.pointer.active_region
            actions = self._config.actions
            hand_mode = self._config.hand_mode
            pointer_hand = self._config.pointer_hand
            pause_with_gestures = self._config.gesture.pause_with_gestures
            keyboard = self._config.keyboard
        return RuntimeSnapshot(
            loading=True,
            notice=notice,
            simulated=simulated,
            pause_with_gestures=pause_with_gestures,
            hand_mode=hand_mode,
            pointer_hand=pointer_hand,
            active_region=region,
            actions=actions,
            keyboard=keyboard,
        )

    def _on_model_progress(self, received: int, total: int) -> None:
        now = time.monotonic()
        if now - self._last_progress_emit < 0.35:
            return
        self._last_progress_emit = now
        mb = received / (1024 * 1024)
        if total > 0:
            notice = f"Descargando modelo de manos… {mb:.1f} MB ({received * 100 // total} %)"
        else:
            notice = f"Descargando modelo de manos… {mb:.1f} MB"
        self._publish(self._loading_snapshot(notice))

    # ------------------------------------------------------------- hilo worker
    def _run(self) -> None:
        output: PointerOutput | None = None
        camera: CameraStream | None = None
        detector: MediaPipeHandDetector | None = None
        engine: GestureRouter | None = None
        final_error: str | None = None

        try:
            with self._lock:
                config = copy.deepcopy(self._config)
                simulated = self._desired_simulated
            camera_cfg = config.camera
            region: ActiveRegion = config.pointer.active_region
            self._publish(self._loading_snapshot("Preparando modelo de manos…"))
            model_path = ensure_model(progress=self._on_model_progress)

            self._publish(self._loading_snapshot("Abriendo la cámara…"))
            camera = self._camera_factory(camera_cfg)
            camera.open()
            detector = self._detector_factory(model_path)

            backend = self._backend_factory(simulated)
            output = PointerOutput(backend, smooth_ms=config.pointer.output_smoothing_ms)
            output.start()
            with self._lock:
                self._output = output

            engine = GestureRouter(
                config.gesture,
                config.actions,
                config.hand_mode,
                config.pointer_hand,
            )
            keyboard_engine = KeyboardEngine(config.keyboard)
            hand_mode = config.hand_mode
            pointer_hand = config.pointer_hand
            mapper = PointerMapper(
                region, config.pointer.smoothing, config.pointer.stabilization
            )

            fps = 0.0
            inference_ms = 0.0
            last_frame_time: float | None = None
            last_snapshot_emit = 0.0
            state_emit_interval = 0.05  # 20 Hz para la interfaz
            was_calibrating = False
            calib_was_paused = False
            backend_error: str | None = None
            frame_error: str | None = None
            consecutive_read_failures = 0

            ready = RuntimeSnapshot(
                running=True,
                loading=False,
                notice="",
                simulated=output.simulated,
                paused=engine.paused,
                pause_with_gestures=engine.settings.pause_with_gestures,
                hand_mode=hand_mode,
                pointer_hand=pointer_hand,
                active_region=region,
                pointer_norm=output.current_position(),
                actions=engine.actions,
                keyboard=keyboard_engine.settings,
            )
            last_snapshot_emit = time.monotonic()
            self._publish(ready)

            while not self._stop.is_set():
                frame = camera.read()
                if frame is None:
                    consecutive_read_failures += 1
                    if consecutive_read_failures == 15:
                        self._publish(self._loading_snapshot("Se perdió la señal de la cámara; reintentando…"))
                    if consecutive_read_failures >= 90:
                        raise CameraError("La cámara dejó de responder. Desconéctala y vuelve a intentarlo.")
                    self._stop.wait(0.02)
                    continue
                consecutive_read_failures = 0

                # Espejo horizontal: mover la mano a la derecha mueve el cursor a la derecha.
                frame = cv2.flip(frame, 1)
                now = time.monotonic()

                calibrating = self._is_calibrating()
                # Cambios de modo de pausa (botón, atajo global o calibración).
                if not calibrating:
                    pause_ops = self._drain_pause_ops()
                    for op in pause_ops:
                        self._apply_pause_op(op, engine, output, mapper, now)
                    if pause_ops:
                        # Pausar detiene también el teclado y el dictado por seguridad.
                        keyboard_engine.close()
                        self._voice.stop(flush=False)
                else:
                    self._drain_pause_ops()

                # Apertura/cierre manual del teclado (botón del panel/bandeja).
                if not calibrating:
                    for op in self._drain_keyboard_ops():
                        was_open = keyboard_engine.is_open
                        if op == "toggle":
                            keyboard_engine.toggle()
                        elif op == "open":
                            keyboard_engine.set_open(True)
                        else:
                            keyboard_engine.set_open(False)
                        if keyboard_engine.is_open and not was_open:
                            for command in engine.release_holds(now):
                                self._execute(command, mapper, output, now)
                            output.release_all()
                            mapper.reset()
                else:
                    self._drain_keyboard_ops()

                if calibrating and not was_calibrating:
                    calib_was_paused = engine.paused
                    engine.force_pause(now)
                    keyboard_engine.close()
                    self._voice.stop(flush=False)
                    output.release_all()
                    mapper.reset()
                if not calibrating and was_calibrating and not calib_was_paused:
                    engine.force_resume(now)
                    mapper.reset()
                was_calibrating = calibrating

                # Ajustes en caliente (suavizado, scroll, zona activa…).
                updated = self._take_settings_update()
                if updated is not None:
                    new_cfg, region = updated
                    previous_actions = engine.actions
                    previous_hands = (engine.mode, engine.pointer_hand)
                    engine.set_settings(new_cfg.gesture)
                    engine.set_actions(new_cfg.actions)
                    previous_keyboard = keyboard_engine.settings
                    keyboard_engine.set_settings(new_cfg.keyboard)
                    if not new_cfg.keyboard.voice_enabled:
                        self._voice.stop(flush=False)
                    elif (
                        previous_keyboard.language is not new_cfg.keyboard.language
                        and self._voice.is_listening
                    ):
                        self._voice.start(voice_code(new_cfg.keyboard.language))
                    if previous_hands != (new_cfg.hand_mode, new_cfg.pointer_hand):
                        release_commands = engine.set_mode(
                            new_cfg.hand_mode, new_cfg.pointer_hand, now
                        )
                        for command in release_commands:
                            self._execute(command, mapper, output, now)
                        output.release_all()
                        mapper.reset()
                        hand_mode = new_cfg.hand_mode
                        pointer_hand = new_cfg.pointer_hand
                    if previous_actions != engine.actions:
                        # El motor canceló pinza/arrastre en curso; liberamos
                        # también el botón físico para no dejarlo pulsado.
                        output.release_all()
                    mapper.set_settings(
                        region,
                        new_cfg.pointer.smoothing,
                        new_cfg.pointer.stabilization,
                    )
                    output.set_smoothing(new_cfg.pointer.output_smoothing_ms)

                # Cambio entre simulación y control real.
                with self._lock:
                    desired = self._desired_simulated
                if desired != output.simulated:
                    try:
                        output.replace_backend(self._backend_factory(desired))
                        backend_error = None
                        mapper.reset()
                        logger.info("Backend de puntero cambiado a %s", output.backend_name)
                    except Exception as exc:
                        logger.exception("No se pudo cambiar el backend de puntero")
                        backend_error = f"No se pudo activar el control real: {exc}"
                        with self._lock:
                            self._desired_simulated = output.simulated
                        output.release_all()

                started = time.perf_counter()
                try:
                    observations = detector.detect_hands(frame, int(now * 1000))
                except DetectorError as exc:
                    logger.exception("Fallo del detector")
                    frame_error = str(exc)
                    observations = ()
                else:
                    frame_error = None
                inference_ms = (time.perf_counter() - started) * 1000.0

                pointer_obs, action_obs = route_observations(
                    observations, hand_mode, pointer_hand
                )

                # Sonda para el asistente de calibración (independiente del motor).
                probe = CalibrationProbe()
                probe_features: HandFeatures | None = None
                if pointer_obs is not None:
                    try:
                        probe_features = HandGeometry(pointer_obs).features()
                        probe = CalibrationProbe(
                            hand_present=True,
                            index_tip=(probe_features.index_tip_x, probe_features.index_tip_y),
                            pointing=probe_features.is_point,
                        )
                    except Exception:  # pragma: no cover - geometría defensiva
                        logger.debug("No se pudieron calcular características", exc_info=True)
                with self._lock:
                    self._probe = probe

                current_region = self._current_region()
                screen_rect = output.screen_rect()
                screen_aspect = (
                    screen_rect.width / screen_rect.height if screen_rect.height > 0 else 16 / 9
                )
                kb_settings = keyboard_engine.settings
                kb_layout_aspect = keyboard_engine.layout().aspect()
                kb_rect = keyboard_rect_norm(kb_settings, screen_aspect, kb_layout_aspect)

                if calibrating:
                    keyboard_engine.close()
                    kb_result = KeyboardResult(
                        open=False,
                        layer=keyboard_engine.layer,
                        shifted=keyboard_engine.shifted,
                        caps=keyboard_engine.caps,
                    )
                else:
                    if hand_mode is HandMode.TWO_HANDS:
                        active_side = pointer_hand
                    elif pointer_obs is not None:
                        active_side = observation_side(pointer_obs) or pointer_hand
                    else:
                        active_side = pointer_hand
                    kb_result = keyboard_engine.process(
                        observations,
                        now,
                        active_region=current_region,
                        keyboard_rect=kb_rect,
                        active_side=active_side,
                    )

                for text in kb_result.texts:
                    output.type_text(text)
                closed_by_gesture = False
                for special in kb_result.specials:
                    if special == "voice_toggle":
                        # Mini botón de micrófono del teclado pulsado con el dedo.
                        self.toggle_voice()
                    elif special == "keyboard_close":
                        keyboard_engine.set_open(False)
                        closed_by_gesture = True
                    else:
                        output.press_key(special)
                if closed_by_gesture:
                    kb_result = replace(
                        kb_result,
                        open=False,
                        finger_points=(),
                        highlighted_key_id=None,
                        highlight_progress=0.0,
                    )

                if calibrating:
                    result = EngineResult(
                        gesture=Gesture.PAUSED,
                        hand_present=bool(pointer_obs or action_obs),
                        paused=True,
                    )
                    pointer_present = pointer_obs is not None
                    action_present = action_obs is not None
                elif kb_result.suppress_gestures:
                    release_commands = engine.release_holds(now)
                    if kb_result.toggled and kb_result.open:
                        output.release_all()
                        mapper.reset()
                    result = EngineResult(
                        commands=release_commands,
                        gesture=Gesture.NEUTRAL,
                        hand_present=bool(observations),
                        paused=engine.paused,
                    )
                    pointer_present = pointer_obs is not None
                    action_present = action_obs is not None
                else:
                    result = engine.process(observations, now)
                    pointer_present = engine.pointer_present
                    action_present = engine.action_present

                for command in result.commands:
                    self._execute(command, mapper, output, now)

                if last_frame_time is not None:
                    dt = now - last_frame_time
                    if dt > 1e-4:
                        instant = 1.0 / dt
                        fps = instant if fps <= 0.0 else fps * 0.9 + instant * 0.1
                last_frame_time = now
                current_region = self._current_region()

                snapshot = RuntimeSnapshot(
                    running=True,
                    loading=False,
                    error=frame_error or backend_error or output.error,
                    notice="",
                    simulated=output.simulated,
                    paused=result.paused,
                    gesture=result.gesture,
                    hold_action=result.hold_action,
                    hold_progress=result.hold_progress,
                    pause_with_gestures=engine.settings.pause_with_gestures,
                    hand_present=result.hand_present,
                    hand_mode=hand_mode,
                    pointer_hand=pointer_hand,
                    pointer_present=pointer_present,
                    action_present=action_present,
                    fps=fps,
                    inference_ms=inference_ms,
                    scroll_direction=result.scroll_direction,
                    pointer_norm=output.current_position(),
                    active_region=current_region,
                    dragging=result.dragging,
                    actions=engine.actions,
                    keyboard=kb_settings,
                    keyboard_open=kb_result.open,
                    keyboard_rect=kb_rect,
                    keyboard_summon_progress=kb_result.summon_progress,
                    finger_points=kb_result.finger_points if kb_result.open else (),
                    keyboard_highlight=kb_result.highlighted_key_id,
                    keyboard_highlight_progress=kb_result.highlight_progress,
                    keyboard_layer=kb_result.layer,
                    keyboard_shifted=kb_result.shifted,
                    keyboard_caps=kb_result.caps,
                    voice_state=self._voice.state,
                    voice_partial=self._voice.partial,
                    voice_status=self._voice.message,
                )
                with self._lock:
                    self._snapshot = snapshot
                emit_now = time.monotonic()
                if (
                    emit_now - last_snapshot_emit >= state_emit_interval
                    or frame_error is not None
                ):
                    last_snapshot_emit = emit_now
                    callback = self._on_snapshot
                    if callback is not None:
                        try:
                            callback(snapshot)
                        except Exception:  # pragma: no cover
                            logger.exception("Error en el callback de estado")

                # En el modo dos manos la tijera y las acciones son cosa de la
                # mano de acciones; en el de una mano, de la única mano.
                guide_obs: HandObservation | None = (
                    action_obs if hand_mode is HandMode.TWO_HANDS else pointer_obs
                )
                actions_now = engine.actions
                scissor_guide: ScissorGuide | None = None
                if (
                    not calibrating
                    and guide_obs is not None
                    and (
                        actions_now.left_click is Trigger.SCISSOR
                        or actions_now.right_click is Trigger.SCISSOR
                    )
                ):
                    try:
                        if guide_obs is pointer_obs and probe_features is not None:
                            guide_features = probe_features
                        else:
                            guide_features = HandGeometry(guide_obs).features()
                        scissor_guide = ScissorGuide(
                            phase=engine.scissor_phase,
                            two_fingers=guide_features.is_scissor_pose,
                            middle_raised=guide_features.middle_raised,
                        )
                    except Exception:  # pragma: no cover - geometría defensiva
                        scissor_guide = None
                        logger.debug("No se pudo preparar la guía de tijera", exc_info=True)

                preview_hands: list[PreviewHand] | None = None
                preview_obs: HandObservation | None
                if hand_mode is HandMode.TWO_HANDS:
                    preview_hands = []
                    if pointer_obs is not None:
                        preview_hands.append(
                            PreviewHand(
                                observation=pointer_obs,
                                role="pointer",
                                label=f"Puntero · {_side_label(pointer_hand)}",
                            )
                        )
                    if action_obs is not None:
                        preview_hands.append(
                            PreviewHand(
                                observation=action_obs,
                                role="actions",
                                label=f"Acciones · {_side_label(pointer_hand.opposite)}",
                            )
                        )
                    preview_obs = guide_obs if guide_obs is not None else pointer_obs
                else:
                    preview_obs = pointer_obs

                preview = render_preview(
                    frame,
                    preview_obs,
                    active_region=current_region,
                    pointer_norm=output.current_position(),
                    width=PREVIEW_WIDTH,
                    height=PREVIEW_HEIGHT,
                    scissor=scissor_guide,
                    hands=preview_hands,
                    keyboard_points=kb_result.finger_points if kb_result.open else (),
                )
                self._publish_preview(preview)

                # Limitar la cadencia al FPS configurado (si la cámara va más rápido).
                frame_interval = 1.0 / max(config.camera.fps, 10)
                elapsed = time.monotonic() - now
                if elapsed < frame_interval:
                    self._stop.wait(frame_interval - elapsed)

        except (ModelError, CameraError, DetectorError) as exc:
            final_error = str(exc)
            logger.error("AeroPointer no pudo iniciar: %s", exc)
        except Exception as exc:  # pragma: no cover - errores inesperados
            final_error = f"Error inesperado: {exc}"
            logger.exception("Error inesperado en el hilo de trabajo")
        finally:
            self._voice.stop(flush=False)
            with self._lock:
                self._output = None
            if output is not None:
                try:
                    output.close()
                except Exception:  # pragma: no cover
                    logger.exception("Error cerrando la salida de puntero")
            if detector is not None:
                try:
                    detector.close()
                except Exception:  # pragma: no cover
                    logger.exception("Error cerrando el detector")
            if camera is not None:
                try:
                    camera.close()
                except Exception:  # pragma: no cover
                    logger.exception("Error cerrando la cámara")

            base = self.latest_snapshot()
            with self._lock:
                simulated_now = self._desired_simulated
                region_now = self._preview_region or self._config.pointer.active_region
                actions_now = self._config.actions
                hand_mode_now = self._config.hand_mode
                pointer_hand_now = self._config.pointer_hand
                keyboard_now = self._config.keyboard
            final = replace(
                base,
                running=False,
                loading=False,
                error=final_error,
                notice="" if final_error else "Detenido",
                simulated=simulated_now,
                paused=engine.paused if engine is not None else False,
                gesture=Gesture.NO_HAND,
                hold_action=None,
                hold_progress=0.0,
                hand_present=False,
                hand_mode=hand_mode_now,
                pointer_hand=pointer_hand_now,
                pointer_present=False,
                action_present=False,
                fps=0.0,
                inference_ms=0.0,
                scroll_direction=0,
                active_region=region_now,
                dragging=False,
                actions=actions_now,
                keyboard=keyboard_now,
                keyboard_open=False,
                keyboard_summon_progress=0.0,
                finger_points=(),
                keyboard_highlight=None,
                keyboard_highlight_progress=0.0,
                voice_state="off",
                voice_partial="",
                voice_status="",
            )
            self._publish(final)

    # ------------------------------------------------------------ helpers worker
    def _is_calibrating(self) -> bool:
        with self._lock:
            return self._calibrating

    def _current_region(self) -> ActiveRegion:
        with self._lock:
            return self._preview_region or self._config.pointer.active_region

    def _take_settings_update(self) -> tuple[AppConfig, ActiveRegion] | None:
        with self._lock:
            if not self._settings_dirty:
                return None
            self._settings_dirty = False
            config = copy.deepcopy(self._config)
        return config, config.pointer.active_region

    @staticmethod
    def _apply_pause_op(
        op: str,
        engine: GestureRouter,
        output: PointerOutput,
        mapper: PointerMapper,
        now: float,
    ) -> None:
        if op == "toggle":
            if engine.paused:
                engine.force_resume(now)
            else:
                engine.force_pause(now)
                output.release_all()
            mapper.reset()
        elif op == "pause" and not engine.paused:
            engine.force_pause(now)
            output.release_all()
            mapper.reset()
        elif op == "resume" and engine.paused:
            engine.force_resume(now)
            mapper.reset()

    @staticmethod
    def _execute(
        command: PointerCommand,
        mapper: PointerMapper,
        output: PointerOutput,
        now: float,
    ) -> None:
        if isinstance(command, MoveTo):
            nx, ny = mapper.map(command.x, command.y, now)
            output.set_target(nx, ny)
        elif isinstance(command, ButtonDown):
            output.button_down(command.button)
        elif isinstance(command, ButtonUp):
            output.button_up(command.button)
        elif isinstance(command, Click):
            output.click(command.button)
        elif isinstance(command, Scroll):
            output.scroll(command.dx, command.dy)
