"""Máquina de estados que traduce características de la mano en acciones de mouse.

Es código puro: no conoce la cámara, MediaPipe, Qt ni Windows. Recibe una
``HandObservation`` (o ``None``) con una marca de tiempo monótona y devuelve
comandos de puntero. Así se puede probar con secuencias sintéticas de gestos.

Los gestos que disparan clics (pinza, tijera, toque vertical, toque de índice
y toque de dos dedos) están desacoplados de las acciones (clic izquierdo, clic
derecho y arrastrar) mediante :class:`ActionBindings`.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import Enum

from aeropointer.core.landmarks import HandFeatures, HandGeometry
from aeropointer.core.mathutil import clamp
from aeropointer.core.types import (
    Button,
    ButtonDown,
    ButtonUp,
    Click,
    DragMode,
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

    # Toque con dos dedos (por defecto, clic derecho). Los márgenes son
    # amplios para que el gesto funcione también con cámaras de ~10 FPS.
    right_tap_up_min_ms: int = 40
    right_tap_down_min_ms: int = 28
    right_tap_down_max_ms: int = 400
    right_tap_total_max_ms: int = 1000
    right_tap_cooldown_ms: int = 220

    # Tijera: índice y medio levantados se separan y se juntan como tijeras.
    # La distancia entre puntas se normaliza por el tamaño de la palma. El
    # umbral de cierre combina un mínimo absoluto con una fracción de la máxima
    # apertura vista en el gesto, para adaptarse a distintas manos y ángulos.
    scissor_open_ratio: float = 0.24
    scissor_close_ratio: float = 0.20
    scissor_relative_close: float = 0.55
    scissor_max_close_ratio: float = 0.26
    scissor_snap_drop: float = 0.09
    scissor_debounce_ms: int = 30

    # Toque vertical: desde la pose de apuntar, el índice baja y vuelve a subir.
    # Las distancias se miden en alturas de fotograma. Un margen y un tiempo
    # generosos hacen que el gesto responda sin exigir precisión milimétrica.
    vertical_tap_distance: float = 0.04
    vertical_tap_max_distance: float = 0.16
    vertical_tap_max_ms: int = 900
    vertical_tap_return_margin: float = 0.026
    vertical_tap_decision_ms: int = 350
    vertical_tap_reversal: float = 0.006
    vertical_tap_cooldown_ms: int = 160

    # Toque de índice: desde la pose de apuntar, se pliega y se extiende rápido.
    index_tap_down_min_ms: int = 28
    index_tap_down_max_ms: int = 320
    index_tap_cooldown_ms: int = 140

    # Pausa por gestos (opcional, desactivada por defecto): puño mantenido =
    # pausa; palma mantenida = reanudar. Lo normal es pausar desde los
    # controles de la app para que el puño o la palma no interfieran.
    pause_with_gestures: bool = False
    pause_hold_ms: int = 600
    resume_hold_ms: int = 600

    # Muescas de rueda por altura de fotograma recorrida con tres dedos.
    scroll_gain: float = 18.0

    def sanitized(self) -> GestureSettings:
        """Devuelve una copia con todos los valores dentro de rangos seguros."""
        enter = clamp(self.pinch_enter, 0.05, 0.60)
        exit_ = clamp(self.pinch_exit, enter + 0.03, 0.95)
        vertical_distance = clamp(self.vertical_tap_distance, 0.015, 0.20)
        vertical_max = clamp(self.vertical_tap_max_distance, vertical_distance + 0.03, 0.50)
        vertical_margin = clamp(self.vertical_tap_return_margin, 0.005, vertical_distance * 0.75)
        vertical_reversal = clamp(self.vertical_tap_reversal, 0.002, vertical_distance * 0.5)
        vertical_decision = int(
            clamp(self.vertical_tap_decision_ms, 100, int(clamp(self.vertical_tap_max_ms, 150, 2500)))
        )
        scissor_close = clamp(self.scissor_close_ratio, 0.06, 0.35)
        scissor_max_close = clamp(self.scissor_max_close_ratio, scissor_close, 0.45)
        scissor_open = clamp(self.scissor_open_ratio, scissor_close + 0.03, 0.90)
        scissor_relative = clamp(self.scissor_relative_close, 0.25, 0.90)
        scissor_snap = clamp(self.scissor_snap_drop, 0.02, 0.30)
        index_min = int(clamp(self.index_tap_down_min_ms, 10, 250))
        index_max = int(clamp(self.index_tap_down_max_ms, index_min + 20, 900))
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
            scissor_open_ratio=scissor_open,
            scissor_close_ratio=scissor_close,
            scissor_relative_close=scissor_relative,
            scissor_max_close_ratio=scissor_max_close,
            scissor_snap_drop=scissor_snap,
            scissor_debounce_ms=int(clamp(self.scissor_debounce_ms, 10, 200)),
            vertical_tap_distance=vertical_distance,
            vertical_tap_max_distance=vertical_max,
            vertical_tap_max_ms=int(clamp(self.vertical_tap_max_ms, 150, 2500)),
            vertical_tap_return_margin=vertical_margin,
            vertical_tap_decision_ms=vertical_decision,
            vertical_tap_reversal=vertical_reversal,
            vertical_tap_cooldown_ms=int(clamp(self.vertical_tap_cooldown_ms, 0, 1000)),
            index_tap_down_min_ms=index_min,
            index_tap_down_max_ms=index_max,
            index_tap_cooldown_ms=int(clamp(self.index_tap_cooldown_ms, 0, 1000)),
            pause_with_gestures=bool(self.pause_with_gestures),
            pause_hold_ms=int(clamp(self.pause_hold_ms, 200, 3000)),
            resume_hold_ms=int(clamp(self.resume_hold_ms, 200, 3000)),
            scroll_gain=clamp(self.scroll_gain, 2.0, 60.0),
        )


@dataclass(frozen=True, slots=True)
class ActionBindings:
    """Qué gesto dispara cada acción del mouse."""

    left_click: Trigger = Trigger.PINCH
    right_click: Trigger = Trigger.TWO_FINGER_TAP
    drag: DragMode = DragMode.PINCH

    def sanitized(self) -> ActionBindings:
        """Garantiza combinaciones válidas y coherentes.

        - Clic izquierdo y derecho no pueden compartir disparador.
        - Si el clic izquierdo usa la pinza, arrastrar usa la misma pinza.
        - Si el clic izquierdo no usa la pinza, arrastrar solo puede ser
          ``INDEX_HOLD`` o ``NONE``.
        """
        defaults = ActionBindings()
        left = self.left_click if isinstance(self.left_click, Trigger) else defaults.left_click
        right = self.right_click if isinstance(self.right_click, Trigger) else defaults.right_click
        if left is right:
            right = Trigger.TWO_FINGER_TAP if left is not Trigger.TWO_FINGER_TAP else Trigger.PINCH
        drag = self.drag if isinstance(self.drag, DragMode) else defaults.drag
        if left is Trigger.PINCH:
            drag = DragMode.PINCH
        elif drag is DragMode.PINCH:
            drag = DragMode.INDEX_HOLD
        return ActionBindings(left_click=left, right_click=right, drag=drag)


def rebind_actions(
    current: ActionBindings,
    *,
    left_click: Trigger | None = None,
    right_click: Trigger | None = None,
    drag: DragMode | None = None,
) -> ActionBindings:
    """Aplica un cambio de la interfaz intercambiando disparadores en conflicto.

    Si el nuevo clic izquierdo choca con el derecho, el derecho recibe el
    disparador anterior del izquierdo (y viceversa). Después se aplican las
    reglas de :meth:`ActionBindings.sanitized`.
    """
    base = current.sanitized()
    left = left_click if left_click is not None else base.left_click
    right = right_click if right_click is not None else base.right_click
    drag_mode = drag if drag is not None else base.drag

    if left_click is not None and left_click is right:
        right = base.left_click if base.left_click is not left else Trigger.TWO_FINGER_TAP
    elif right_click is not None and right is base.left_click:
        left = base.right_click if base.right_click is not right else Trigger.PINCH
    return ActionBindings(left_click=left, right_click=right, drag=drag_mode).sanitized()


class HandRole(Enum):
    """Papel de un flujo de mano dentro del motor."""

    BOTH = "both"  # una sola mano mueve y actúa
    POINTER = "pointer"  # solo mueve el puntero
    ACTIONS = "actions"  # solo clics, arrastre, scroll y pausa opcional


class _PinchPhase(Enum):
    IDLE = "idle"
    PENDING = "pending"
    DOWN = "down"


class _TapPhase(Enum):
    IDLE = "idle"
    UP = "up"
    DOWN = "down"
    COOLDOWN = "cooldown"


class _FoldPhase(Enum):
    IDLE = "idle"
    UP = "up"
    DOWN = "down"


class _ScissorPhase(Enum):
    IDLE = "idle"
    OPEN = "open"
    CLOSING = "closing"
    WAIT_OPEN = "wait_open"


class _VerticalPhase(Enum):
    IDLE = "idle"
    ARMED = "armed"
    DOWN = "down"


def select_single_observation(
    observations: Sequence[HandObservation],
) -> HandObservation | None:
    """Elige una mano en modo de una sola mano (la de mayor tamaño aparente)."""
    if not observations:
        return None
    return max(observations, key=lambda obs: HandGeometry(obs).hand_span())


def _observation_side(obs: HandObservation) -> HandSide | None:
    """Lateralidad de la observación; si falta, usa la posición en imagen espejada."""
    if obs.handedness is not None:
        return obs.handedness
    center_x = sum(point.x for point in obs.landmarks) / len(obs.landmarks)
    if abs(center_x - 0.5) < 0.01:
        return None
    return HandSide.RIGHT if center_x > 0.5 else HandSide.LEFT


def route_observations(
    observations: Sequence[HandObservation],
    mode: HandMode,
    pointer_hand: HandSide,
) -> tuple[HandObservation | None, HandObservation | None]:
    """Reparte las observaciones en (mano del puntero, mano de acciones).

    En modo de una mano devuelve la mano principal como primera componente y
    ``None`` como segunda. En modo dos manos cada observación se asigna según
    su lateralidad; la mano del puntero es ``pointer_hand`` y la otra hace las
    acciones.
    """
    if mode is HandMode.SINGLE:
        return select_single_observation(observations), None
    pointer: HandObservation | None = None
    action: HandObservation | None = None
    for obs in observations:
        side = _observation_side(obs)
        if side is pointer_hand:
            if pointer is None or HandGeometry(obs).hand_span() > HandGeometry(pointer).hand_span():
                pointer = obs
        elif side is pointer_hand.opposite and (
            action is None or HandGeometry(obs).hand_span() > HandGeometry(action).hand_span()
        ):
            action = obs
    return pointer, action


class GestureEngine:
    """Reconoce gestos y emite comandos de puntero."""

    def __init__(
        self,
        settings: GestureSettings | None = None,
        actions: ActionBindings | None = None,
        role: HandRole = HandRole.BOTH,
    ) -> None:
        self._settings = (settings or GestureSettings()).sanitized()
        self._actions = (actions or ActionBindings()).sanitized()
        self._role = role
        self._paused = False
        self._prev_hand_present = False
        self._last_features: HandFeatures | None = None

        self._pinch_phase = _PinchPhase.IDLE
        self._pinch_t = 0.0
        self._pinch_ready_at = 0.0
        self._pinch_anchor = (0.0, 0.0)
        self._pinch_button_held: Button | None = None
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

        self._fold_phase = _FoldPhase.IDLE
        self._fold_start = 0.0
        self._fold_ready_at = 0.0
        self._fold_point_anchor = (0.0, 0.0)
        self._fold_raw_anchor = (0.0, 0.0)
        self._index_dragging = False

        self._vertical_phase = _VerticalPhase.IDLE
        self._vertical_anchor = (0.0, 0.0)
        self._vertical_start = 0.0
        self._vertical_ready_at = 0.0
        self._vertical_last_y = 0.0
        self._vertical_still_since = 0.0
        self._vertical_low_y = 0.0
        self._vertical_reversing = False

        self._scissor_phase = _ScissorPhase.IDLE
        self._scissor_t = 0.0
        self._scissor_peak = 0.0
        self._scissor_prev_gap = 0.0

    # ------------------------------------------------------------------ estado
    @property
    def settings(self) -> GestureSettings:
        return self._settings

    @property
    def actions(self) -> ActionBindings:
        return self._actions

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def scissor_phase(self) -> str:
        """Fase actual de la tijera para la guía visual de la vista previa."""
        return self._scissor_phase.value

    @property
    def button_held(self) -> Button | None:
        """Botón que el motor mantiene pulsado ahora mismo, si alguno."""
        if self._pinch_phase is _PinchPhase.DOWN and self._pinch_button_held is not None:
            return self._pinch_button_held
        if self._index_dragging:
            return Button.LEFT
        return None

    def release_hold(self, now: float) -> tuple[PointerCommand, ...]:
        """Suelta botones pulsados y reinicia la actividad sin pausar."""
        commands = self._release_held_buttons()
        if not commands:
            return ()
        self._reset_activity()
        self._pinch_ready_at = now + self._settings.pinch_release_cooldown_ms / 1000.0
        f = self._last_features
        self._suppress_pinch = bool(
            f is not None and f.pinch_ratio <= self._settings.pinch_exit
        )
        return commands

    def reset_presence(self) -> None:
        """Olvida la mano actual para que la próxima observación se trate como nueva."""
        self._prev_hand_present = False
        self._last_features = None

    def set_settings(self, settings: GestureSettings) -> None:
        self._settings = settings.sanitized()

    def set_actions(self, actions: ActionBindings) -> None:
        """Cambia los enlaces de acciones y cancela cualquier gesto en curso.

        El controlador es quien libera físicamente los botones que pudieran
        estar pulsados mediante ``PointerOutput.release_all()``.
        """
        clean = actions.sanitized()
        if clean == self._actions:
            return
        self._actions = clean
        self._release_held_buttons()
        self._reset_activity()
        # Si la mano está en pinza al cambiar los enlaces, esperamos a que se
        # abra para evitar un clic accidental con la nueva asignación.
        f = self._last_features
        self._suppress_pinch = bool(
            f is not None and f.pinch_ratio <= self._settings.pinch_exit
        )

    def _click_action(self, trigger: Trigger) -> tuple[Button, Gesture] | None:
        """Botón y gesto que produce un disparador según los enlaces actuales."""
        if self._actions.left_click is trigger:
            return Button.LEFT, Gesture.LEFT_CLICK
        if self._actions.right_click is trigger:
            return Button.RIGHT, Gesture.RIGHT_CLICK
        return None

    def _pinch_button(self) -> Button | None:
        action = self._click_action(Trigger.PINCH)
        return action[0] if action is not None else None

    def _fold_enabled(self) -> bool:
        return (
            self._click_action(Trigger.INDEX_TAP) is not None
            or self._actions.drag is DragMode.INDEX_HOLD
        )

    def _release_held_buttons(self) -> tuple[PointerCommand, ...]:
        """Suelta cualquier botón pulsado por pinza o por arrastre de índice."""
        commands: list[PointerCommand] = []
        if self._pinch_phase is _PinchPhase.DOWN and self._pinch_button_held is not None:
            commands.append(ButtonUp(self._pinch_button_held))
        if self._index_dragging:
            commands.append(ButtonUp(Button.LEFT))
        self._pinch_phase = _PinchPhase.IDLE
        self._pinch_button_held = None
        self._dragging = False
        self._index_dragging = False
        return tuple(commands)

    def force_pause(self, now: float) -> tuple[PointerCommand, ...]:
        """Pausa inmediata (botón de la interfaz o atajo de emergencia)."""
        commands = self._release_held_buttons()
        self._pinch_ready_at = now + self._settings.pinch_release_cooldown_ms / 1000.0
        self._reset_activity()
        self._paused = True
        return commands

    def force_resume(self, now: float) -> None:
        """Reanuda inmediatamente sin exigir la palma mantenida."""
        self._paused = False
        self._reset_activity()
        self._pinch_phase = _PinchPhase.IDLE
        self._pinch_button_held = None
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
        self._fold_phase = _FoldPhase.IDLE
        self._fold_start = 0.0
        self._index_dragging = False
        self._vertical_phase = _VerticalPhase.IDLE
        self._vertical_start = 0.0
        self._vertical_still_since = 0.0
        self._vertical_low_y = 0.0
        self._vertical_reversing = False
        self._scissor_phase = _ScissorPhase.IDLE
        self._scissor_t = 0.0
        self._scissor_peak = 0.0
        self._scissor_prev_gap = 0.0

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

        if self._role is HandRole.POINTER:
            # La mano del puntero solo mueve: no hace clics, scroll ni pausa.
            if f.is_point:
                return EngineResult(
                    commands=(MoveTo(f.index_tip_x, f.index_tip_y),),
                    gesture=Gesture.MOVE,
                    hand_present=True,
                )
            return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)

        if self._paused:
            return self._process_paused(f, now)

        pinch_result = self._process_pinch(f, geom.aspect, now)
        if pinch_result is not None:
            return pinch_result

        fold_result = self._process_index_fold(f, geom.aspect, now)
        if fold_result is not None:
            return fold_result

        hold_action, hold_progress, pause_result = self._process_pause_hold(f, now)
        if pause_result is not None:
            return pause_result

        two_finger_result = self._process_two_finger_tap(f, now)
        if two_finger_result is not None:
            return two_finger_result

        scissor_result = self._process_scissor(f, now)
        if scissor_result is not None:
            return scissor_result

        scroll_result = self._process_scroll(f, now)
        if scroll_result is not None:
            return scroll_result

        vertical_result = self._process_vertical_tap(f, now)
        if vertical_result is not None:
            return vertical_result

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
        was_pinching = self._pinch_phase is not _PinchPhase.IDLE
        commands = self._release_held_buttons()
        if was_pinching:
            self._pinch_ready_at = now + self._settings.pinch_release_cooldown_ms / 1000.0
        self._reset_activity()
        self._prev_hand_present = False
        self._suppress_pinch = False
        self._last_features = None
        return EngineResult(
            commands=commands,
            gesture=Gesture.NO_HAND,
            hand_present=False,
            paused=self._paused,
        )

    def _on_acquire(self, f: HandFeatures, now: float) -> None:
        self._pinch_phase = _PinchPhase.IDLE
        self._pinch_button_held = None
        self._dragging = False
        self._pinch_ready_at = now
        self._reset_activity()
        # Si la mano aparece ya haciendo pinza, esperamos a que se abra antes
        # de permitir un clic: evita clics al entrar en el encuadre.
        self._suppress_pinch = f.pinch_ratio <= self._settings.pinch_exit

    # ------------------------------------------------------------------- pausa
    def _process_paused(self, f: HandFeatures, now: float) -> EngineResult:
        if not self._settings.pause_with_gestures:
            # Sin pausa por gestos, la pausa solo se levanta desde los
            # controles de la app (botón, bandeja o atajo).
            self._palm_since = None
            return EngineResult(
                gesture=Gesture.PAUSED,
                hand_present=True,
                paused=True,
            )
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
                self._pinch_button_held = None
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
        if not self._settings.pause_with_gestures or not f.is_fist:
            self._fist_since = None
            return None, 0.0, None

        if self._fist_since is None:
            self._fist_since = now
        elapsed = now - self._fist_since
        hold_s = self._settings.pause_hold_ms / 1000.0
        progress = clamp(elapsed / hold_s, 0.0, 1.0)
        if elapsed >= hold_s:
            commands = self._release_held_buttons()
            self._paused = True
            self._suppress_pinch = False
            self._reset_activity()
            return (
                None,
                0.0,
                EngineResult(
                    commands=commands,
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
        button_now = self._pinch_button()

        if self._pinch_phase is not _PinchPhase.DOWN and button_now is None:
            return None

        if self._suppress_pinch:
            if f.pinch_ratio > s.pinch_exit:
                self._suppress_pinch = False
                return None
            # La mano apareció en pinza (o se reanudó así): no movemos ni
            # hacemos clic hasta que la abra.
            return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)

        if self._pinch_phase is _PinchPhase.IDLE:
            if button_now is None:
                return None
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
            if button_now is None:
                self._pinch_phase = _PinchPhase.IDLE
                self._dragging = False
                return None
            if f.pinch_ratio > s.pinch_exit:
                # Contacto demasiado breve: se descarta como ruido.
                self._pinch_phase = _PinchPhase.IDLE
                self._pinch_ready_at = now + s.pinch_release_cooldown_ms / 1000.0
                return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)
            if now - self._pinch_t >= s.pinch_debounce_ms / 1000.0:
                self._pinch_phase = _PinchPhase.DOWN
                self._pinch_button_held = button_now
                self._pinch_t = now
                self._pinch_anchor = (f.index_tip_x, f.index_tip_y)
                self._dragging = False
                action = self._click_action(Trigger.PINCH)
                gesture = action[1] if action is not None else Gesture.LEFT_CLICK
                return EngineResult(
                    commands=(ButtonDown(button_now),),
                    gesture=gesture,
                    hand_present=True,
                )
            return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)

        # _PinchPhase.DOWN
        held = self._pinch_button_held
        if held is None:
            self._pinch_phase = _PinchPhase.IDLE
            self._dragging = False
            return None

        action = self._click_action(Trigger.PINCH)
        if action is not None and action[0] is held:
            held_gesture = action[1]
        else:
            held_gesture = (
                Gesture.RIGHT_CLICK if held is Button.RIGHT else Gesture.LEFT_CLICK
            )

        if f.pinch_ratio > s.pinch_exit:
            self._pinch_phase = _PinchPhase.IDLE
            self._pinch_button_held = None
            self._dragging = False
            self._pinch_ready_at = now + s.pinch_release_cooldown_ms / 1000.0
            return EngineResult(
                commands=(ButtonUp(held),),
                gesture=Gesture.NEUTRAL,
                hand_present=True,
            )

        drag_enabled = self._actions.drag is DragMode.PINCH
        dx = (f.index_tip_x - self._pinch_anchor[0]) * aspect
        dy = f.index_tip_y - self._pinch_anchor[1]
        if drag_enabled and not self._dragging and math.hypot(dx, dy) >= s.drag_threshold:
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
            gesture=held_gesture,
            hand_present=True,
        )

    # ------------------------------------------- toque de índice / índice plegado
    def _process_index_fold(
        self, f: HandFeatures, aspect: float, now: float
    ) -> EngineResult | None:
        """Reconoce el toque de índice y, si está configurado, el arrastre plegado.

        La pose de partida es «apuntar» (solo el índice extendido). Al plegar el
        índice se congela el puntero; si se vuelve a extender rápido se emite un
        clic en el punto donde se apuntaba. Si se mantiene plegado se puede
        arrastrar (cuando ``drag`` es ``INDEX_HOLD``); además, solo si la pausa
        por gestos está activada, pausa como un puño.
        """
        if not self._fold_enabled():
            if self._index_dragging:
                self._index_dragging = False
            self._fold_phase = _FoldPhase.IDLE
            return None

        s = self._settings
        phase = self._fold_phase
        tap = self._click_action(Trigger.INDEX_TAP)
        drag_enabled = self._actions.drag is DragMode.INDEX_HOLD

        if phase is _FoldPhase.IDLE:
            if f.is_point:
                self._fold_phase = _FoldPhase.UP
                self._fold_point_anchor = (f.index_tip_x, f.index_tip_y)
                self._fold_raw_anchor = (f.index_tip_x, f.index_tip_y)
            return None

        if phase is _FoldPhase.UP:
            if f.is_point:
                self._fold_point_anchor = (f.index_tip_x, f.index_tip_y)
                return None
            if f.is_fist:
                if now < self._fold_ready_at:
                    # Cooldown tras un toque: ignoramos este pliegue.
                    self._fold_phase = _FoldPhase.IDLE
                    return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)
                self._fold_phase = _FoldPhase.DOWN
                self._fold_start = now
                self._fold_raw_anchor = (f.index_tip_x, f.index_tip_y)
                self._index_dragging = False
                self._vertical_phase = _VerticalPhase.IDLE
                return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)
            # Otra pose (por ejemplo, dos dedos) cancela la secuencia.
            self._fold_phase = _FoldPhase.IDLE
            return None

        # _FoldPhase.DOWN: el índice está plegado.
        elapsed = now - self._fold_start
        hold_s = s.pause_hold_ms / 1000.0

        if f.is_point:
            was_dragging = self._index_dragging
            self._fold_phase = _FoldPhase.UP
            self._index_dragging = False
            self._fold_ready_at = now + s.index_tap_cooldown_ms / 1000.0
            self._fold_point_anchor = (f.index_tip_x, f.index_tip_y)
            if was_dragging:
                return EngineResult(
                    commands=(
                        ButtonUp(Button.LEFT),
                        MoveTo(f.index_tip_x, f.index_tip_y),
                    ),
                    gesture=Gesture.NEUTRAL,
                    hand_present=True,
                )
            if (
                tap is not None
                and s.index_tap_down_min_ms / 1000.0
                <= elapsed
                <= s.index_tap_down_max_ms / 1000.0
            ):
                button, gesture = tap
                target_x, target_y = self._fold_point_anchor
                return EngineResult(
                    commands=(MoveTo(target_x, target_y), Click(button)),
                    gesture=gesture,
                    hand_present=True,
                )
            return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)

        if not f.is_fist:
            commands: tuple[PointerCommand, ...] = ()
            if self._index_dragging:
                commands = (ButtonUp(Button.LEFT),)
            self._fold_phase = _FoldPhase.IDLE
            self._index_dragging = False
            if commands:
                return EngineResult(
                    commands=commands,
                    gesture=Gesture.NEUTRAL,
                    hand_present=True,
                )
            return None

        raw_dx = f.index_tip_x - self._fold_raw_anchor[0]
        raw_dy = f.index_tip_y - self._fold_raw_anchor[1]
        virtual_x = self._fold_point_anchor[0] + raw_dx
        virtual_y = self._fold_point_anchor[1] + raw_dy

        if drag_enabled:
            if self._index_dragging:
                return EngineResult(
                    commands=(MoveTo(virtual_x, virtual_y),),
                    gesture=Gesture.DRAG,
                    hand_present=True,
                    dragging=True,
                )
            if math.hypot(raw_dx * aspect, raw_dy) >= s.drag_threshold:
                self._index_dragging = True
                return EngineResult(
                    commands=(
                        MoveTo(*self._fold_point_anchor),
                        ButtonDown(Button.LEFT),
                    ),
                    gesture=Gesture.DRAG,
                    hand_present=True,
                    dragging=True,
                )

        if s.pause_with_gestures and elapsed >= hold_s:
            self._paused = True
            self._suppress_pinch = False
            self._reset_activity()
            return EngineResult(
                gesture=Gesture.PAUSED,
                hand_present=True,
                paused=True,
            )
        if not s.pause_with_gestures:
            return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)

        tap_window = s.index_tap_down_max_ms / 1000.0 if tap is not None else 0.0
        if elapsed < tap_window:
            # Durante la ventana de toque no mostramos la barra de pausa para
            # que no parpadee con cada clic.
            return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)

        remaining = max(hold_s - tap_window, 1e-3)
        progress = clamp((elapsed - tap_window) / remaining, 0.0, 1.0)
        return EngineResult(
            gesture=Gesture.NEUTRAL,
            hand_present=True,
            hold_action=HoldAction.PAUSE,
            hold_progress=progress,
        )

    # -------------------------------------------------- toque de dos dedos
    def _process_two_finger_tap(self, f: HandFeatures, now: float) -> EngineResult | None:
        action = self._click_action(Trigger.TWO_FINGER_TAP)
        if action is None:
            self._tap_phase = _TapPhase.IDLE
            return None

        s = self._settings
        phase = self._tap_phase

        if phase is _TapPhase.IDLE:
            if f.is_two_fingers:
                self._vertical_phase = _VerticalPhase.IDLE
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
                button, gesture = action
                return EngineResult(
                    commands=(Click(button),),
                    gesture=gesture,
                    hand_present=True,
                )
            return None

        if not f.index_extended and not f.middle_extended:
            if now - self._tap_t > s.right_tap_down_max_ms / 1000.0:
                self._tap_phase = _TapPhase.IDLE
        else:
            self._tap_phase = _TapPhase.IDLE
        return None

    # ------------------------------------------------------------------ tijera
    def _process_scissor(self, f: HandFeatures, now: float) -> EngineResult | None:
        """Detecta el gesto de tijera: ✌️ que se cierra y se vuelve a abrir.

        Solo actúa con índice y medio levantados (aunque estén algo curvados al
        juntar las puntas). Primero hay que mostrar los dedos separados (tijera
        abierta); al juntar las puntas se emite el clic. El umbral de cierre se
        adapta a la apertura máxima que haya mostrado la mano en el gesto: así
        funciona tanto con manos que abren mucho como con ✌️ moderados o manos
        pequeñas. Un cierre decidido dispara el clic en el mismo fotograma para
        responder también con cámaras lentas (~10 FPS); un cierre justo en el
        umbral exige el antirrebote. Para otro clic hay que separar los dedos de
        nuevo, de modo que dos cierres seguidos hacen doble clic.
        """
        action = self._click_action(Trigger.SCISSOR)
        if action is None:
            self._scissor_phase = _ScissorPhase.IDLE
            self._scissor_peak = 0.0
            self._scissor_prev_gap = 0.0
            return None
        if not f.is_scissor_pose:
            self._scissor_phase = _ScissorPhase.IDLE
            self._scissor_peak = 0.0
            self._scissor_prev_gap = 0.0
            return None

        s = self._settings
        gap = f.scissor_ratio
        prev_gap = self._scissor_prev_gap
        phase = self._scissor_phase

        if phase is _ScissorPhase.IDLE:
            self._scissor_prev_gap = gap
            if gap >= s.scissor_open_ratio:
                self._scissor_phase = _ScissorPhase.OPEN
                self._scissor_peak = gap
            return None

        if phase is _ScissorPhase.WAIT_OPEN:
            self._scissor_prev_gap = gap
            if gap >= s.scissor_open_ratio:
                self._scissor_phase = _ScissorPhase.OPEN
                self._scissor_peak = gap
            return None

        # En OPEN/CLOSING recordamos la mayor separación vista en este gesto.
        if gap > self._scissor_peak:
            self._scissor_peak = gap
        self._scissor_prev_gap = gap
        close_limit = max(
            s.scissor_close_ratio,
            min(s.scissor_max_close_ratio, self._scissor_peak * s.scissor_relative_close),
        )

        clicked = False
        if phase is _ScissorPhase.OPEN:
            if gap <= close_limit:
                if prev_gap - gap >= s.scissor_snap_drop:
                    # Cierre decidido: clic inmediato aunque el siguiente
                    # fotograma tarde ~100 ms en llegar.
                    clicked = True
                else:
                    self._scissor_phase = _ScissorPhase.CLOSING
                    self._scissor_t = now
            if not clicked:
                return None
        else:
            # _ScissorPhase.CLOSING: las puntas deben seguir juntas el antirrebote.
            if gap > close_limit:
                self._scissor_phase = _ScissorPhase.OPEN
                return None
            if now - self._scissor_t < s.scissor_debounce_ms / 1000.0:
                return None
            clicked = True

        self._scissor_phase = _ScissorPhase.WAIT_OPEN
        if self._click_action(Trigger.TWO_FINGER_TAP) is not None:
            # La tijera también usa ✌️: si el usuario relaja los dedos hacia
            # un puño justo después, no debe dispararse un clic derecho.
            self._tap_phase = _TapPhase.COOLDOWN
            self._tap_t = now
        button, gesture = action
        return EngineResult(
            commands=(Click(button),),
            gesture=gesture,
            hand_present=True,
        )

    # ------------------------------------------------------------------- scroll
    def _process_scroll(self, f: HandFeatures, now: float) -> EngineResult | None:
        if not f.is_three_fingers:
            self._scroll_active = False
            self._scroll_accum = 0.0
            self._scroll_dir = 0
            return None

        if not self._scroll_active:
            self._scroll_active = True
            self._vertical_phase = _VerticalPhase.IDLE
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

    # ------------------------------------------------------------ toque vertical
    def _process_vertical_tap(self, f: HandFeatures, now: float) -> EngineResult | None:
        """Desde «apuntar», detecta una bajada y subida rápida del índice.

        Mientras el dedo está por debajo del punto de partida se congela el
        puntero para que el cursor no acompañe el amago. Si el dedo vuelve
        cerca del punto de partida a tiempo, se hace clic exactamente ahí.
        """
        action = self._click_action(Trigger.VERTICAL_TAP)
        if action is None:
            self._vertical_phase = _VerticalPhase.IDLE
            return None

        s = self._settings
        phase = self._vertical_phase

        if not f.is_point:
            self._vertical_phase = _VerticalPhase.IDLE
            if phase is _VerticalPhase.DOWN:
                return EngineResult(gesture=Gesture.NEUTRAL, hand_present=True)
            return None

        x, y = f.index_tip_x, f.index_tip_y

        if phase is _VerticalPhase.IDLE:
            self._vertical_phase = _VerticalPhase.ARMED
            self._vertical_anchor = (x, y)
            self._vertical_last_y = y
            self._vertical_still_since = now
            return None

        if phase is _VerticalPhase.ARMED:
            ax, ay = self._vertical_anchor
            if y <= ay + 0.002:
                # La mano sube o se desplaza a la altura del ancla: seguimos el punto.
                self._vertical_anchor = (x, y)
                self._vertical_last_y = y
                self._vertical_still_since = now
                return None
            if y - ay < s.vertical_tap_distance:
                if abs(y - self._vertical_last_y) > 0.004:
                    self._vertical_last_y = y
                    self._vertical_still_since = now
                elif now - self._vertical_still_since >= 0.18:
                    # Bajada lenta y detenida: no es un toque; fijamos nueva ancla.
                    self._vertical_anchor = (x, y)
                    self._vertical_last_y = y
                    self._vertical_still_since = now
                return None
            if now >= self._vertical_ready_at:
                self._vertical_phase = _VerticalPhase.DOWN
                self._vertical_start = now
                self._vertical_low_y = y
                self._vertical_reversing = False
                return EngineResult(gesture=Gesture.MOVE, hand_present=True)
            return None

        # _VerticalPhase.DOWN: amago de toque en curso; el puntero está congelado.
        ax, ay = self._vertical_anchor
        elapsed = now - self._vertical_start
        dip = y - ay

        def resume_downward() -> EngineResult:
            """Descarta el toque y devuelve el control del puntero."""
            self._vertical_phase = _VerticalPhase.ARMED
            self._vertical_anchor = (x, y)
            self._vertical_last_y = y
            self._vertical_still_since = now
            self._vertical_low_y = y
            self._vertical_reversing = False
            self._vertical_ready_at = now
            return EngineResult(
                commands=(MoveTo(x, y),),
                gesture=Gesture.MOVE,
                hand_present=True,
            )

        if dip > s.vertical_tap_max_distance or elapsed > s.vertical_tap_max_ms / 1000.0:
            # Bajada demasiado profunda o larga: era movimiento normal.
            return resume_downward()

        if dip <= s.vertical_tap_return_margin:
            # El dedo volvió al punto de partida: clic en el ancla.
            self._vertical_phase = _VerticalPhase.ARMED
            self._vertical_anchor = (x, min(ay, y))
            self._vertical_last_y = y
            self._vertical_still_since = now
            self._vertical_low_y = y
            self._vertical_reversing = False
            self._vertical_ready_at = now + s.vertical_tap_cooldown_ms / 1000.0
            button, gesture = action
            return EngineResult(
                commands=(MoveTo(ax, ay), Click(button)),
                gesture=gesture,
                hand_present=True,
            )

        if y > self._vertical_low_y:
            self._vertical_low_y = y
            self._vertical_reversing = False
        elif not self._vertical_reversing and self._vertical_low_y - y >= s.vertical_tap_reversal:
            self._vertical_reversing = True

        # Si el dedo sigue bajando o se queda abajo sin empezar a volver, es
        # un movimiento normal: devolvemos el puntero pronto, sin esperar al
        # límite máximo del toque.
        if not self._vertical_reversing and elapsed > s.vertical_tap_decision_ms / 1000.0:
            return resume_downward()

        return EngineResult(gesture=Gesture.MOVE, hand_present=True)


class TwoHandGestureEngine:
    """Coordina dos manos: una mueve el puntero y la otra ejecuta acciones.

    Internamente usa dos :class:`GestureEngine`: uno con papel ``POINTER``
    (solo emite ``MoveTo`` con la pose de apuntar) y otro con papel
    ``ACTIONS`` (clics, arrastre, scroll y, si se activa la opción, pausa por
    gestos). Los ``MoveTo`` de la mano de acciones se descartan: el cursor
    siempre lo gobierna la mano del puntero.
    Si la mano de acciones desaparece, su motor libera cualquier botón pulsado.
    """

    def __init__(
        self,
        settings: GestureSettings | None = None,
        actions: ActionBindings | None = None,
        pointer_hand: HandSide = HandSide.RIGHT,
    ) -> None:
        self._pointer_engine = GestureEngine(settings, actions, role=HandRole.POINTER)
        self._action_engine = GestureEngine(settings, actions, role=HandRole.ACTIONS)
        self._pointer_hand = pointer_hand
        self._pointer_present = False
        self._action_present = False
        # Arrastre en dos manos: el botón lo mantiene la mano de acciones y el
        # desplazamiento lo aporta la mano del puntero.
        self._last_pointer_tip: tuple[float, float] | None = None
        self._drag_anchor: tuple[float, float] | None = None
        self._pointer_dragging = False
        self._was_holding = False

    @property
    def pointer_hand(self) -> HandSide:
        return self._pointer_hand

    @property
    def actions(self) -> ActionBindings:
        return self._action_engine.actions

    @property
    def settings(self) -> GestureSettings:
        return self._action_engine.settings

    @property
    def paused(self) -> bool:
        return self._action_engine.paused

    @property
    def scissor_phase(self) -> str:
        return self._action_engine.scissor_phase

    @property
    def pointer_present(self) -> bool:
        return self._pointer_present

    @property
    def action_present(self) -> bool:
        return self._action_present

    def set_pointer_hand(self, pointer_hand: HandSide) -> None:
        if pointer_hand is not self._pointer_hand:
            self._pointer_hand = pointer_hand
            self._last_pointer_tip = None
            self._drag_anchor = None
            self._pointer_dragging = False
            self._was_holding = False

    def set_settings(self, settings: GestureSettings) -> None:
        self._pointer_engine.set_settings(settings)
        self._action_engine.set_settings(settings)

    def set_actions(self, actions: ActionBindings) -> None:
        self._action_engine.set_actions(actions)

    def force_pause(self, now: float) -> tuple[PointerCommand, ...]:
        return self._action_engine.force_pause(now)

    def force_resume(self, now: float) -> None:
        self._action_engine.force_resume(now)

    def release_hold(self, now: float) -> tuple[PointerCommand, ...]:
        return self._action_engine.release_hold(now)

    def reset_presence(self) -> None:
        self._pointer_engine.reset_presence()
        self._action_engine.reset_presence()
        self._pointer_present = False
        self._action_present = False
        self._last_pointer_tip = None
        self._drag_anchor = None
        self._pointer_dragging = False
        self._was_holding = False

    def process(
        self,
        pointer_obs: HandObservation | None,
        action_obs: HandObservation | None,
        now: float,
    ) -> EngineResult:
        self._pointer_present = pointer_obs is not None
        self._action_present = action_obs is not None
        pointer_result = self._pointer_engine.process(pointer_obs, now)
        held_before = self._action_engine.button_held
        action_result = self._action_engine.process(action_obs, now)

        # Los MoveTo de la mano de acciones (arrastre, toque vertical, toque de
        # índice) no mueven el cursor: el clic cae donde esté el puntero.
        action_commands = tuple(
            command for command in action_result.commands if not isinstance(command, MoveTo)
        )

        # Si desaparece la mano del puntero no debe quedar ningún botón pulsado:
        # un arrastre o una pulsación a medias se cancelan de inmediato.
        if pointer_obs is None and (
            held_before is not None or self._action_engine.button_held is not None
        ):
            release_commands = self._action_engine.release_hold(now)
            if held_before is None:
                # El botón se acaba de pulsar en este mismo fotograma: se
                # descarta el ButtonDown y no se envía un ButtonUp innecesario.
                action_commands = tuple(
                    command
                    for command in action_commands
                    if not isinstance(command, (ButtonDown, ButtonUp))
                )
                action_result = EngineResult(
                    gesture=Gesture.NEUTRAL,
                    hand_present=action_result.hand_present,
                    paused=action_result.paused,
                    hold_action=action_result.hold_action,
                    hold_progress=action_result.hold_progress,
                )
            else:
                action_commands = action_commands + tuple(
                    command for command in release_commands if isinstance(command, ButtonUp)
                )

        if action_result.paused:
            # Durante la pausa el puntero queda congelado, pero sí se ejecutan
            # los ButtonUp de liberación que devuelva el motor de acciones.
            hand_present = pointer_result.hand_present or action_result.hand_present
            return EngineResult(
                commands=action_commands,
                gesture=Gesture.PAUSED if hand_present else Gesture.NO_HAND,
                hand_present=hand_present,
                paused=True,
                hold_action=action_result.hold_action,
                hold_progress=action_result.hold_progress,
            )

        commands = tuple(pointer_result.commands) + action_commands
        action_gesture = action_result.gesture

        # Arrastre: el botón lo mantiene la mano de acciones y el desplazamiento
        # lo aporta la mano del puntero desde que se pulsó el botón.
        held = self._action_engine.button_held
        actions = self._action_engine.actions
        actions_settings = self._action_engine.settings
        pointer_tip: tuple[float, float] | None = None
        for command in pointer_result.commands:
            if isinstance(command, MoveTo):
                pointer_tip = (command.x, command.y)
                break
        if pointer_tip is not None:
            self._last_pointer_tip = pointer_tip

        if held is None:
            self._drag_anchor = None
            self._pointer_dragging = False
            self._was_holding = False
        elif not self._was_holding:
            # Empieza un clic/arrastre: el ancla es dónde apuntaba la otra mano.
            self._was_holding = True
            self._drag_anchor = self._last_pointer_tip
            self._pointer_dragging = False
        if (
            held is Button.LEFT
            and actions.drag is not DragMode.NONE
            and self._last_pointer_tip is not None
            and self._drag_anchor is not None
        ):
            dx = (self._last_pointer_tip[0] - self._drag_anchor[0]) * (
                pointer_obs.aspect if pointer_obs is not None else 1.0
            )
            dy = self._last_pointer_tip[1] - self._drag_anchor[1]
            if math.hypot(dx, dy) >= actions_settings.drag_threshold:
                self._pointer_dragging = True
        dragging = (
            held is Button.LEFT
            and actions.drag is not DragMode.NONE
            and self._pointer_dragging
            and action_gesture not in (Gesture.RIGHT_CLICK, Gesture.SCROLL, Gesture.PAUSED)
        )

        if action_gesture is Gesture.DRAG:
            # El motor de acciones puede marcar arrastre porque su propia mano
            # se movió; en dos manos solo es arrastre si se mueve el puntero.
            if dragging:
                gesture = Gesture.DRAG
            elif held is Button.LEFT:
                gesture = Gesture.LEFT_CLICK
            elif held is Button.RIGHT:
                gesture = Gesture.RIGHT_CLICK
            else:
                gesture = Gesture.NEUTRAL
        elif action_gesture in (
            Gesture.LEFT_CLICK,
            Gesture.RIGHT_CLICK,
            Gesture.SCROLL,
        ):
            gesture = action_gesture
        elif action_result.hold_action is not None:
            gesture = (
                action_gesture
                if action_gesture in (Gesture.NEUTRAL, Gesture.PAUSED)
                else Gesture.NEUTRAL
            )
        elif pointer_result.gesture is Gesture.MOVE:
            gesture = Gesture.MOVE
        elif action_result.hand_present or pointer_result.hand_present:
            gesture = Gesture.NEUTRAL
        else:
            gesture = Gesture.NO_HAND

        if dragging and gesture not in (Gesture.RIGHT_CLICK, Gesture.SCROLL, Gesture.PAUSED):
            gesture = Gesture.DRAG

        scroll_direction = (
            action_result.scroll_direction if action_gesture is Gesture.SCROLL else 0
        )
        return EngineResult(
            commands=commands,
            gesture=gesture,
            hand_present=pointer_result.hand_present or action_result.hand_present,
            hold_action=action_result.hold_action,
            hold_progress=action_result.hold_progress,
            scroll_direction=scroll_direction,
            dragging=dragging,
        )


class GestureRouter:
    """Fachada del motor para el modo de una o dos manos.

    Mantiene un ``GestureEngine`` de una mano y otro de dos manos, y enruta
    cada fotograma según la configuración. Permite cambiar de modo o de mano
    del puntero en caliente sin dejar botones pulsados.
    """

    def __init__(
        self,
        settings: GestureSettings | None = None,
        actions: ActionBindings | None = None,
        mode: HandMode = HandMode.SINGLE,
        pointer_hand: HandSide = HandSide.RIGHT,
    ) -> None:
        self._mode = mode
        self._pointer_hand = pointer_hand
        self._single = GestureEngine(settings, actions, role=HandRole.BOTH)
        self._dual = TwoHandGestureEngine(settings, actions, pointer_hand)
        self._pointer_present = False
        self._action_present = False

    def _active(self) -> GestureEngine | TwoHandGestureEngine:
        return self._dual if self._mode is HandMode.TWO_HANDS else self._single

    @property
    def mode(self) -> HandMode:
        return self._mode

    @property
    def pointer_hand(self) -> HandSide:
        return self._pointer_hand

    @property
    def actions(self) -> ActionBindings:
        return self._active().actions

    @property
    def settings(self) -> GestureSettings:
        return self._active().settings

    @property
    def paused(self) -> bool:
        return self._active().paused

    @property
    def scissor_phase(self) -> str:
        return self._active().scissor_phase

    @property
    def pointer_present(self) -> bool:
        return self._pointer_present

    @property
    def action_present(self) -> bool:
        return self._action_present

    def set_settings(self, settings: GestureSettings) -> None:
        self._single.set_settings(settings)
        self._dual.set_settings(settings)

    def set_actions(self, actions: ActionBindings) -> None:
        self._single.set_actions(actions)
        self._dual.set_actions(actions)

    def set_mode(
        self,
        mode: HandMode,
        pointer_hand: HandSide,
        now: float,
    ) -> tuple[PointerCommand, ...]:
        """Cambia de modo o de mano del puntero liberando botones pulsados."""
        if mode is self._mode and pointer_hand is self._pointer_hand:
            return ()
        was_paused = self.paused
        old = self._active()
        commands = old.force_pause(now)
        self._mode = mode
        self._pointer_hand = pointer_hand
        self._dual.set_pointer_hand(pointer_hand)
        new = self._active()
        if was_paused:
            new.force_pause(now)
        else:
            new.force_resume(now)
        # La próxima observación debe readquirir la mano (y suprimir la pinza
        # si entra cerrada) para no arrastrar estado del modo anterior.
        new.reset_presence()
        self._pointer_present = False
        self._action_present = False
        return commands

    def force_pause(self, now: float) -> tuple[PointerCommand, ...]:
        return self._active().force_pause(now)

    def force_resume(self, now: float) -> None:
        self._active().force_resume(now)

    def release_holds(self, now: float) -> tuple[PointerCommand, ...]:
        return self._active().release_hold(now)

    def process(self, observations: Sequence[HandObservation], now: float) -> EngineResult:
        if self._mode is HandMode.SINGLE:
            primary = select_single_observation(observations)
            self._pointer_present = primary is not None
            self._action_present = primary is not None
            return self._single.process(primary, now)
        pointer_obs, action_obs = route_observations(
            observations, self._mode, self._pointer_hand
        )
        result = self._dual.process(pointer_obs, action_obs, now)
        self._pointer_present = self._dual.pointer_present
        self._action_present = self._dual.action_present
        return result
