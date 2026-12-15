"""Máquina de estados que traduce características de la mano en acciones de mouse.

Es código puro: no conoce la cámara, MediaPipe, Qt ni Windows. Recibe una
``HandObservation`` (o ``None``) con una marca de tiempo monótona y devuelve
comandos de puntero. Así se puede probar con secuencias sintéticas de gestos.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import Enum

from aeropointer.core.landmarks import HandFeatures, HandGeometry
from aeropointer.core.mathutil import clamp
from aeropointer.core.types import (
    Button,
    ButtonDown,
    ButtonUp,
    Click,
    EngineResult,
    Gesture,
    HandObservation,
    HoldAction,
    MoveTo,
    PointerCommand,
    Scroll,
)


@dataclass(frozen=True, slots=True)
class GestureSettings:
    """Umbrales y tiempos del reconocimiento de gestos."""

    # Pinza pulgar-índice (distancia normalizada por el tamaño de la palma).
    pinch_enter: float = 0.28
    pinch_exit: float = 0.42
    pinch_debounce_ms: int = 45
    pinch_release_cooldown_ms: int = 70

    # Arrastre: movimiento mínimo (en alturas de fotograma) para empezar a arrastrar.
    drag_threshold: float = 0.018

    # Toque con dos dedos = clic derecho.
    right_tap_up_min_ms: int = 50
    right_tap_down_min_ms: int = 28
    right_tap_down_max_ms: int = 280
    right_tap_total_max_ms: int = 750
    right_tap_cooldown_ms: int = 220

    # Puño mantenido = pausa; palma mantenida = reanudar.
    pause_hold_ms: int = 600
    resume_hold_ms: int = 600

    # Notchas de rueda por altura de fotograma recorrida con tres dedos.
    scroll_gain: float = 18.0

    def sanitized(self) -> GestureSettings:
        """Devuelve una copia con todos los valores dentro de rangos seguros."""
        enter = clamp(self.pinch_enter, 0.05, 0.60)
        exit_ = clamp(self.pinch_exit, enter + 0.03, 0.95)
        return replace(
            self,
            pinch_enter=enter,
            pinch_exit=exit_,
            pinch_debounce_ms=int(clamp(self.pinch_debounce_ms, 10, 300)),
            pinch_release_cooldown_ms=int(clamp(self.pinch_release_cooldown_ms, 0, 500)),
            drag_threshold=clamp(self.drag_threshold, 0.002, 0.12),
            right_tap_up_min_ms=int(clamp(self.right_tap_up_min_ms, 20, 300)),
            right_tap_down_min_ms=int(clamp(self.right_tap_down_min_ms, 10, 200)),
            right_tap_down_max_ms=int(clamp(self.right_tap_down_max_ms, 80, 800)),
            right_tap_total_max_ms=int(clamp(self.right_tap_total_max_ms, 200, 1500)),
            right_tap_cooldown_ms=int(clamp(self.right_tap_cooldown_ms, 0, 1000)),
            pause_hold_ms=int(clamp(self.pause_hold_ms, 200, 3000)),
            resume_hold_ms=int(clamp(self.resume_hold_ms, 200, 3000)),
            scroll_gain=clamp(self.scroll_gain, 2.0, 60.0),
        )


class _PinchPhase(Enum):
    IDLE = "idle"
    PENDING = "pending"
    DOWN = "down"


class _TapPhase(Enum):
    IDLE = "idle"
    UP = "up"
    DOWN = "down"
    COOLDOWN = "cooldown"


class GestureEngine:
    """Reconoce gestos y emite comandos de puntero."""

    def __init__(self, settings: GestureSettings | None = None) -> None:
        self._settings = (settings or GestureSettings()).sanitized()
        self._paused = False
        self._prev_hand_present = False
        self._last_features: HandFeatures | None = None

        self._pinch_phase = _PinchPhase.IDLE
        self._pinch_t = 0.0
        self._pinch_ready_at = 0.0
        self._pinch_anchor = (0.0, 0.0)
        self._dragging = False
        self._suppress_pinch = False

        self._fist_since: float | None = None
        self._palm_since: float | None = None

        self._tap_phase = _TapPhase.IDLE
        self._tap_start = 0.0
        self._tap_t = 0.0

        self._scroll_active = False
        self._scroll_last_y = 0.0
        self._scroll_accum = 0.0
        self._scroll_dir: int = 0

    # ------------------------------------------------------------------ estado
    @property
    def settings(self) -> GestureSettings:
        return self._settings

    @property
    def paused(self) -> bool:
        return self._paused

    def set_settings(self, settings: GestureSettings) -> None:
        self._settings = settings.sanitized()

    def force_pause(self, now: float) -> tuple[PointerCommand, ...]:
        """Pausa inmediata (botón de la interfaz o atajo de emergencia)."""
        commands: list[PointerCommand] = []
        if self._pinch_phase is _PinchPhase.DOWN:
            commands.append(ButtonUp(Button.LEFT))
        self._pinch_phase = _PinchPhase.IDLE
        self._dragging = False
        self._pinch_ready_at = now + self._settings.pinch_release_cooldown_ms / 1000.0
        self._reset_activity()
        self._paused = True
        return tuple(commands)

    def force_resume(self, now: float) -> None:
        """Reanuda inmediatamente sin exigir la palma mantenida."""
        self._paused = False
        self._reset_activity()
        self._pinch_phase = _PinchPhase.IDLE
        self._dragging = False
        self._pinch_ready_at = now + self._settings.pinch_release_cooldown_ms / 1000.0
        f = self._last_features
        self._suppress_pinch = bool(
            f is not None and f.pinch_ratio <= self._settings.pinch_exit
        )

    def _reset_activity(self) -> None:
        self._fist_since = None
        self._palm_since = None
        self._tap_phase = _TapPhase.IDLE
        self._scroll_active = False
        self._scroll_accum = 0.0
        self._scroll_dir = 0

    # --------------------------------------------------------------- fotograma
    def process(self, obs: HandObservation | None, now: float) -> EngineResult:
        """Procesa una observación en el instante ``now`` (segundos monótonos)."""
        if obs is None:
            return self._handle_no_hand(now)

        geom = HandGeometry(obs)
        f = geom.features()
        self._last_features = f
        if not self._prev_hand_present:
            self._on_acquire(f, now)
        self._prev_hand_present = True

        if self._paused:
            return self._process_paused(f, now)

        result = self._process_pinch(f, geom.aspect, now)
        if result is not None:
            return result

        hold_action, hold_progress, pause_result = self._process_pause_hold(f, now)
        if pause_result is not None:
            return pause_result

        right_click = self._process_two_finger_tap(f, now)
        if right_click is not None:
            return right_click

        scroll_result = self._process_scroll(f, now)
        if scroll_result is not None:
            return scroll_result

        if f.is_point:
            return EngineResult(
                commands=(MoveTo(f.index_tip_x, f.index_tip_y),),
                gesture=Gesture.MOVE,
                hand_present=True,
            )

        return EngineResult(
            gesture=Gesture.NEUTRAL,
            hand_present=True,
            hold_action=hold_action,
            hold_progress=hold_progress,
        )

    # ----------------------------------------------------------- sin mano / inicio
    def _handle_no_hand(self, now: float) -> EngineResult:
        commands: list[PointerCommand] = []
        if self._pinch_phase is _PinchPhase.DOWN:
            # Seguridad: si la mano desaparece con el botón pulsado, se suelta.
            commands.append(ButtonUp(Button.LEFT))
        if self._pinch_phase is not _PinchPhase.IDLE:
            self._pinch_ready_at = now + self._settings.pinch_release_cooldown_ms / 1000.0
        self._pinch_phase = _PinchPhase.IDLE
        self._dragging = False
        self._reset_activity()
        self._prev_hand_present = False
        self._suppress_pinch = False
        self._last_features = None
        return EngineResult(
            commands=tuple(commands),
            gesture=Gesture.NO_HAND,
            hand_present=False,
            paused=self._paused,
        )

    def _on_acquire(self, f: HandFeatures, now: float) -> None:
        self._pinch_phase = _PinchPhase.IDLE
        self._dragging = False
        self._pinch_ready_at = now
        self._reset_activity()
        # Si la mano aparece ya haciendo pinza, esperamos a que se abra antes
        # de permitir un clic: evita clics al entrar en el encuadre.
        self._suppress_pinch = f.pinch_ratio <= self._settings.pinch_exit

    # ------------------------------------------------------------------- pausa
    def _process_paused(self, f: HandFeatures, now: float) -> EngineResult:
        if f.is_palm:
            if self._palm_since is None:
                self._palm_since = now
            elapsed = now - self._palm_since
            hold_s = self._settings.resume_hold_ms / 1000.0
            progress = clamp(elapsed / hold_s, 0.0, 1.0)
            if elapsed >= hold_s:
                self._paused = False
                self._reset_activity()
                self._pinch_phase = _PinchPhase.IDLE
                self._dragging = False
                self._suppress_pinch = False
                self._pinch_ready_at = now
                return EngineResult(
                    gesture=Gesture.NEUTRAL,
                    hand_present=True,
                    paused=False,
                )
            return EngineResult(
                gesture=Gesture.PAUSED,
                hand_present=True,
                paused=True,
                hold_action=HoldAction.RESUME,
                hold_progress=progress,
            )

        self._palm_since = None
        return EngineResult(
            gesture=Gesture.PAUSED,
            hand_present=True,
            paused=True,
        )

    def _process_pause_hold(
        self, f: HandFeatures, now: float
    ) -> tuple[HoldAction | None, float, EngineResult | None]:
        if not f.is_fist:
            self._fist_since = None
            return None, 0.0, None

        if self._fist_since is None:
            self._fist_since = now
        elapsed = now - self._fist_since
        hold_s = self._settings.pause_hold_ms / 1000.0
        progress = clamp(elapsed / hold_s, 0.0, 1.0)
        if elapsed >= hold_s:
            self._paused = True
            self._pinch_phase = _PinchPhase.IDLE
            self._dragging = False
            self._reset_activity()
            self._suppress_pinch = False
            return (
                None,
                0.0,
                EngineResult(
                    gesture=Gesture.PAUSED,
                    hand_present=True,
                    paused=True,
                ),
            )
        return HoldAction.PAUSE, progress, None

    # -------------------------------------------------------------------- pinza
    def _process_pinch(
        self, f: HandFeatures, aspect: float, now: float
    ) -> EngineResult | None:
        s = self._settings

        if self._suppress_pinch:
            if f.pinch_ratio > s.pinch_exit:
                self._suppress_pinch = False
                return None
            # La mano apareció en pinza (o se reanudó así): no movemos ni
            # hacemos clic hasta que la abra.
            return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)

        if self._pinch_phase is _PinchPhase.IDLE:
            cooldown_ok = now >= self._pinch_ready_at
            if f.pinch_ratio < s.pinch_enter and cooldown_ok:
                self._pinch_phase = _PinchPhase.PENDING
                self._pinch_t = now
                self._pinch_anchor = (f.index_tip_x, f.index_tip_y)
                self._dragging = False
                self._reset_activity()
                return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)
            return None

        if self._pinch_phase is _PinchPhase.PENDING:
            if f.pinch_ratio > s.pinch_exit:
                # Contacto demasiado breve: se descarta como ruido.
                self._pinch_phase = _PinchPhase.IDLE
                self._pinch_ready_at = now + s.pinch_release_cooldown_ms / 1000.0
                return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)
            if now - self._pinch_t >= s.pinch_debounce_ms / 1000.0:
                self._pinch_phase = _PinchPhase.DOWN
                self._pinch_t = now
                self._pinch_anchor = (f.index_tip_x, f.index_tip_y)
                self._dragging = False
                return EngineResult(
                    commands=(ButtonDown(Button.LEFT),),
                    gesture=Gesture.LEFT_CLICK,
                    hand_present=True,
                )
            return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)

        # _PinchPhase.DOWN
        if f.pinch_ratio > s.pinch_exit:
            self._pinch_phase = _PinchPhase.IDLE
            self._dragging = False
            self._pinch_ready_at = now + s.pinch_release_cooldown_ms / 1000.0
            return EngineResult(
                commands=(ButtonUp(Button.LEFT),),
                gesture=Gesture.NEUTRAL,
                hand_present=True,
            )

        dx = (f.index_tip_x - self._pinch_anchor[0]) * aspect
        dy = f.index_tip_y - self._pinch_anchor[1]
        if not self._dragging and math.hypot(dx, dy) >= s.drag_threshold:
            self._dragging = True

        if self._dragging:
            return EngineResult(
                commands=(MoveTo(f.index_tip_x, f.index_tip_y),),
                gesture=Gesture.DRAG,
                hand_present=True,
                dragging=True,
            )
        return EngineResult(
            commands=(),
            gesture=Gesture.LEFT_CLICK,
            hand_present=True,
        )

    # -------------------------------------------------- clic derecho (dos dedos)
    def _process_two_finger_tap(self, f: HandFeatures, now: float) -> EngineResult | None:
        s = self._settings
        phase = self._tap_phase

        if phase is _TapPhase.IDLE:
            if f.is_two_fingers:
                self._tap_phase = _TapPhase.UP
                self._tap_start = now
            return None

        if phase is _TapPhase.COOLDOWN:
            if now - self._tap_t >= s.right_tap_cooldown_ms / 1000.0:
                self._tap_phase = _TapPhase.IDLE
            return None

        if phase is _TapPhase.UP:
            if f.is_two_fingers:
                return None
            if not f.index_extended and not f.middle_extended:
                if now - self._tap_start >= s.right_tap_up_min_ms / 1000.0:
                    self._tap_phase = _TapPhase.DOWN
                    self._tap_t = now
                else:
                    self._tap_phase = _TapPhase.IDLE
            else:
                self._tap_phase = _TapPhase.IDLE
            return None

        # _TapPhase.DOWN: los dos dedos están recogidos; esperamos que vuelvan.
        if f.is_two_fingers:
            down_dur = now - self._tap_t
            total = now - self._tap_start
            self._tap_phase = _TapPhase.IDLE
            if (
                s.right_tap_down_min_ms / 1000.0
                <= down_dur
                <= s.right_tap_down_max_ms / 1000.0
                and total <= s.right_tap_total_max_ms / 1000.0
            ):
                self._tap_phase = _TapPhase.COOLDOWN
                self._tap_t = now
                return EngineResult(
                    commands=(Click(Button.RIGHT),),
                    gesture=Gesture.RIGHT_CLICK,
                    hand_present=True,
                )
            return None

        if not f.index_extended and not f.middle_extended:
            if now - self._tap_t > s.right_tap_down_max_ms / 1000.0:
                self._tap_phase = _TapPhase.IDLE
        else:
            self._tap_phase = _TapPhase.IDLE
        return None

    # ------------------------------------------------------------------- scroll
    def _process_scroll(self, f: HandFeatures, now: float) -> EngineResult | None:
        if not f.is_three_fingers:
            self._scroll_active = False
            self._scroll_accum = 0.0
            self._scroll_dir = 0
            return None

        if not self._scroll_active:
            self._scroll_active = True
            self._scroll_last_y = f.wrist_y
            self._scroll_accum = 0.0
            self._scroll_dir = 0
            return EngineResult(
                gesture=Gesture.SCROLL,
                hand_present=True,
                scroll_direction=0,
            )

        dy = f.wrist_y - self._scroll_last_y
        self._scroll_last_y = f.wrist_y
        # Mover la mano hacia arriba (y disminuye) debe desplazar hacia arriba.
        self._scroll_accum += -dy * self._settings.scroll_gain
        notches = int(self._scroll_accum)
        commands: tuple[PointerCommand, ...] = ()
        if notches != 0:
            self._scroll_accum -= notches
            commands = (Scroll(0, notches),)
            self._scroll_dir = 1 if notches > 0 else -1
        return EngineResult(
            commands=commands,
            gesture=Gesture.SCROLL,
            hand_present=True,
            scroll_direction=1 if self._scroll_dir > 0 else (-1 if self._scroll_dir < 0 else 0),
        )
