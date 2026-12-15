"""Dibujo de la superposición de depuración sobre la vista previa."""

from __future__ import annotations

import cv2
import numpy as np

from aeropointer.core.types import HandObservation

HAND_CONNECTIONS: tuple[tuple[int, int], ...] = (
    (0, 1),
    (1, 2),
    (2, 3),
    (3, 4),
    (0, 5),
    (5, 6),
    (6, 7),
    (7, 8),
    (5, 9),
    (9, 10),
    (10, 11),
    (11, 12),
    (9, 13),
    (13, 14),
    (14, 15),
    (15, 16),
    (13, 17),
    (17, 18),
    (18, 19),
    (19, 20),
    (0, 17),
)

# Colores en BGR
_ACCENT = (186, 208, 53)  # cian/turquesa de la marca
_BONE = (240, 244, 248)
_DARK = (18, 26, 36)
_REGION = (120, 160, 70)
_WHITE = (245, 248, 252)


def _dashed_rect(
    image: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    color: tuple[int, int, int],
    thickness: int = 1,
    dash: int = 9,
    gap: int = 7,
) -> None:
    def dashed_line(ax: int, ay: int, bx: int, by: int) -> None:
        length = max(abs(bx - ax), abs(by - ay))
        if length == 0:
            return
        steps = int(length // (dash + gap)) + 1
        for i in range(steps):
            s = i * (dash + gap)
            e = min(s + dash, length)
            if s >= length:
                break
            p1 = (round(ax + (bx - ax) * s / length), round(ay + (by - ay) * s / length))
            p2 = (round(ax + (bx - ax) * e / length), round(ay + (by - ay) * e / length))
            cv2.line(image, p1, p2, color, thickness, cv2.LINE_AA)

    dashed_line(x0, y0, x1, y0)
    dashed_line(x1, y0, x1, y1)
    dashed_line(x1, y1, x0, y1)
    dashed_line(x0, y1, x0, y0)


def render_preview(
    frame_bgr: np.ndarray,
    observation: HandObservation | None = None,
    active_region: tuple[float, float, float, float] | None = None,
    pointer_norm: tuple[float, float] | None = None,
    width: int = 640,
    height: int = 360,
) -> np.ndarray:
    """Redimensiona el fotograma y dibuja zona activa, esqueleto y puntero virtual.

    ``frame_bgr`` ya debe venir en el sentido intuitivo (espejado horizontalmente).
    El resultado es una imagen BGR de ``width`` x ``height``.
    """
    preview = cv2.resize(frame_bgr, (width, height), interpolation=cv2.INTER_AREA)

    if active_region is not None:
        x0n, y0n, x1n, y1n = active_region
        x0, x1 = int(x0n * (width - 1)), int(x1n * (width - 1))
        y0, y1 = int(y0n * (height - 1)), int(y1n * (height - 1))
        _dashed_rect(preview, x0, y0, x1, y1, _REGION, 1)
        cv2.putText(
            preview,
            "ZONA ACTIVA",
            (x0 + 6, y0 - 7),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.38,
            _REGION,
            1,
            cv2.LINE_AA,
        )

    if observation is not None:
        points = [
            (round(p.x * (width - 1)), round(p.y * (height - 1)))
            for p in observation.landmarks
        ]
        for a, b in HAND_CONNECTIONS:
            cv2.line(preview, points[a], points[b], _DARK, 4, cv2.LINE_AA)
            cv2.line(preview, points[a], points[b], _ACCENT, 2, cv2.LINE_AA)
        for i, (px, py) in enumerate(points):
            radius = 5 if i in (4, 8) else 3
            color = _WHITE if i in (4, 8) else _BONE
            cv2.circle(preview, (px, py), radius + 1, _DARK, -1, cv2.LINE_AA)
            cv2.circle(preview, (px, py), radius, color, -1, cv2.LINE_AA)
        # Resaltar la punta del índice, que es el puntero.
        idx_x, idx_y = points[8]
        cv2.circle(preview, (idx_x, idx_y), 8, _ACCENT, 2, cv2.LINE_AA)

    if pointer_norm is not None:
        px = round(pointer_norm[0] * (width - 1))
        py = round(pointer_norm[1] * (height - 1))
        cv2.circle(preview, (px, py), 8, _DARK, -1, cv2.LINE_AA)
        cv2.circle(preview, (px, py), 6, _ACCENT, 2, cv2.LINE_AA)
        cv2.line(preview, (px - 11, py), (px + 11, py), _ACCENT, 1, cv2.LINE_AA)
        cv2.line(preview, (px, py - 11), (px, py + 11), _ACCENT, 1, cv2.LINE_AA)

    return preview
