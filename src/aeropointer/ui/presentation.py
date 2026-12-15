"""Traducción de estados internos a textos en español para la interfaz."""

from __future__ import annotations

from dataclasses import dataclass

from aeropointer.core.types import Gesture, HoldAction
from aeropointer.runtime.controller import RuntimeSnapshot

HOTKEY_LABEL = "Ctrl + Alt + Espacio"


@dataclass(frozen=True, slots=True)
class DisplayInfo:
    title: str
    hint: str
    hold_text: str | None = None
    hold_progress: float = 0.0
    hold_tone: str = "normal"


def mode_pill(snapshot: RuntimeSnapshot) -> tuple[str, str]:
    """Etiqueta y tono del indicador de estado principal."""
    if snapshot.error and not snapshot.running:
        return "Sin conexión", "error"
    if snapshot.loading:
        return "Iniciando…", "neutral"
    if not snapshot.running:
        return "Detenida", "neutral"
    if snapshot.paused:
        return "En pausa", "warning"
    if snapshot.simulated:
        return "Simulación", "sim"
    return "En vivo", "live"


def output_label(snapshot: RuntimeSnapshot) -> str:
    if snapshot.error and not snapshot.running:
        return "Sin salida"
    if snapshot.loading:
        return "—"
    return "Simulación" if snapshot.simulated else "Mouse real"


def gesture_display(snapshot: RuntimeSnapshot) -> DisplayInfo:
    """Título, ayuda y barra de sostenimiento para el gesto actual."""
    if snapshot.error and not snapshot.running:
        return DisplayInfo("No se pudo iniciar", snapshot.error)
    if snapshot.loading:
        return DisplayInfo("Preparando todo", snapshot.notice or "Iniciando…")
    if not snapshot.running:
        return DisplayInfo("Cámara detenida", "Pulsa «Reiniciar cámara» para volver a empezar.")

    hold_text: str | None = None
    hold_tone = "normal"
    if snapshot.hold_action is HoldAction.PAUSE:
        hold_text = "Mantén el puño para pausar"
        hold_tone = "warning"
    elif snapshot.hold_action is HoldAction.RESUME:
        hold_text = "Mantén la palma para reanudar"
        hold_tone = "resume"

    if not snapshot.hand_present:
        if snapshot.paused:
            return DisplayInfo(
                "En pausa",
                "Muestra la palma abierta y mantenla 0,6 s para reanudar.",
                "Mantén la palma para reanudar" if snapshot.paused else None,
                0.0,
                "resume",
            )
        return DisplayInfo("Esperando tu mano", "Coloca la mano frente a la cámara y levanta solo el índice.")

    gesture = snapshot.gesture
    if gesture is Gesture.MOVE:
        return DisplayInfo("Mover puntero", "☝ Mantén solo el índice extendido.")
    if gesture is Gesture.LEFT_CLICK:
        return DisplayInfo("Clic izquierdo", "Mantén la pinza y mueve para arrastrar.")
    if gesture is Gesture.DRAG:
        return DisplayInfo("Arrastrando", "Suelta la pinza para soltar el botón.")
    if gesture is Gesture.RIGHT_CLICK:
        return DisplayInfo("Clic derecho", "✌ Toque con índice y medio.")
    if gesture is Gesture.SCROLL:
        if snapshot.scroll_direction > 0:
            return DisplayInfo("Scroll ↑", "Mueve la mano con tres dedos para desplazarte.")
        if snapshot.scroll_direction < 0:
            return DisplayInfo("Scroll ↓", "Mueve la mano con tres dedos para desplazarte.")
        return DisplayInfo("Scroll", "Mueve la mano arriba o abajo con tres dedos.")
    if gesture is Gesture.PAUSED:
        return DisplayInfo(
            "En pausa",
            "Abre la palma y mantenla 0,6 s para reanudar.",
            hold_text,
            snapshot.hold_progress,
            "resume",
        )

    # NEUTRAL
    if snapshot.hold_action is HoldAction.PAUSE:
        return DisplayInfo(
            "En espera",
            "Sigue cerrando el puño para pausar.",
            hold_text,
            snapshot.hold_progress,
            hold_tone,
        )
    return DisplayInfo(
        "En espera",
        "Levanta solo el índice para mover · ✌ toca para clic derecho.",
    )


def region_text(region: tuple[float, float, float, float]) -> str:
    x0, y0, x1, y1 = region
    return f"Zona activa: X {round(x0 * 100)}–{round(x1 * 100)} % · Y {round(y0 * 100)}–{round(y1 * 100)} %"
