from __future__ import annotations

import numpy as np

from aeropointer.core.gesture_engine import ActionBindings
from aeropointer.core.types import DragMode, Gesture, HoldAction, Trigger
from aeropointer.runtime.controller import RuntimeSnapshot
from aeropointer.ui.presentation import (
    gesture_display,
    mode_pill,
    output_label,
    region_text,
    trigger_hint,
)
from aeropointer.vision.overlay import ScissorGuide, render_preview
from tests.conftest import SyntheticHand


def snap(**overrides: object) -> RuntimeSnapshot:
    base: dict[str, object] = {
        "running": True,
        "loading": False,
        "simulated": True,
        "hand_present": True,
        "gesture": Gesture.NEUTRAL,
    }
    base.update(overrides)
    return RuntimeSnapshot(**base)  # type: ignore[arg-type]


# ------------------------------------------------------------------ mode_pill
def test_mode_pill_reflects_snapshot_state() -> None:
    assert mode_pill(snap(running=False, loading=True)) == ("Iniciando…", "neutral")
    assert mode_pill(snap(running=False, loading=False, error="x")) == ("Sin conexión", "error")
    assert mode_pill(snap(running=False, loading=False)) == ("Detenida", "neutral")
    assert mode_pill(snap(paused=True)) == ("En pausa", "warning")
    assert mode_pill(snap(simulated=True)) == ("Simulación", "sim")
    assert mode_pill(snap(simulated=False)) == ("En vivo", "live")


def test_output_label() -> None:
    assert output_label(snap(running=False, loading=False, error="x")) == "Sin salida"
    assert output_label(snap(loading=True)) == "—"
    assert output_label(snap(simulated=True)) == "Simulación"
    assert output_label(snap(simulated=False)) == "Mouse real"


def test_region_text_formats_percentages() -> None:
    text = region_text((0.18, 0.14, 0.82, 0.78))
    assert "18" in text and "82" in text and "14" in text and "78" in text
    assert "Zona activa" in text
    assert "tamaño 64 × 64 %" in text
    assert "pequeña" not in text


def test_region_text_warns_when_zone_is_small() -> None:
    text = region_text((0.4, 0.4, 0.46, 0.45))
    assert "tamaño 6 × 5 %" in text
    assert "pequeña" in text


# ------------------------------------------------------------ gesture_display
def test_gesture_display_loading_error_and_stopped() -> None:
    info = gesture_display(snap(running=False, loading=False, error="Sin cámara"))
    assert info.title == "No se pudo iniciar"
    assert info.hint == "Sin cámara"

    info = gesture_display(snap(running=False, loading=True, notice="Abriendo la cámara…"))
    assert info.title == "Preparando todo"
    assert info.hint == "Abriendo la cámara…"

    info = gesture_display(snap(running=False, loading=False))
    assert info.title == "Cámara detenida"


def test_gesture_display_paused_and_no_hand() -> None:
    info = gesture_display(snap(paused=True, hand_present=False, gesture=Gesture.PAUSED))
    assert info.title == "En pausa"
    assert info.hold_text is not None and "palma" in info.hold_text.lower()
    assert info.hold_tone == "resume"

    info = gesture_display(snap(hand_present=False, gesture=Gesture.NO_HAND))
    assert info.title == "Esperando tu mano"


def test_gesture_display_each_gesture() -> None:
    assert gesture_display(snap(gesture=Gesture.MOVE)).title == "Mover puntero"
    assert gesture_display(snap(gesture=Gesture.LEFT_CLICK)).title == "Clic izquierdo"
    drag = gesture_display(snap(gesture=Gesture.DRAG))
    assert drag.title == "Arrastrando"
    assert gesture_display(snap(gesture=Gesture.RIGHT_CLICK)).title == "Clic derecho"
    assert gesture_display(snap(gesture=Gesture.SCROLL, scroll_direction=1)).title == "Scroll ↑"
    assert gesture_display(snap(gesture=Gesture.SCROLL, scroll_direction=-1)).title == "Scroll ↓"
    assert gesture_display(snap(gesture=Gesture.SCROLL, scroll_direction=0)).title == "Scroll"


def test_gesture_display_adapts_to_action_bindings() -> None:
    actions = ActionBindings(
        left_click=Trigger.VERTICAL_TAP,
        right_click=Trigger.PINCH,
        drag=DragMode.INDEX_HOLD,
    )
    info = gesture_display(snap(gesture=Gesture.LEFT_CLICK, actions=actions))
    assert info.title == "Clic izquierdo"
    assert "pliega" in info.hint.lower()

    drag = gesture_display(snap(gesture=Gesture.DRAG, actions=actions))
    assert "índice" in drag.hint.lower()

    right = gesture_display(snap(gesture=Gesture.RIGHT_CLICK, actions=actions))
    assert "pinza" in right.hint.lower()

    neutral = gesture_display(snap(gesture=Gesture.NEUTRAL, actions=actions))
    assert "baja y súbelo" in neutral.hint.lower()

    no_drag_actions = ActionBindings(
        left_click=Trigger.VERTICAL_TAP,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.NONE,
    )
    left = gesture_display(snap(gesture=Gesture.LEFT_CLICK, actions=no_drag_actions))
    assert "baja y sube" in left.hint.lower()
    assert trigger_hint(Trigger.TWO_FINGER_TAP) == "Con ✌️, ciérralos y vuelve a abrirlos"

    scissor_actions = ActionBindings(
        left_click=Trigger.SCISSOR,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.NONE,
    )
    scissor_left = gesture_display(snap(gesture=Gesture.LEFT_CLICK, actions=scissor_actions))
    assert "separa y junta" in scissor_left.hint.lower()
    scissor_neutral = gesture_display(snap(gesture=Gesture.NEUTRAL, actions=scissor_actions))
    assert "separa y junta" in scissor_neutral.hint.lower()


def test_gesture_display_hold_progress_and_tone() -> None:
    pause_hold = gesture_display(
        snap(
            gesture=Gesture.NEUTRAL,
            hold_action=HoldAction.PAUSE,
            hold_progress=0.4,
        )
    )
    assert pause_hold.hold_text == "Mantén el puño para pausar"
    assert pause_hold.hold_progress == 0.4
    assert pause_hold.hold_tone == "warning"

    resume_hold = gesture_display(
        snap(
            paused=True,
            gesture=Gesture.PAUSED,
            hold_action=HoldAction.RESUME,
            hold_progress=0.75,
        )
    )
    assert resume_hold.hold_text == "Mantén la palma para reanudar"
    assert resume_hold.hold_progress == 0.75
    assert resume_hold.hold_tone == "resume"

    idle = gesture_display(snap())
    assert idle.title == "En espera"
    assert idle.hold_text is None


# ------------------------------------------------------------------- overlay
def test_render_preview_shape_and_overlay_changes_pixels() -> None:
    frame = np.full((360, 640, 3), 40, dtype=np.uint8)
    plain = render_preview(frame, width=320, height=180)
    assert plain.shape == (180, 320, 3)
    assert plain.dtype == np.uint8
    assert plain[90, 160, 0] == 40

    hand = SyntheticHand(pose="point").observation()
    drawn = render_preview(
        frame,
        hand,
        active_region=(0.18, 0.14, 0.82, 0.78),
        pointer_norm=(0.5, 0.5),
        width=320,
        height=180,
    )
    assert drawn.shape == (180, 320, 3)
    assert np.count_nonzero(drawn != plain) > 100


def test_render_preview_marks_middle_finger_and_scissor_states() -> None:
    frame = np.full((360, 640, 3), 40, dtype=np.uint8)
    hand = SyntheticHand(pose="two", scissor_ratio=0.40)
    observation = hand.observation()
    plain = render_preview(frame, observation, width=320, height=180)
    for phase, two_fingers in (
        ("idle", False),
        ("idle", True),
        ("open", True),
        ("closing", True),
        ("wait_open", True),
        ("clicked", True),
    ):
        guide = ScissorGuide(phase=phase, two_fingers=two_fingers, middle_raised=True)
        drawn = render_preview(
            frame,
            observation,
            width=320,
            height=180,
            scissor=guide,
        )
        assert drawn.shape == (180, 320, 3)
        # La guía añade la marca del dedo medio, el enlace y la etiqueta.
        assert np.count_nonzero(drawn != plain) > 60

    # Sin el dedo medio levantado no se dibuja la guía de tijera.
    no_middle = render_preview(
        frame,
        SyntheticHand(pose="point").observation(),
        width=320,
        height=180,
        scissor=ScissorGuide(phase="idle", two_fingers=False, middle_raised=False),
    )
    point_plain = render_preview(
        frame,
        SyntheticHand(pose="point").observation(),
        width=320,
        height=180,
    )
    assert np.array_equal(no_middle, point_plain)


def test_render_preview_handles_empty_observation_gracefully() -> None:
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    out = render_preview(frame, None, active_region=None, pointer_norm=None, width=80, height=45)
    assert out.shape == (45, 80, 3)
