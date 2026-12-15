"""Traducción de estados internos a textos en español para la interfaz."""

from __future__ import annotations

from dataclasses import dataclass

from aeropointer.core.types import DragMode, Gesture, HoldAction, Trigger
from aeropointer.runtime.controller import RuntimeSnapshot

HOTKEY_LABEL = "Ctrl + Alt + Espacio"
SMALL_REGION_SPAN = 0.12

TRIGGER_HINTS: dict[Trigger, str] = {
    Trigger.PINCH: "Pinza pulgar–índice",
    Trigger.SCISSOR: "Con ✌️, separa y junta índice y medio",
    Trigger.VERTICAL_TAP: "Baja y sube el índice en el sitio",
    Trigger.INDEX_TAP: "Pliega y extiende el índice rápido",
    Trigger.TWO_FINGER_TAP: "Con ✌️, ciérralos y vuelve a abrirlos",
}


def trigger_hint(trigger: Trigger) -> str:
    """Descripción breve del gesto asociado a un disparador."""
    return TRIGGER_HINTS.get(trigger, str(trigger))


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
    actions = snapshot.actions
    if gesture is Gesture.MOVE:
        return DisplayInfo("Mover puntero", "☝ Mantén solo el índice extendido.")
    if gesture is Gesture.LEFT_CLICK:
        if actions.drag is DragMode.PINCH:
            hint = "Mantén la pinza y mueve para arrastrar."
        elif actions.drag is DragMode.INDEX_HOLD:
            hint = "Pliega el índice y mueve para arrastrar."
        else:
            hint = f"Clic izquierdo: {trigger_hint(actions.left_click).lower()}."
        return DisplayInfo("Clic izquierdo", hint)
    if gesture is Gesture.DRAG:
        if actions.drag is DragMode.INDEX_HOLD:
            hint = "Extiende el índice para soltar el botón."
        else:
            hint = "Suelta la pinza para soltar el botón."
        return DisplayInfo("Arrastrando", hint)
    if gesture is Gesture.RIGHT_CLICK:
        return DisplayInfo("Clic derecho", trigger_hint(actions.right_click) + ".")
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
    neutral_hint = {
        Trigger.PINCH: "Levanta solo el índice para mover · pinza para clic izquierdo.",
        Trigger.SCISSOR: "Levanta solo el índice para mover · ✌️ separa y junta para clic izquierdo.",
        Trigger.VERTICAL_TAP: "Levanta el índice para mover · baja y súbelo para clic izquierdo.",
        Trigger.INDEX_TAP: "Levanta el índice para mover · pliégalo y extiéndelo para clic izquierdo.",
        Trigger.TWO_FINGER_TAP: "Levanta solo el índice para mover · ✌️ toca para clic izquierdo.",
    }.get(actions.left_click, "Levanta solo el índice para mover.")
    return DisplayInfo("En espera", neutral_hint)


def region_text(region: tuple[float, float, float, float]) -> str:
    x0, y0, x1, y1 = region
    width = x1 - x0
    height = y1 - y0
    text = (
        f"Zona activa: X {round(x0 * 100)}–{round(x1 * 100)} % · "
        f"Y {round(y0 * 100)}–{round(y1 * 100)} % · "
        f"tamaño {round(width * 100)} × {round(height * 100)} %"
    )
    if width < SMALL_REGION_SPAN or height < SMALL_REGION_SPAN:
        text += " · ¡zona pequeña!"
    return text
