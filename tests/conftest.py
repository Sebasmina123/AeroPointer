"""Utilidades compartidas por las pruebas: manos sintéticas con poses controlables."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from aeropointer.core.types import HandObservation, HandSide, Point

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


def _apply_scissor(points: list[tuple[float, float]], ratio: float) -> None:
    """Abre o cierra la tijera rotando el dedo medio sobre su nudillo.

    La distancia entre las puntas del índice y del medio se ajusta a
    ``ratio * palm_size`` sin deformar la cadena del dedo, así que ambos
    siguen considerándose extendidos.
    """
    palm = _palm_size(points)
    mx, my = points[9]
    ix, iy = points[8]
    ox, oy = points[12]
    length = math.hypot(ox - mx, oy - my)
    reach = math.hypot(ix - mx, iy - my)
    if reach <= 1e-9 or length <= 1e-9:
        return
    target = max(ratio, 0.0) * palm
    target = min(max(target, abs(reach - length) + 1e-5), reach + length - 1e-5)
    cos_alpha = (length * length + reach * reach - target * target) / (2 * length * reach)
    alpha = math.acos(max(-1.0, min(1.0, cos_alpha)))
    base = math.atan2(iy - my, ix - mx)
    original = math.atan2(oy - my, ox - mx)
    candidates = (base + alpha, base - alpha)
    chosen = min(candidates, key=lambda angle: abs(math.remainder(angle - original, math.tau)))
    delta = chosen - original
    cos_d, sin_d = math.cos(delta), math.sin(delta)
    for index in (10, 11, 12):
        px, py = points[index]
        dx, dy = px - mx, py - my
        points[index] = (mx + dx * cos_d - dy * sin_d, my + dx * sin_d + dy * cos_d)


def _bend_finger(
    points: list[tuple[float, float]],
    chain: tuple[int, int, int, int],
    first_deg: float,
    second_deg: float,
) -> None:
    """Curva un dedo en PIP y DIP (grados positivos hacia +X, negativos a -X)."""
    _, pip, dip, tip = chain

    def rotate(point: tuple[float, float], center: tuple[float, float], deg: float) -> tuple[float, float]:
        rad = math.radians(deg)
        dx, dy = point[0] - center[0], point[1] - center[1]
        return (
            center[0] + dx * math.cos(rad) - dy * math.sin(rad),
            center[1] + dx * math.sin(rad) + dy * math.cos(rad),
        )

    points[dip] = rotate(points[dip], points[pip], first_deg)
    points[tip] = rotate(points[tip], points[pip], first_deg)
    points[tip] = rotate(points[tip], points[dip], second_deg)


def _local_points(
    pose: str,
    pinch_ratio: float | None,
    scissor_ratio: float | None = None,
    bend: float = 0.0,
) -> list[tuple[float, float]]:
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
    if (scissor_ratio is not None or bend) and pose != "two":
        raise ValueError("scissor_ratio y bend solo se pueden usar con la pose 'two'")
    if bend:
        # Dedos algo curvados al juntar las puntas: dejan de ser «extendidos»
        # estrictos pero siguen «levantados» para la tijera.
        _bend_finger(points, (5, 6, 7, 8), bend, bend * 0.6)
        _bend_finger(points, (9, 10, 11, 12), -bend, -bend * 0.6)
    if scissor_ratio is not None:
        _apply_scissor(points, scissor_ratio)
    return points


@dataclass(frozen=True)
class SyntheticHand:
    """Mano sintética en coordenadas normalizadas de imagen."""

    pose: str = "point"
    pinch_ratio: float | None = None
    scissor_ratio: float | None = None
    bend: float = 0.0
    cx: float = 0.5
    cy: float = 0.55
    aspect: float = ASPECT
    scale: float = 1.0
    handedness: HandSide | None = None

    def observation(self) -> HandObservation:
        local = _local_points(self.pose, self.pinch_ratio, self.scissor_ratio, self.bend)
        landmarks = tuple(
            Point(
                x=self.cx + (lx * self.scale) / self.aspect,
                y=self.cy + ly * self.scale,
                z=0.0,
            )
            for lx, ly in local
        )
        return HandObservation(
            landmarks=landmarks,
            confidence=0.99,
            aspect=self.aspect,
            handedness=self.handedness,
        )

    def moved(self, dx: float = 0.0, dy: float = 0.0) -> SyntheticHand:
        return replace(self, cx=self.cx + dx, cy=self.cy + dy)

    def with_handedness(self, side: HandSide) -> SyntheticHand:
        return replace(self, handedness=side)

    def with_pose(self, pose: str) -> SyntheticHand:
        return replace(self, pose=pose, pinch_ratio=None, scissor_ratio=None, bend=0.0)

    def with_pinch(self, ratio: float | None) -> SyntheticHand:
        return replace(self, pinch_ratio=ratio)

    def with_scissor(self, ratio: float | None) -> SyntheticHand:
        return replace(self, scissor_ratio=ratio)

    @property
    def index_tip(self) -> tuple[float, float]:
        """Punta del índice en coordenadas normalizadas."""
        obs = self.observation()
        tip = obs.landmarks[8]
        return tip.x, tip.y
