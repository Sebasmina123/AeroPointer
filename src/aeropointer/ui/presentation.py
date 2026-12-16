"""Traducción de estados internos a textos en español para la interfaz."""

from __future__ import annotations

from dataclasses import dataclass

from aeropointer.core.types import DragMode, Gesture, HandSide, HoldAction, Trigger
from aeropointer.runtime.controller import RuntimeSnapshot

HOTKEY_LABEL = "Ctrl + Alt + Espacio"
RESUME_HINT = "Pulsa «Reanudar» en el panel o en la bandeja, o usa Ctrl + Alt + Espacio."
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


def side_label(side: HandSide) -> str:
    """Nombre en español de la mano física."""
    return "derecha" if side is HandSide.RIGHT else "izquierda"


def _action_hint(snapshot: RuntimeSnapshot, text: str) -> str:
    """Antepone la mano de acciones cuando el modo dos manos está activo."""
    if not snapshot.two_hands:
        return text
    side = side_label(snapshot.action_hand)
    if not text:
        return text
    return f"Con la mano {side}: {text[0].lower()}{text[1:]}"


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
    if snapshot.keyboard_open:
        return "Teclado", "live"
    if snapshot.keyboard_summon_progress > 0:
        return "Teclado…", "warning"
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

    two_hands = snapshot.two_hands
    pointer_side = side_label(snapshot.pointer_hand)
    action_side = side_label(snapshot.action_hand)

    hold_text: str | None = None
    hold_tone = "normal"
    if snapshot.keyboard_open:
        return DisplayInfo(
            "Teclado en pantalla",
            "Apunta con tus dedos sobre las teclas y mantenlos un instante para escribir · "
            "dos puños durante 2 s para cerrarlo.",
            (
                "Mantén los dos puños para cerrar el teclado"
                if snapshot.keyboard_summon_progress > 0
                else None
            ),
            snapshot.keyboard_summon_progress,
            "warning",
        )
    if snapshot.keyboard_summon_progress > 0:
        return DisplayInfo(
            "Teclado en pantalla",
            "Sigue manteniendo los dos puños para abrir el teclado…",
            "Mantén los dos puños para abrir el teclado",
            snapshot.keyboard_summon_progress,
            "warning",
        )
    if snapshot.voice_state == "listening":
        hint = (
            f"Te escucho: «{snapshot.voice_partial}»"
            if snapshot.voice_partial
            else (snapshot.voice_status or "Habla cerca del micrófono.")
        )
        return DisplayInfo("Escuchando", hint)
    if snapshot.voice_state in {"starting", "error"}:
        return DisplayInfo(
            "Dictado por voz",
            snapshot.voice_status or "Preparando el micrófono…",
        )
    if snapshot.hold_action is HoldAction.PAUSE:
        hold_text = (
            f"Mantén el puño con la mano {action_side} para pausar"
            if two_hands
            else "Mantén el puño para pausar"
        )
        hold_tone = "warning"
    elif snapshot.hold_action is HoldAction.RESUME:
        hold_text = (
            f"Mantén la palma con la mano {action_side} para reanudar"
            if two_hands
            else "Mantén la palma para reanudar"
        )
        hold_tone = "resume"

    if not snapshot.hand_present:
        if snapshot.paused:
            if not snapshot.pause_with_gestures:
                return DisplayInfo("En pausa", RESUME_HINT)
            hint = (
                f"Muestra la palma abierta con la mano {action_side} y mantenla 0,6 s para reanudar."
                if two_hands
                else "Muestra la palma abierta y mantenla 0,6 s para reanudar."
            )
            return DisplayInfo(
                "En pausa",
                hint,
                hold_text if hold_text is not None else (
                    f"Mantén la palma con la mano {action_side} para reanudar"
                    if two_hands
                    else "Mantén la palma para reanudar"
                ),
                0.0,
                "resume",
            )
        if two_hands:
            return DisplayInfo(
                "Esperando tus manos",
                f"Coloca la mano {pointer_side} para mover el puntero y la {action_side} "
                "para hacer clic, arrastrar y hacer scroll.",
            )
        return DisplayInfo("Esperando tu mano", "Coloca la mano frente a la cámara y levanta solo el índice.")

    gesture = snapshot.gesture
    actions = snapshot.actions
    if gesture is Gesture.MOVE:
        if two_hands:
            hint = f"☝ Mantén solo el índice extendido con la mano {pointer_side}."
            if not snapshot.action_present:
                hint += f" Acerca la mano {action_side} para hacer clic."
            return DisplayInfo("Mover puntero", hint)
        return DisplayInfo("Mover puntero", "☝ Mantén solo el índice extendido.")
    if gesture is Gesture.LEFT_CLICK:
        if actions.drag is DragMode.PINCH:
            hint = "Mantén la pinza y mueve para arrastrar."
        elif actions.drag is DragMode.INDEX_HOLD:
            hint = "Pliega el índice y mueve para arrastrar."
        else:
            hint = f"Clic izquierdo: {trigger_hint(actions.left_click).lower()}."
        return DisplayInfo("Clic izquierdo", _action_hint(snapshot, hint))
    if gesture is Gesture.DRAG:
        if actions.drag is DragMode.INDEX_HOLD:
            hint = "Extiende el índice para soltar el botón."
        else:
            hint = "Suelta la pinza para soltar el botón."
        return DisplayInfo("Arrastrando", _action_hint(snapshot, hint))
    if gesture is Gesture.RIGHT_CLICK:
        return DisplayInfo(
            "Clic derecho",
            _action_hint(snapshot, trigger_hint(actions.right_click) + "."),
        )
    if gesture is Gesture.SCROLL:
        if snapshot.scroll_direction != 0:
            hint = "Mueve la mano con tres dedos para desplazarte."
        else:
            hint = "Mueve la mano arriba o abajo con tres dedos."
        title = (
            "Scroll ↑"
            if snapshot.scroll_direction > 0
            else ("Scroll ↓" if snapshot.scroll_direction < 0 else "Scroll")
        )
        return DisplayInfo(title, _action_hint(snapshot, hint))
    if gesture is Gesture.PAUSED:
        if not snapshot.pause_with_gestures:
            return DisplayInfo("En pausa", RESUME_HINT)
        hint = (
            f"Abre la palma con la mano {action_side} y mantenla 0,6 s para reanudar."
            if two_hands
            else "Abre la palma y mantenla 0,6 s para reanudar."
        )
        return DisplayInfo(
            "En pausa",
            hint,
            hold_text,
            snapshot.hold_progress,
            "resume",
        )

    # NEUTRAL
    if snapshot.hold_action is HoldAction.PAUSE:
        return DisplayInfo(
            "En espera",
            _action_hint(snapshot, "Sigue cerrando el puño para pausar."),
            hold_text,
            snapshot.hold_progress,
            hold_tone,
        )
    if two_hands:
        if not snapshot.action_present and snapshot.pointer_present:
            neutral_hint = (
                f"Mueve con la mano {pointer_side} ☝ · acerca la mano {action_side} "
                "para hacer clic."
            )
        elif not snapshot.pointer_present and snapshot.action_present:
            neutral_hint = (
                f"Coloca la mano {pointer_side} para mover el puntero · "
                f"la mano {action_side} hará clic."
            )
        else:
            neutral_hint = (
                f"Con la mano {pointer_side}: ☝ mueve el puntero · con la {action_side}: "
                f"{trigger_hint(actions.left_click).lower()}."
            )
        return DisplayInfo("En espera", neutral_hint)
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
