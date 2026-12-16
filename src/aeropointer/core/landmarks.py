"""Geometría de la mano a partir de los 21 landmarks de MediaPipe.

Los cálculos se hacen en «alturas de fotograma» (X = x * aspecto, Y = y)
para que las distancias no se deformen en cámaras 16:9.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from aeropointer.core.types import HandObservation

WRIST = 0
THUMB_TIP = 4
INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP = 5, 6, 7, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP = 9, 10, 11, 12
RING_MCP, RING_PIP, RING_DIP, RING_TIP = 13, 14, 15, 16
PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP = 17, 18, 19, 20

# Un dedo se considera extendido si la cadena MCP→PIP→DIP→TIP es casi recta
# y la punta se aleja lo suficiente de la muñeca respecto a la articulación PIP.
EXTENSION_STRAIGHTNESS = 0.82
EXTENSION_REACH = 1.12

# Umbrales más tolerantes para dedos «levantados» aunque estén algo curvados
# (por ejemplo, al juntar las puntas del índice y el medio en la tijera).
# Siguen quedando muy por encima de un dedo recogido o doblado del todo.
RAISED_STRAIGHTNESS = 0.65
RAISED_REACH = 1.03

_FINGER_CHAINS: dict[str, tuple[int, int, int, int]] = {
    "index": (INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP),
    "middle": (MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP),
    "ring": (RING_MCP, RING_PIP, RING_DIP, RING_TIP),
    "pinky": (PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP),
}

# Punta de cada dedo (incluido el pulgar) en el orden estándar de landmarks.
FINGERTIP_INDEX: dict[str, int] = {
    "thumb": THUMB_TIP,
    "index": INDEX_TIP,
    "middle": MIDDLE_TIP,
    "ring": RING_TIP,
    "pinky": PINKY_TIP,
}
FINGER_NAMES: tuple[str, ...] = ("thumb", "index", "middle", "ring", "pinky")


@dataclass(frozen=True, slots=True)
class HandFeatures:
    """Características geométricas de una mano en un fotograma."""

    index_extended: bool
    middle_extended: bool
    ring_extended: bool
    pinky_extended: bool
    index_raised: bool
    middle_raised: bool
    pinch_ratio: float
    scissor_ratio: float
    palm_size: float
    index_tip_x: float
    index_tip_y: float
    wrist_y: float

    @property
    def extended_count(self) -> int:
        return sum(
            (self.index_extended, self.middle_extended, self.ring_extended, self.pinky_extended)
        )

    @property
    def is_point(self) -> bool:
        """Solo el índice extendido."""
        return self.index_extended and not (
            self.middle_extended or self.ring_extended or self.pinky_extended
        )

    @property
    def is_two_fingers(self) -> bool:
        """Índice y medio extendidos; anular y meñique recogidos."""
        return (
            self.index_extended
            and self.middle_extended
            and not self.ring_extended
            and not self.pinky_extended
        )

    @property
    def is_scissor_pose(self) -> bool:
        """Índice y medio levantados, aunque sea con una curva ligera.

        La tijera se hace juntando las puntas de ambos dedos, así que suele
        implicar una curvatura que el criterio estricto de ``is_two_fingers``
        puede rechazar. Anular y meñique deben seguir recogidos para no
        confundirla con el scroll o la palma.
        """
        return (
            self.index_raised
            and self.middle_raised
            and not self.ring_extended
            and not self.pinky_extended
        )

    @property
    def is_three_fingers(self) -> bool:
        """Índice, medio y anular extendidos; meñique recogido."""
        return (
            self.index_extended
            and self.middle_extended
            and self.ring_extended
            and not self.pinky_extended
        )

    @property
    def is_palm(self) -> bool:
        """Los cuatro dedos largos extendidos."""
        return bool(
            self.index_extended
            and self.middle_extended
            and self.ring_extended
            and self.pinky_extended
        )

    @property
    def is_fist(self) -> bool:
        """Ningún dedo largo extendido."""
        return not (
            self.index_extended
            or self.middle_extended
            or self.ring_extended
            or self.pinky_extended
        )


class HandGeometry:
    """Cálculos geométricos sobre una observación de mano."""

    def __init__(self, observation: HandObservation) -> None:
        aspect = observation.aspect if observation.aspect > 0 else 1.0
        self._obs = observation
        self._aspect = aspect
        self._xy: tuple[tuple[float, float], ...] = tuple(
            (p.x * aspect, p.y) for p in observation.landmarks
        )
        # Escala de la palma: media de la longitud muñeca→nudillo medio y del
        # ancho entre los nudillos índice y meñique.
        self.palm_size = max(
            0.5
            * (self.distance(WRIST, MIDDLE_MCP) + self.distance(INDEX_MCP, PINKY_MCP)),
            1e-6,
        )

    @property
    def aspect(self) -> float:
        return self._aspect

    def distance(self, a: int, b: int) -> float:
        ax, ay = self._xy[a]
        bx, by = self._xy[b]
        return math.hypot(ax - bx, ay - by)

    def _finger_metrics(self, finger: str) -> tuple[float, float]:
        mcp, pip, dip, tip = _FINGER_CHAINS[finger]
        chain = self.distance(mcp, pip) + self.distance(pip, dip) + self.distance(dip, tip)
        if chain <= 1e-9:
            return 0.0, 0.0
        straightness = self.distance(mcp, tip) / chain
        wrist_pip = self.distance(WRIST, pip)
        reach = self.distance(WRIST, tip) / wrist_pip if wrist_pip > 1e-9 else 0.0
        return straightness, reach

    def finger_extended(self, finger: str) -> bool:
        straightness, reach = self._finger_metrics(finger)
        return straightness >= EXTENSION_STRAIGHTNESS and reach >= EXTENSION_REACH

    def finger_raised(self, finger: str) -> bool:
        straightness, reach = self._finger_metrics(finger)
        return straightness >= RAISED_STRAIGHTNESS and reach >= RAISED_REACH

    def pinch_ratio(self) -> float:
        """Distancia pulgar-índice normalizada por el tamaño de la palma."""
        return self.distance(THUMB_TIP, INDEX_TIP) / self.palm_size

    def scissor_ratio(self) -> float:
        """Distancia índice-medio normalizada por el tamaño de la palma.

        Pequeña cuando ambos dedos están juntos (tijera cerrada) y grande
        cuando están separados en V (tijera abierta).
        """
        return self.distance(INDEX_TIP, MIDDLE_TIP) / self.palm_size

    def hand_span(self) -> float:
        """Distancia máxima entre puntos de la mano (para elegir la mano más cercana)."""
        xs = [p[0] for p in self._xy]
        ys = [p[1] for p in self._xy]
        return math.hypot(max(xs) - min(xs), max(ys) - min(ys))

    def features(self) -> HandFeatures:
        index_tip = self._obs.landmarks[INDEX_TIP]
        wrist = self._obs.landmarks[WRIST]
        return HandFeatures(
            index_extended=self.finger_extended("index"),
            middle_extended=self.finger_extended("middle"),
            ring_extended=self.finger_extended("ring"),
            pinky_extended=self.finger_extended("pinky"),
            index_raised=self.finger_raised("index"),
            middle_raised=self.finger_raised("middle"),
            pinch_ratio=self.pinch_ratio(),
            scissor_ratio=self.scissor_ratio(),
            palm_size=self.palm_size,
            index_tip_x=index_tip.x,
            index_tip_y=index_tip.y,
            wrist_y=wrist.y,
        )
