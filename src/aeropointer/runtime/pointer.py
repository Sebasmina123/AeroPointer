"""Mapeo mano→pantalla y salida de puntero interpolada."""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable

from aeropointer.core.filters import OneEuroAxis
from aeropointer.core.mathutil import clamp, lerp
from aeropointer.core.types import Button
from aeropointer.platform.base import MouseBackend, ScreenRect

logger = logging.getLogger(__name__)

ActiveRegion = tuple[float, float, float, float]


class PointerMapper:
    """Convierte la posición del índice en coordenadas normalizadas de pantalla.

    Aplica la zona activa calibrada, recorta a [0, 1], suaviza con One Euro y
    añade una segunda etapa de *estabilización* (banda muerta) que congela el
    cursor ante micro-temblores sin añadir inercia apreciable al movimiento.
    ``smoothing`` va de 0 (muy reactivo) a 100 (muy estable); ``stabilization``
    va de 0 (sin banda muerta) a 100 (máxima supresión del temblor).
    """

    MAX_DEADBAND = 0.012

    def __init__(
        self,
        region: ActiveRegion = (0.18, 0.14, 0.82, 0.78),
        smoothing: int = 50,
        stabilization: int = 0,
    ) -> None:
        self._x_min = 0.0
        self._x_max = 1.0
        self._y_min = 0.0
        self._y_max = 1.0
        self._filter = OneEuroAxis()
        self._deadband = 0.0
        self._out = (0.0, 0.0)
        self._initialized = False
        self._last_raw = (0.0, 0.0)
        self._raw_static_frames = 0
        self.set_settings(region, smoothing, stabilization)

    def set_settings(
        self, region: ActiveRegion, smoothing: int, stabilization: int = 0
    ) -> None:
        x0, y0, x1, y1 = region
        self._x_min = float(x0)
        self._x_max = float(x1) if x1 > x0 else x0 + 1e-3
        self._y_min = float(y0)
        self._y_max = float(y1) if y1 > y0 else y0 + 1e-3
        t = clamp(float(smoothing) / 100.0, 0.0, 1.0)
        # Menos temblor en reposo que el ajuste inicial (min_cutoff más bajo)
        # pero sin volverse lento al moverse: beta más alto abre el filtro en
        # cuanto aparece velocidad.
        min_cutoff = lerp(2.0, 0.55, t)
        beta = lerp(7.5, 2.0, t)
        self._filter = OneEuroAxis(min_cutoff=min_cutoff, beta=beta, d_cutoff=1.0)
        s = clamp(float(stabilization) / 100.0, 0.0, 1.0)
        self._deadband = self.MAX_DEADBAND * s
        self._initialized = False
        self._raw_static_frames = 0

    def reset(self) -> None:
        self._filter.reset()
        self._initialized = False
        self._raw_static_frames = 0

    def to_screen_fraction(self, hand_x: float, hand_y: float) -> tuple[float, float]:
        nx = clamp((hand_x - self._x_min) / (self._x_max - self._x_min), 0.0, 1.0)
        ny = clamp((hand_y - self._y_min) / (self._y_max - self._y_min), 0.0, 1.0)
        return nx, ny

    def map(self, hand_x: float, hand_y: float, timestamp: float) -> tuple[float, float]:
        raw_x, raw_y = self.to_screen_fraction(hand_x, hand_y)
        fx, fy = self._filter.filter(raw_x, raw_y, timestamp)

        if not self._initialized:
            self._initialized = True
            self._out = (fx, fy)
            self._last_raw = (raw_x, raw_y)
            self._raw_static_frames = 0
            return self._out

        # Si la señal de entrada es idéntica fotograma a fotograma (mano
        # quieta de verdad o pruebas sintéticas), dejamos que el filtro converja
        # hasta el objetivo exacto en lugar de quedarse a una banda muerta.
        if (
            abs(raw_x - self._last_raw[0]) <= 1e-5
            and abs(raw_y - self._last_raw[1]) <= 1e-5
        ):
            self._raw_static_frames += 1
        else:
            self._raw_static_frames = 0
        self._last_raw = (raw_x, raw_y)

        out_x, out_y = self._out
        if self._deadband <= 0.0 or self._raw_static_frames >= 2:
            out_x, out_y = fx, fy
        elif math.hypot(fx - out_x, fy - out_y) > self._deadband:
            # El movimiento supera la banda muerta: seguimos la señal filtrada.
            out_x, out_y = fx, fy
        self._out = (out_x, out_y)
        return self._out


class PointerOutput:
    """Ejecuta los comandos de puntero y suaviza el movimiento hasta ``rate_hz``.

    Un hilo propio mueve el cursor a 120 Hz interpolando hacia el último
    objetivo, aunque la cámara entregue fotogramas a 30 FPS. Los botones, el
    clic y la rueda se ejecutan de inmediato y de forma serializada con el
    movimiento mediante un lock.
    """

    def __init__(
        self,
        backend: MouseBackend,
        smooth_ms: int = 14,
        rate_hz: float = 120.0,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._lock = threading.RLock()
        self._backend = backend
        self._tau = max(0.0, float(smooth_ms)) / 1000.0
        self._rate = max(30.0, rate_hz)
        self._clock = clock
        self._current = (0.5, 0.5)
        self._target = (0.5, 0.5)
        self._last_px: tuple[int, int] | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_step_time: float | None = None
        self._consecutive_errors = 0
        self._error: str | None = None
        self._reset_to_backend_cursor()

    # ------------------------------------------------------------------ estado
    @property
    def simulated(self) -> bool:
        return self._backend.simulated

    @property
    def backend_name(self) -> str:
        return self._backend.name

    @property
    def error(self) -> str | None:
        with self._lock:
            return self._error

    def current_position(self) -> tuple[float, float]:
        with self._lock:
            return self._current

    def target_position(self) -> tuple[float, float]:
        with self._lock:
            return self._target

    def _reset_to_backend_cursor(self) -> None:
        backend = self._backend
        rect = backend.screen_rect()
        cx, cy = backend.cursor_position()
        nx = clamp((cx - rect.left) / max(rect.width - 1, 1), 0.0, 1.0)
        ny = clamp((cy - rect.top) / max(rect.height - 1, 1), 0.0, 1.0)
        self._current = (nx, ny)
        self._target = (nx, ny)
        self._last_px = (cx, cy)
        self._last_step_time = None

    # ---------------------------------------------------------------- ciclo vida
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="AeroPointerOutput", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        interval = 1.0 / self._rate
        while not self._stop.wait(interval):
            try:
                with self._lock:
                    self._step(self._clock())
                    self._consecutive_errors = 0
                    self._error = None
            except Exception as exc:  # pragma: no cover - protección del hilo
                self._consecutive_errors += 1
                with self._lock:
                    self._error = str(exc)
                if self._consecutive_errors in (1, 100) or self._consecutive_errors % 1000 == 0:
                    logger.exception("Error moviendo el puntero (%d)", self._consecutive_errors)

    def _step(self, now: float) -> None:
        if self._last_step_time is None:
            dt = 1.0 / self._rate
        else:
            dt = clamp(now - self._last_step_time, 0.0, 0.05)
        self._last_step_time = now

        tx, ty = self._target
        cx, cy = self._current
        if (tx, ty) != (cx, cy):
            alpha = 1.0 if self._tau <= 0.0 else 1.0 - math.exp(-dt / self._tau)
            nx = cx + (tx - cx) * alpha
            ny = cy + (ty - cy) * alpha
            if math.hypot(tx - nx, ty - ny) < 0.0004:
                nx, ny = tx, ty
            self._current = (nx, ny)
        self._apply_cursor()

    def _apply_cursor(self) -> None:
        rect = self._backend.screen_rect()
        cx, cy = self._current
        px = rect.left + round(cx * max(rect.width - 1, 1))
        py = rect.top + round(cy * max(rect.height - 1, 1))
        if self._last_px != (px, py):
            self._backend.move_to(px, py)
            self._last_px = (px, py)

    def set_smoothing(self, smooth_ms: int) -> None:
        with self._lock:
            self._tau = max(0.0, float(smooth_ms)) / 1000.0

    # ---------------------------------------------------------------- comandos
    def set_target(self, nx: float, ny: float) -> None:
        with self._lock:
            self._target = (clamp(nx, 0.0, 1.0), clamp(ny, 0.0, 1.0))

    def _snap_to_target(self) -> None:
        self._current = self._target
        self._apply_cursor()

    def button_down(self, button: Button) -> None:
        with self._lock:
            self._snap_to_target()
            self._backend.button_down(button)

    def button_up(self, button: Button) -> None:
        with self._lock:
            self._backend.button_up(button)

    def click(self, button: Button) -> None:
        with self._lock:
            self._snap_to_target()
            self._backend.click(button)

    def scroll(self, dx: int, dy: int) -> None:
        with self._lock:
            self._backend.scroll(dx, dy)

    def screen_rect(self) -> ScreenRect:
        with self._lock:
            return self._backend.screen_rect()

    def type_text(self, text: str) -> None:
        with self._lock:
            self._backend.type_text(text)

    def press_key(self, key: str) -> None:
        with self._lock:
            self._backend.press_key(key)

    def release_all(self) -> None:
        with self._lock:
            self._backend.release_all()

    # ------------------------------------------------------------- backend swap
    def replace_backend(self, backend: MouseBackend) -> None:
        """Detiene el hilo, libera el backend anterior y arranca con el nuevo."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None

        old = self._backend
        try:
            with self._lock:
                old.release_all()
                old.close()
        except Exception:  # pragma: no cover - protección defensiva
            logger.exception("Error cerrando el backend anterior")
        with self._lock:
            self._backend = backend
            self._error = None
            self._reset_to_backend_cursor()
        self.start()

    def close(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._thread = None
        with self._lock:
            backend = self._backend
            try:
                backend.release_all()
                backend.close()
            except Exception:  # pragma: no cover - protección defensiva
                logger.exception("Error cerrando el backend")
