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
from aeropointer.core.gesture_engine import ActionBindings, GestureEngine
from aeropointer.core.landmarks import HandGeometry
from aeropointer.core.types import (
    ButtonDown,
    ButtonUp,
    Click,
    EngineResult,
    Gesture,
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
from aeropointer.vision.camera import CameraError, CameraStream
from aeropointer.vision.detector import DetectorError, MediaPipeHandDetector
from aeropointer.vision.model import ModelError, ensure_model
from aeropointer.vision.overlay import ScissorGuide, render_preview

logger = logging.getLogger(__name__)

PREVIEW_WIDTH = 640
PREVIEW_HEIGHT = 360
DEFAULT_REGION: ActiveRegion = (0.18, 0.14, 0.82, 0.78)

SnapshotCallback = Callable[["RuntimeSnapshot"], None]
PreviewCallback = Callable[[np.ndarray], None]
BackendFactory = Callable[[bool], MouseBackend]
DetectorFactory = Callable[[Path], MediaPipeHandDetector]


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
    hand_present: bool = False
    fps: float = 0.0
    inference_ms: float = 0.0
    scroll_direction: int = 0
    pointer_norm: tuple[float, float] = (0.5, 0.5)
    active_region: ActiveRegion = DEFAULT_REGION
    dragging: bool = False
    actions: ActionBindings = field(default_factory=ActionBindings)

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
            active_region=self._config.pointer.active_region,
            actions=self._config.actions,
        )
        self._last_progress_emit = 0.0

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
        return RuntimeSnapshot(
            loading=True,
            notice=notice,
            simulated=simulated,
            active_region=region,
            actions=actions,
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
        engine: GestureEngine | None = None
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

            engine = GestureEngine(config.gesture, config.actions)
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
                active_region=region,
                pointer_norm=output.current_position(),
                actions=engine.actions,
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
                    for op in self._drain_pause_ops():
                        self._apply_pause_op(op, engine, output, mapper, now)
                else:
                    self._drain_pause_ops()

                if calibrating and not was_calibrating:
                    calib_was_paused = engine.paused
                    engine.force_pause(now)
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
                    engine.set_settings(new_cfg.gesture)
                    engine.set_actions(new_cfg.actions)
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
                    observation = detector.detect(frame, int(now * 1000))
                except DetectorError as exc:
                    logger.exception("Fallo del detector")
                    frame_error = str(exc)
                    observation = None
                else:
                    frame_error = None
                inference_ms = (time.perf_counter() - started) * 1000.0

                # Sonda para el asistente de calibración (independiente del motor).
                probe = CalibrationProbe()
                features = None
                if observation is not None:
                    try:
                        features = HandGeometry(observation).features()
                        probe = CalibrationProbe(
                            hand_present=True,
                            index_tip=(features.index_tip_x, features.index_tip_y),
                            pointing=features.is_point,
                        )
                    except Exception:  # pragma: no cover - geometría defensiva
                        logger.debug("No se pudieron calcular características", exc_info=True)
                with self._lock:
                    self._probe = probe

                if calibrating:
                    result = EngineResult(
                        gesture=Gesture.PAUSED,
                        hand_present=observation is not None,
                        paused=True,
                    )
                else:
                    result = engine.process(observation, now)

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
                    hand_present=result.hand_present,
                    fps=fps,
                    inference_ms=inference_ms,
                    scroll_direction=result.scroll_direction,
                    pointer_norm=output.current_position(),
                    active_region=current_region,
                    dragging=result.dragging,
                    actions=engine.actions,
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

                scissor_guide: ScissorGuide | None = None
                actions_now = engine.actions
                if (
                    not calibrating
                    and observation is not None
                    and features is not None
                    and (
                        actions_now.left_click is Trigger.SCISSOR
                        or actions_now.right_click is Trigger.SCISSOR
                    )
                ):
                    scissor_guide = ScissorGuide(
                        phase=engine.scissor_phase,
                        two_fingers=features.is_scissor_pose,
                        middle_raised=features.middle_raised,
                    )

                preview = render_preview(
                    frame,
                    observation,
                    active_region=current_region,
                    pointer_norm=output.current_position(),
                    width=PREVIEW_WIDTH,
                    height=PREVIEW_HEIGHT,
                    scissor=scissor_guide,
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
                fps=0.0,
                inference_ms=0.0,
                scroll_direction=0,
                active_region=region_now,
                dragging=False,
                actions=actions_now,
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
        engine: GestureEngine,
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
