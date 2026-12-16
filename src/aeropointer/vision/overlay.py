"""Dibujo de la superposición de depuración sobre la vista previa."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from aeropointer.core.keyboard import FINGER_COLORS_BGR, FingerPoint
from aeropointer.core.types import HandObservation, HandSide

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
_ACTIONS = (90, 190, 245)  # ámbar anaranjado para la mano de acciones
_BONE = (240, 244, 248)
_CLICK = (130, 235, 120)  # verde de confirmación
_DARK = (18, 26, 36)
_REGION = (120, 160, 70)
_WARN = (70, 190, 250)  # ámbar de «cerrando»
_WHITE = (245, 248, 252)


@dataclass(frozen=True, slots=True)
class ScissorGuide:
    """Estado de la tijera que la vista previa usa para dar retroalimentación."""

    # idle | open | closing | wait_open (clic recién disparado)
    phase: str = "idle"
    two_fingers: bool = False
    middle_raised: bool = False


@dataclass(frozen=True, slots=True)
class PreviewHand:
    """Mano que se dibuja en la vista previa junto a su papel en la sesión."""

    observation: HandObservation
    role: str = "both"  # both | pointer | actions
    label: str = ""


def _badge(
    image: np.ndarray,
    text: str,
    center_x: int,
    center_y: int,
    color: tuple[int, int, int],
) -> None:
    """Dibuja una etiqueta pequeña con fondo oscuro, dentro de la imagen."""
    height, width = image.shape[:2]
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = 0.42
    thickness = 1
    (text_w, text_h), _ = cv2.getTextSize(text, font, scale, thickness)
    box_w = text_w + 14
    box_h = text_h + 12
    x0 = max(4, min(width - box_w - 4, center_x - box_w // 2))
    y0 = max(4, min(height - box_h - 4, center_y - box_h))
    cv2.rectangle(image, (x0, y0), (x0 + box_w, y0 + box_h), _DARK, -1)
    cv2.rectangle(image, (x0, y0), (x0 + box_w, y0 + box_h), color, 1, cv2.LINE_AA)
    cv2.putText(
        image,
        text,
        (x0 + 7, y0 + text_h + 6),
        font,
        scale,
        color,
        thickness,
        cv2.LINE_AA,
    )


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


def _draw_hand(
    preview: np.ndarray,
    observation: HandObservation,
    width: int,
    height: int,
    accent: tuple[int, int, int],
    scissor: ScissorGuide | None = None,
    label: str = "",
) -> None:
    """Dibuja el esqueleto de una mano, la guía de tijera y su etiqueta."""
    points = [
        (round(p.x * (width - 1)), round(p.y * (height - 1)))
        for p in observation.landmarks
    ]
    for a, b in HAND_CONNECTIONS:
        cv2.line(preview, points[a], points[b], _DARK, 4, cv2.LINE_AA)
        cv2.line(preview, points[a], points[b], accent, 2, cv2.LINE_AA)
    for i, (px, py) in enumerate(points):
        radius = 5 if i in (4, 8) else 3
        color = _WHITE if i in (4, 8) else _BONE
        cv2.circle(preview, (px, py), radius + 1, _DARK, -1, cv2.LINE_AA)
        cv2.circle(preview, (px, py), radius, color, -1, cv2.LINE_AA)
    # Resaltar la punta del índice, que es el puntero.
    idx_x, idx_y = points[8]
    cv2.circle(preview, (idx_x, idx_y), 8, accent, 2, cv2.LINE_AA)

    if label:
        wrist_x, wrist_y = points[0]
        _badge(preview, label, wrist_x, wrist_y - 16, accent)

    if scissor is not None:
        mid_x, mid_y = points[12]
        # La «bolita» del dedo medio confirma que se está detectando el
        # segundo dedo, igual que la del índice.
        if scissor.middle_raised:
            cv2.circle(preview, (mid_x, mid_y), 8, accent, 2, cv2.LINE_AA)

        show_link = scissor.two_fingers or scissor.phase != "idle"
        if show_link and scissor.middle_raised:
            phase = scissor.phase
            just_clicked = phase in ("wait_open", "clicked")
            if just_clicked:
                color, label_text, thickness = _CLICK, "Clic", 3
            elif phase == "closing":
                color, label_text, thickness = _WARN, "Cierra", 3
            elif phase == "open":
                color, label_text, thickness = _ACCENT, "Tijera lista", 2
            elif scissor.two_fingers:
                color, label_text, thickness = _BONE, "Separa y junta", 2
            else:
                color, label_text, thickness = _BONE, "", 2
            cv2.line(preview, (idx_x, idx_y), (mid_x, mid_y), color, thickness, cv2.LINE_AA)
            if just_clicked:
                cv2.circle(preview, (idx_x, idx_y), 9, color, 3, cv2.LINE_AA)
                cv2.circle(preview, (mid_x, mid_y), 9, color, 3, cv2.LINE_AA)
            if label_text:
                label_y = min(idx_y, mid_y) - 18
                if label_y < 26:
                    # Si las puntas están cerca del borde superior, la
                    # etiqueta se coloca debajo para no taparlas.
                    label_y = max(idx_y, mid_y) + 30
                _badge(preview, label_text, (idx_x + mid_x) // 2, label_y, color)


def render_preview(
    frame_bgr: np.ndarray,
    observation: HandObservation | None = None,
    active_region: tuple[float, float, float, float] | None = None,
    pointer_norm: tuple[float, float] | None = None,
    width: int = 640,
    height: int = 360,
    scissor: ScissorGuide | None = None,
    hands: Sequence[PreviewHand] | None = None,
    keyboard_points: Sequence[FingerPoint] = (),
) -> np.ndarray:
    """Redimensiona el fotograma y dibuja zona activa, esqueleto y puntero virtual.

    ``frame_bgr`` ya debe venir en el sentido intuitivo (espejado horizontalmente).
    El resultado es una imagen BGR de ``width`` x ``height``. Si se pasa
    ``scissor``, se marca la punta del dedo medio y se muestra el estado de la
    tijera (lista, cerrando o clic) junto a las puntas de índice y medio.
    Con ``hands`` se dibujan varias manos con su papel («Puntero» en turquesa,
    «Acciones» en ámbar); la guía de tijera se aplica a la mano que coincide
    con ``observation``.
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

    if hands is not None:
        primary_drawn = False
        for hand in hands:
            is_primary = observation is not None and (
                hand.observation is observation or hand.observation == observation
            )
            accent = _ACTIONS if hand.role == "actions" else _ACCENT
            _draw_hand(
                preview,
                hand.observation,
                width,
                height,
                accent,
                scissor if is_primary else None,
                hand.label,
            )
            if is_primary:
                primary_drawn = True
        if observation is not None and not primary_drawn:
            _draw_hand(preview, observation, width, height, _ACCENT, scissor)
    elif observation is not None:
        _draw_hand(preview, observation, width, height, _ACCENT, scissor)

    # Puntas de los dedos para el teclado: solo se reciben cuando está abierto.
    for point in keyboard_points:
        px = round(point.camera_x * (width - 1))
        py = round(point.camera_y * (height - 1))
        color = FINGER_COLORS_BGR.get(point.finger, _ACCENT)
        side = "D" if point.side is HandSide.RIGHT else "I"
        label = f"{side}:{point.finger[:2].upper()}"
        radius = 11 if point.dwell_progress > 0 else 8
        cv2.circle(preview, (px, py), radius + 2, _DARK, -1, cv2.LINE_AA)
        cv2.circle(preview, (px, py), radius, color, -1, cv2.LINE_AA)
        cv2.circle(preview, (px, py), radius, _WHITE, 2, cv2.LINE_AA)
        _badge(preview, label, px, py - radius - 4, color)

    if pointer_norm is not None:
        px = round(pointer_norm[0] * (width - 1))
        py = round(pointer_norm[1] * (height - 1))
        cv2.circle(preview, (px, py), 8, _DARK, -1, cv2.LINE_AA)
        cv2.circle(preview, (px, py), 6, _ACCENT, 2, cv2.LINE_AA)
        cv2.line(preview, (px - 11, py), (px + 11, py), _ACCENT, 1, cv2.LINE_AA)
        cv2.line(preview, (px, py - 11), (px, py + 11), _ACCENT, 1, cv2.LINE_AA)

    return preview
