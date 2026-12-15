"""Utilidades compartidas por las pruebas: manos sintéticas con poses controlables."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from aeropointer.core.types import HandObservation, Point

ASPECT = 16 / 9

# Coordenadas locales en «alturas de fotograma» (X derecha, Y hacia abajo),
# con la muñeca en (0, 0). El índice apuntando hacia arriba es la pose MOVE.
_MCP: dict[str, tuple[float, float]] = {
    "index": (-0.085, -0.200),
    "middle": (-0.025, -0.225),
    "ring": (0.035, -0.215),
    "pinky": (0.095, -0.185),
}
_SEGMENTS: dict[str, tuple[float, float, float]] = {
    "index": (0.055, 0.040, 0.030),
    "middle": (0.060, 0.042, 0.033),
    "ring": (0.055, 0.038, 0.030),
    "pinky": (0.040, 0.028, 0.022),
}
_FINGER_NAMES = ("index", "middle", "ring", "pinky")
_THUMB_BASE = (
    (-0.065, -0.045),
    (-0.125, -0.105),
    (-0.160, -0.160),
    (-0.190, -0.215),
)


def _palm_size(points: list[tuple[float, float]]) -> float:
    def dist(a: int, b: int) -> float:
        return math.hypot(points[a][0] - points[b][0], points[a][1] - points[b][1])

    return max(0.5 * (dist(0, 9) + dist(5, 17)), 1e-6)


def _local_points(pose: str, pinch_ratio: float | None) -> list[tuple[float, float]]:
    if pose not in {"point", "palm", "fist", "two", "three", "pinch"}:
        raise ValueError(f"Pose desconocida: {pose}")
    extended = {
        "point": {"index"},
        "pinch": {"index"},
        "palm": {"index", "middle", "ring", "pinky"},
        "fist": set(),
        "two": {"index", "middle"},
        "three": {"index", "middle", "ring"},
    }[pose]

    points: list[tuple[float, float]] = [(0.0, 0.0)]
    # Pulgar: 1..4
    points.extend(_THUMB_BASE)
    # Cuatro dedos largos en orden 5..20
    for name in _FINGER_NAMES:
        mx, my = _MCP[name]
        points.append((mx, my))
        if name in extended:
            a, b, c = _SEGMENTS[name]
            points.append((mx, my - a))
            points.append((mx, my - a - b))
            points.append((mx, my - a - b - c))
        else:
            points.append((mx, my - 0.030))
            points.append((mx, my - 0.004))
            points.append((mx, my + 0.020))
    assert len(points) == 21

    if pinch_ratio is not None or pose == "pinch":
        ratio = 0.15 if pinch_ratio is None else pinch_ratio
        palm = _palm_size(points)
        ix, iy = points[8]
        # Coloca la punta del pulgar a una distancia controlada de la del índice.
        dx, dy = -0.6 * ratio * palm, 0.8 * ratio * palm
        points[4] = (ix + dx, iy + dy)
    return points


@dataclass(frozen=True)
class SyntheticHand:
    """Mano sintética en coordenadas normalizadas de imagen."""

    pose: str = "point"
    pinch_ratio: float | None = None
    cx: float = 0.5
    cy: float = 0.55
    aspect: float = ASPECT
    scale: float = 1.0

    def observation(self) -> HandObservation:
        local = _local_points(self.pose, self.pinch_ratio)
        landmarks = tuple(
            Point(
                x=self.cx + (lx * self.scale) / self.aspect,
                y=self.cy + ly * self.scale,
                z=0.0,
            )
            for lx, ly in local
        )
        return HandObservation(landmarks=landmarks, confidence=0.99, aspect=self.aspect)

    def moved(self, dx: float = 0.0, dy: float = 0.0) -> SyntheticHand:
        return replace(self, cx=self.cx + dx, cy=self.cy + dy)

    def with_pose(self, pose: str) -> SyntheticHand:
        return replace(self, pose=pose, pinch_ratio=None)

    def with_pinch(self, ratio: float | None) -> SyntheticHand:
        return replace(self, pinch_ratio=ratio)

    @property
    def index_tip(self) -> tuple[float, float]:
        """Punta del índice en coordenadas normalizadas."""
        obs = self.observation()
        tip = obs.landmarks[8]
        return tip.x, tip.y
