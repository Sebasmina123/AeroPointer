"""Tipos compartidos entre visión, gestos y salida de puntero."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal


@dataclass(frozen=True, slots=True)
class Point:
    """Punto normalizado de la imagen (x e y en [0, 1], z relativo)."""

    x: float
    y: float
    z: float = 0.0


class HandSide(StrEnum):
    """Mano física del usuario (etiqueta de MediaPipe con imagen espejada)."""

    LEFT = "left"
    RIGHT = "right"

    @property
    def opposite(self) -> HandSide:
        return HandSide.RIGHT if self is HandSide.LEFT else HandSide.LEFT


class HandMode(StrEnum):
    """Cómo se reparten el trabajo las manos."""

    SINGLE = "single"
    TWO_HANDS = "two_hands"


@dataclass(frozen=True, slots=True)
class HandObservation:
    """Una mano detectada en un fotograma.

    ``landmarks`` contiene 21 puntos en el orden estándar de MediaPipe.
    ``aspect`` es ancho / alto del fotograma para trabajar con distancias
    isotrópicas (sin deformar por la relación de aspecto). ``handedness`` es
    la mano física detectada por MediaPipe (``None`` si no se conoce).
    """

    landmarks: tuple[Point, ...]
    confidence: float = 1.0
    aspect: float = 16 / 9
    handedness: HandSide | None = None

    def __post_init__(self) -> None:
        if len(self.landmarks) != 21:
            raise ValueError(f"Se esperaban 21 landmarks y llegaron {len(self.landmarks)}")


class Gesture(StrEnum):
    """Gesto reconocido en el fotograma actual."""

    NO_HAND = "no_hand"
    NEUTRAL = "neutral"
    MOVE = "move"
    LEFT_CLICK = "left_click"
    DRAG = "drag"
    RIGHT_CLICK = "right_click"
    SCROLL = "scroll"
    PAUSED = "paused"


class Trigger(StrEnum):
    """Gesto que puede disparar un clic o un arrastre."""

    PINCH = "pinch"
    SCISSOR = "scissor"
    VERTICAL_TAP = "vertical_tap"
    INDEX_TAP = "index_tap"
    TWO_FINGER_TAP = "two_finger_tap"


class DragMode(StrEnum):
    """Cómo se mantiene pulsado el botón izquierdo mientras se arrastra."""

    PINCH = "pinch"
    INDEX_HOLD = "index_hold"
    NONE = "none"


class Button(StrEnum):
    """Botón del mouse."""

    LEFT = "left"
    RIGHT = "right"
    MIDDLE = "middle"


class HoldAction(StrEnum):
    """Acción que se está sosteniendo en el tiempo."""

    PAUSE = "pause"
    RESUME = "resume"


@dataclass(frozen=True, slots=True)
class MoveTo:
    """Objetivo absoluto del puntero en coordenadas normalizadas de la mano."""

    x: float
    y: float


@dataclass(frozen=True, slots=True)
class ButtonDown:
    button: Button


@dataclass(frozen=True, slots=True)
class ButtonUp:
    button: Button


@dataclass(frozen=True, slots=True)
class Click:
    """Clic completo (down + up) en la posición actual del puntero."""

    button: Button


@dataclass(frozen=True, slots=True)
class Scroll:
    """Desplazamiento en «notches» de rueda; ``dy`` positivo = hacia arriba."""

    dx: int = 0
    dy: int = 0


PointerCommand = MoveTo | ButtonDown | ButtonUp | Click | Scroll


@dataclass(frozen=True, slots=True)
class EngineResult:
    """Salida de un fotograma del motor de gestos."""

    commands: tuple[PointerCommand, ...] = ()
    gesture: Gesture = Gesture.NO_HAND
    hand_present: bool = False
    paused: bool = False
    hold_action: HoldAction | None = None
    hold_progress: float = 0.0
    scroll_direction: Literal[-1, 0, 1] = 0
    dragging: bool = False
