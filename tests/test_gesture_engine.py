from __future__ import annotations

import pytest

from aeropointer.core.gesture_engine import (
    ActionBindings,
    GestureEngine,
    GestureRouter,
    GestureSettings,
    HandRole,
    TwoHandGestureEngine,
    rebind_actions,
    route_observations,
)
from aeropointer.core.types import (
    Button,
    ButtonDown,
    ButtonUp,
    Click,
    DragMode,
    Gesture,
    HandMode,
    HandObservation,
    HandSide,
    HoldAction,
    MoveTo,
    Scroll,
    Trigger,
)
from tests.conftest import SyntheticHand


def obs(hand: SyntheticHand) -> HandObservation:
    return hand.observation()


def test_no_hand_reports_no_hand() -> None:
    engine = GestureEngine()
    result = engine.process(None, 0.0)
    assert result.gesture is Gesture.NO_HAND
    assert result.hand_present is False
    assert result.commands == ()


def test_pointing_moves_to_index_tip() -> None:
    engine = GestureEngine()
    hand = SyntheticHand(pose="point")
    result = engine.process(obs(hand), 0.0)
    assert result.gesture is Gesture.MOVE
    assert result.hand_present is True
    assert result.commands == (MoveTo(*hand.index_tip),)


def test_pinch_click_lifecycle_with_debounce_and_hysteresis() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    pinched = point.with_pinch(0.1)

    engine.process(obs(point), 0.0)
    result = engine.process(obs(pinched), 0.10)
    assert result.commands == ()  # aún en espera de estabilización
    assert engine.process(obs(pinched), 0.12).commands == ()
    result = engine.process(obs(pinched), 0.15)
    assert ButtonDown(Button.LEFT) in result.commands
    assert all(isinstance(c, MoveTo) for c in result.commands if c != ButtonDown(Button.LEFT))
    assert result.gesture is Gesture.LEFT_CLICK

    # Mantener pulsado no repite el botón.
    assert engine.process(obs(pinched), 0.20).commands == ()
    # Histéresis: 0.35 está por encima de enter (0.28) pero por debajo de exit (0.42).
    assert engine.process(obs(point.with_pinch(0.35)), 0.22).commands == ()
    result = engine.process(obs(point.with_pinch(0.8)), 0.25)
    assert result.commands == (ButtonUp(Button.LEFT),)
    assert result.gesture is Gesture.NEUTRAL


def test_brief_pinch_is_ignored_as_noise() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    engine.process(obs(point), 0.0)
    assert engine.process(obs(point.with_pinch(0.1)), 0.10).commands == ()
    result = engine.process(obs(point.with_pinch(0.8)), 0.12)  # 20 ms < 45 ms
    assert result.commands == ()
    # El cooldown tras el contacto fallido evita re-disparar de inmediato.
    result = engine.process(obs(point.with_pinch(0.1)), 0.14)
    assert not any(isinstance(c, (ButtonDown, ButtonUp, Click)) for c in result.commands)
    # Pasado el cooldown, una pinza estable sí funciona.
    engine.process(obs(point.with_pinch(0.1)), 0.20)
    result = engine.process(obs(point.with_pinch(0.1)), 0.25)
    assert result.commands == (ButtonDown(Button.LEFT),)


def test_double_pinch_produces_two_clicks() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    pinched = point.with_pinch(0.1)
    down = point.with_pinch(0.8)
    commands = []
    engine.process(obs(point), 0.0)
    for t0 in (0.10, 0.36):
        commands.extend(engine.process(obs(pinched), t0).commands)
        commands.extend(engine.process(obs(pinched), t0 + 0.05).commands)
        commands.extend(engine.process(obs(down), t0 + 0.15).commands)
    assert commands == [
        ButtonDown(Button.LEFT),
        ButtonUp(Button.LEFT),
        ButtonDown(Button.LEFT),
        ButtonUp(Button.LEFT),
    ]


def test_pinch_freezes_pointer_until_drag_threshold() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    engine.process(obs(point), 0.0)
    pinched = point.with_pinch(0.1)
    engine.process(obs(pinched), 0.10)
    result = engine.process(obs(pinched), 0.15)
    assert result.commands == (ButtonDown(Button.LEFT),)

    # Movimiento pequeño: el puntero sigue congelado.
    small = pinched.moved(dx=0.005)
    result = engine.process(obs(small), 0.20)
    assert result.commands == ()
    assert result.gesture is Gesture.LEFT_CLICK

    # Al superar el umbral comienza el arrastre y sigue a la punta del índice.
    far = pinched.moved(dx=0.025)
    result = engine.process(obs(far), 0.25)
    assert result.gesture is Gesture.DRAG
    assert result.dragging is True
    assert result.commands == (MoveTo(*far.index_tip),)

    further = pinched.moved(dx=0.04, dy=-0.02)
    result = engine.process(obs(further), 0.30)
    assert result.gesture is Gesture.DRAG
    assert result.commands == (MoveTo(*further.index_tip),)

    result = engine.process(obs(point.with_pinch(0.8)), 0.35)
    assert result.commands == (ButtonUp(Button.LEFT),)
    assert result.dragging is False


def test_pinch_already_closed_on_acquisition_is_suppressed() -> None:
    engine = GestureEngine()
    pinched = SyntheticHand(pose="point").with_pinch(0.1)
    for i in range(20):
        result = engine.process(obs(pinched), i * 0.03)
        assert not any(isinstance(c, (ButtonDown, ButtonUp, Click)) for c in result.commands)

    # Hay que abrir la pinza una vez para poder hacer clic después.
    engine.process(obs(pinched.with_pinch(0.8)), 0.65)
    engine.process(obs(pinched), 0.70)
    result = engine.process(obs(pinched), 0.76)
    assert result.commands == (ButtonDown(Button.LEFT),)


def test_hand_loss_during_pinch_releases_button() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    pinched = point.with_pinch(0.1)
    engine.process(obs(point), 0.0)
    engine.process(obs(pinched), 0.1)
    assert engine.process(obs(pinched), 0.15).commands == (ButtonDown(Button.LEFT),)

    result = engine.process(None, 0.20)
    assert result.commands == (ButtonUp(Button.LEFT),)
    assert result.gesture is Gesture.NO_HAND
    assert engine.process(None, 0.25).commands == ()


def test_reacquiring_while_pinching_does_not_click() -> None:
    engine = GestureEngine()
    pinched = SyntheticHand(pose="pinch", pinch_ratio=0.1)
    engine.process(None, 0.0)
    for i in range(30):
        result = engine.process(obs(pinched), 0.1 + i * 0.03)
        assert result.commands == ()

    open_hand = SyntheticHand(pose="point").with_pinch(0.8)
    engine.process(obs(open_hand), 1.1)
    engine.process(obs(pinched), 1.15)
    result = engine.process(obs(pinched), 1.20)
    assert result.commands == (ButtonDown(Button.LEFT),)


def test_two_finger_tap_emits_right_click() -> None:
    engine = GestureEngine()
    two = SyntheticHand(pose="two")
    fist = SyntheticHand(pose="fist")
    point = SyntheticHand(pose="point")

    engine.process(obs(point), 0.0)
    engine.process(obs(two), 0.05)
    assert engine.process(obs(two), 0.15).commands == ()  # pose sostenida
    assert engine.process(obs(fist), 0.20).commands == ()  # dedos hacia abajo
    result = engine.process(obs(two), 0.26)
    assert result.commands == (Click(Button.RIGHT),)
    assert result.gesture is Gesture.RIGHT_CLICK
    # En cooldown no se repite el clic.
    assert engine.process(obs(two), 0.30).commands == ()
    assert engine.process(obs(two), 0.36).commands == ()


def test_two_finger_tap_requires_complete_down_up() -> None:
    engine = GestureEngine()
    two = SyntheticHand(pose="two")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(two), 0.0)
    engine.process(obs(two), 0.1)
    engine.process(obs(fist), 0.15)
    for i in range(10):
        result = engine.process(obs(fist), 0.20 + i * 0.03)
        assert not any(isinstance(c, Click) for c in result.commands)
    # Mantener el puño nunca hace clic derecho; con la pausa por gestos
    # desactivada (por defecto) tampoco pausa.
    result = engine.process(obs(fist), 0.90)
    assert result.paused is False
    assert result.gesture is Gesture.NEUTRAL
    assert not any(isinstance(c, Click) for c in result.commands)


def test_slow_two_finger_tap_does_not_click() -> None:
    engine = GestureEngine()
    two = SyntheticHand(pose="two")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(two), 0.0)
    engine.process(obs(two), 0.10)
    engine.process(obs(fist), 0.15)
    # El cierre dura más que right_tap_down_max_ms (400 ms).
    engine.process(obs(fist), 0.58)
    for t in (0.60, 0.65, 0.70):
        result = engine.process(obs(two), t)
        assert not any(isinstance(c, Click) for c in result.commands)


def test_two_finger_tap_tolerates_slow_cameras() -> None:
    # A ~10 FPS un cierre de tres fotogramas dura ~300 ms y debe funcionar.
    engine = GestureEngine()
    two = SyntheticHand(pose="two")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(two), 0.0)
    engine.process(obs(two), 0.10)
    for t in (0.20, 0.30, 0.40):
        assert engine.process(obs(fist), t).commands == ()
    result = engine.process(obs(two), 0.50)
    assert result.commands == (Click(Button.RIGHT),)
    assert result.gesture is Gesture.RIGHT_CLICK


def test_three_fingers_scroll_in_both_directions() -> None:
    engine = GestureEngine()
    base = SyntheticHand(pose="three")
    result = engine.process(obs(base), 0.0)
    assert result.gesture is Gesture.SCROLL
    assert result.commands == ()

    result = engine.process(obs(base.moved(dy=-0.05)), 0.033)
    assert result.commands == ()  # acumula 0.9 notches
    result = engine.process(obs(base.moved(dy=-0.10)), 0.066)
    assert result.commands == (Scroll(0, 1),)
    assert result.scroll_direction == 1

    result = engine.process(obs(base), 0.100)
    assert result.commands == (Scroll(0, -1),)
    assert result.scroll_direction == -1


def test_scroll_accumulates_fractional_movements() -> None:
    engine = GestureEngine()
    base = SyntheticHand(pose="three")
    engine.process(obs(base), 0.0)
    commands = []
    for i in range(1, 13):
        result = engine.process(obs(base.moved(dy=-0.01 * i)), i * 0.03)
        commands.extend(result.commands)
    total = sum(c.dy for c in commands if isinstance(c, Scroll))
    expected = int(0.12 * 18.0)
    assert total == expected


def test_fist_hold_pauses_and_palm_hold_resumes() -> None:
    engine = GestureEngine(GestureSettings(pause_with_gestures=True))
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")
    palm = SyntheticHand(pose="palm")

    engine.process(obs(point), 0.0)
    result = engine.process(obs(fist), 0.10)
    assert result.gesture is Gesture.NEUTRAL
    assert result.hold_action is HoldAction.PAUSE
    assert result.hold_progress == pytest.approx(0.0, abs=1e-6)

    result = engine.process(obs(fist), 0.40)
    assert result.hold_progress == pytest.approx(0.5, abs=1e-6)
    assert result.paused is False

    result = engine.process(obs(fist), 0.75)
    assert result.gesture is Gesture.PAUSED
    assert result.paused is True
    assert result.hold_action is None

    # En pausa se ignora cualquier gesto excepto la palma mantenida.
    assert engine.process(obs(point), 0.80).gesture is Gesture.PAUSED
    assert engine.process(obs(palm), 0.90).gesture is Gesture.PAUSED
    result = engine.process(obs(palm), 1.30)
    assert result.paused is True
    assert result.hold_action is HoldAction.RESUME
    assert result.hold_progress == pytest.approx((1.30 - 0.90) / 0.6, abs=1e-6)

    result = engine.process(obs(palm), 1.51)
    assert result.paused is False
    assert result.gesture is Gesture.NEUTRAL

    result = engine.process(obs(point), 1.55)
    assert result.gesture is Gesture.MOVE


def test_pause_gestures_are_disabled_by_default() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")
    palm = SyntheticHand(pose="palm")
    engine.process(obs(point), 0.0)
    # El puño mantenido no pausa ni muestra barra de progreso.
    for t in (0.10, 0.40, 0.75, 1.20):
        result = engine.process(obs(fist), t)
        assert result.paused is False
        assert result.hold_action is None
        assert result.gesture is not Gesture.PAUSED
    # La pausa manual no se reanuda con la palma mantenida.
    engine.force_pause(1.30)
    for t in (1.40, 1.75, 2.10):
        result = engine.process(obs(palm), t)
        assert result.paused is True
        assert result.hold_action is None
        assert result.gesture is Gesture.PAUSED
    engine.force_resume(2.20)
    assert engine.process(obs(point), 2.30).gesture is Gesture.MOVE


def test_palm_does_not_pause_while_active_and_fist_streak_resets() -> None:
    engine = GestureEngine(GestureSettings(pause_with_gestures=True))
    palm = SyntheticHand(pose="palm")
    fist = SyntheticHand(pose="fist")
    point = SyntheticHand(pose="point")
    assert engine.process(obs(palm), 0.0).paused is False
    engine.process(obs(fist), 0.1)
    engine.process(obs(fist), 0.5)
    engine.process(obs(point), 0.6)  # interrumpe el puño
    result = engine.process(obs(fist), 0.65)
    assert result.hold_progress == pytest.approx(0.0, abs=1e-6)
    result = engine.process(obs(fist), 1.30)  # 650 ms desde 0.65
    assert result.paused is True


def test_paused_buttons_are_released_and_force_resume_suppresses_active_pinch() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    pinched = point.with_pinch(0.1)
    engine.process(obs(point), 0.0)
    engine.process(obs(pinched), 0.10)
    assert engine.process(obs(pinched), 0.15).commands == (ButtonDown(Button.LEFT),)

    commands = engine.force_pause(0.20)
    assert commands == (ButtonUp(Button.LEFT),)
    result = engine.process(obs(pinched), 0.25)
    assert result.paused is True
    assert result.commands == ()

    engine.force_resume(0.30)
    # La mano sigue en pinza: no debe volver a pulsar hasta abrirla.
    for t in (0.35, 0.40, 0.45):
        result = engine.process(obs(pinched), t)
        assert not any(isinstance(c, ButtonDown) for c in result.commands)

    engine.process(obs(point.with_pinch(0.8)), 0.50)
    engine.process(obs(pinched), 0.55)
    result = engine.process(obs(pinched), 0.61)
    assert result.commands == (ButtonDown(Button.LEFT),)


def test_force_resume_and_pause_are_idempotent() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    engine.process(obs(point), 0.0)
    assert engine.force_pause(0.1) == ()
    assert engine.force_pause(0.2) == ()
    engine.force_resume(0.3)
    engine.force_resume(0.35)
    assert engine.process(obs(point), 0.4).gesture is Gesture.MOVE


def test_two_fingers_are_a_clutch_not_a_movement() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    two = SyntheticHand(pose="two")
    engine.process(obs(point), 0.0)
    for t in (0.05, 0.10, 0.15):
        result = engine.process(obs(two), t)
        assert result.commands == ()
        assert result.gesture is Gesture.NEUTRAL


def test_starting_and_ending_scroll_is_clean() -> None:
    engine = GestureEngine()
    three = SyntheticHand(pose="three")
    point = SyntheticHand(pose="point")
    engine.process(obs(three), 0.0)
    engine.process(obs(three.moved(dy=-0.1)), 0.05)
    result = engine.process(obs(point), 0.10)
    assert result.gesture is Gesture.MOVE
    assert result.scroll_direction == 0


def test_settings_are_sanitized() -> None:
    settings = GestureSettings(
        pinch_enter=0.9,
        pinch_exit=0.1,
        pinch_debounce_ms=-5,
        pause_hold_ms=10,
        scroll_gain=1000.0,
    ).sanitized()
    assert settings.pinch_enter == 0.60
    assert settings.pinch_exit == pytest.approx(0.63)
    assert settings.pinch_debounce_ms == 10
    assert settings.pause_hold_ms == 200
    assert settings.pause_with_gestures is False
    assert settings.scroll_gain == 60.0


def test_set_settings_updates_thresholds() -> None:
    engine = GestureEngine()
    engine.set_settings(GestureSettings(pinch_enter=0.05, pinch_exit=0.10, pinch_debounce_ms=10))
    point = SyntheticHand(pose="point")
    pinched = point.with_pinch(0.12)
    engine.process(obs(point), 0.0)
    engine.process(obs(pinched), 0.1)
    # Con exit=0.10, 0.12 ya no se considera pinza: nunca se pulsa el botón.
    result = engine.process(obs(pinched), 0.2)
    assert not any(isinstance(c, (ButtonDown, ButtonUp, Click)) for c in result.commands)
    assert engine.settings.pinch_enter == 0.05


# ---------------------------------------------------------------- enlaces de acciones
def test_action_bindings_sanitized_rules() -> None:
    defaults = ActionBindings().sanitized()
    assert defaults.left_click is Trigger.PINCH
    assert defaults.right_click is Trigger.TWO_FINGER_TAP
    assert defaults.drag is DragMode.PINCH

    # Clic izquierdo con pinza: arrastrar siempre con pinza.
    forced = ActionBindings(
        left_click=Trigger.PINCH,
        right_click=Trigger.VERTICAL_TAP,
        drag=DragMode.NONE,
    ).sanitized()
    assert forced.drag is DragMode.PINCH

    # Clic izquierdo con toque: arrastrar con pinza no es válido.
    tap = ActionBindings(
        left_click=Trigger.VERTICAL_TAP,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.PINCH,
    ).sanitized()
    assert tap.drag is DragMode.INDEX_HOLD

    # Triggers duplicados se separan.
    dup = ActionBindings(
        left_click=Trigger.INDEX_TAP,
        right_click=Trigger.INDEX_TAP,
        drag=DragMode.NONE,
    ).sanitized()
    assert dup.left_click is Trigger.INDEX_TAP
    assert dup.right_click is Trigger.TWO_FINGER_TAP
    dup_two = ActionBindings(
        left_click=Trigger.TWO_FINGER_TAP,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.NONE,
    ).sanitized()
    assert dup_two.right_click is Trigger.PINCH


def test_rebind_actions_swaps_conflicting_triggers() -> None:
    current = ActionBindings()  # izquierdo pinza, derecho dos dedos, arrastre pinza
    # El izquierdo pasa a dos dedos: el derecho recibe la pinza anterior.
    changed = rebind_actions(current, left_click=Trigger.TWO_FINGER_TAP)
    assert changed.left_click is Trigger.TWO_FINGER_TAP
    assert changed.right_click is Trigger.PINCH
    assert changed.drag is DragMode.INDEX_HOLD

    # El derecho cambia al disparador que tenía el izquierdo: se intercambian.
    current2 = ActionBindings(
        left_click=Trigger.VERTICAL_TAP,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.INDEX_HOLD,
    )
    changed2 = rebind_actions(current2, right_click=Trigger.VERTICAL_TAP)
    assert changed2.left_click is Trigger.TWO_FINGER_TAP
    assert changed2.right_click is Trigger.VERTICAL_TAP
    assert changed2.drag is DragMode.INDEX_HOLD

    # Cambiar el arrastre no toca los clics.
    changed3 = rebind_actions(current2, drag=DragMode.NONE)
    assert changed3.left_click is Trigger.VERTICAL_TAP
    assert changed3.right_click is Trigger.TWO_FINGER_TAP
    assert changed3.drag is DragMode.NONE


def test_pinch_can_be_bound_to_right_click_and_two_fingers_to_left() -> None:
    actions = ActionBindings(
        left_click=Trigger.TWO_FINGER_TAP,
        right_click=Trigger.PINCH,
        drag=DragMode.NONE,
    )
    engine = GestureEngine(actions=actions)
    point = SyntheticHand(pose="point")
    two = SyntheticHand(pose="two")
    fist = SyntheticHand(pose="fist")

    engine.process(obs(point), 0.0)
    engine.process(obs(two), 0.05)
    engine.process(obs(two), 0.15)
    engine.process(obs(fist), 0.20)
    result = engine.process(obs(two), 0.26)
    assert result.commands == (Click(Button.LEFT),)
    assert result.gesture is Gesture.LEFT_CLICK

    # La pinza ahora hace clic derecho (pulsar y soltar con el botón derecho).
    open_hand = point.with_pinch(0.8)
    pinched = point.with_pinch(0.1)
    engine.process(obs(open_hand), 0.50)
    engine.process(obs(pinched), 0.55)
    result = engine.process(obs(pinched), 0.60)
    assert result.commands == (ButtonDown(Button.RIGHT),)
    assert result.gesture is Gesture.RIGHT_CLICK
    result = engine.process(obs(open_hand), 0.65)
    assert result.commands == (ButtonUp(Button.RIGHT),)


def test_set_actions_cancels_current_gesture_and_suppresses_open_pinch() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    pinched = point.with_pinch(0.1)
    engine.process(obs(point), 0.0)
    engine.process(obs(pinched), 0.10)
    assert engine.process(obs(pinched), 0.15).commands == (ButtonDown(Button.LEFT),)

    new_actions = ActionBindings(
        left_click=Trigger.VERTICAL_TAP,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.NONE,
    )
    engine.set_actions(new_actions)
    assert engine.actions == new_actions.sanitized()

    # La mano sigue en pinza: al reanudar no debe pulsarse nada por sorpresa.
    engine.process(obs(pinched), 0.20)
    result = engine.process(obs(pinched), 0.25)
    assert not any(isinstance(c, (ButtonDown, ButtonUp, Click)) for c in result.commands)

    # Al abrir y volver a pinzar, la pinza ya no está asignada a ninguna acción.
    engine.process(obs(point.with_pinch(0.8)), 0.30)
    engine.process(obs(pinched), 0.35)
    result = engine.process(obs(pinched), 0.45)
    assert not any(isinstance(c, (ButtonDown, ButtonUp, Click)) for c in result.commands)


# ---------------------------------------------------------------- toque vertical
def _vertical_bindings() -> ActionBindings:
    return ActionBindings(
        left_click=Trigger.VERTICAL_TAP,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.NONE,
    )


def test_vertical_tap_clicks_at_anchor_without_moving_cursor() -> None:
    engine = GestureEngine(actions=_vertical_bindings())
    point = SyntheticHand(pose="point")
    down = point.moved(dy=0.07)

    engine.process(obs(point), 0.0)
    assert engine.process(obs(point), 0.05).gesture is Gesture.MOVE
    result = engine.process(obs(down), 0.10)
    assert result.commands == ()  # el puntero se congela durante la bajada
    assert result.gesture is Gesture.MOVE
    assert engine.process(obs(down), 0.14).commands == ()

    result = engine.process(obs(point), 0.18)
    assert result.commands == (MoveTo(*point.index_tip), Click(Button.LEFT))
    assert result.gesture is Gesture.LEFT_CLICK

    # Doble toque = doble clic (tras el tiempo de enfriamiento).
    engine.process(obs(point), 0.40)
    engine.process(obs(down), 0.42)
    result = engine.process(obs(point), 0.48)
    assert result.commands == (MoveTo(*point.index_tip), Click(Button.LEFT))


def test_vertical_tap_is_ignored_when_not_bound() -> None:
    engine = GestureEngine()
    point = SyntheticHand(pose="point")
    down = point.moved(dy=0.09)
    engine.process(obs(point), 0.0)
    engine.process(obs(point), 0.05)
    for t in (0.10, 0.14, 0.18):
        result = engine.process(obs(down), t)
        assert not any(isinstance(c, Click) for c in result.commands)
    result = engine.process(obs(point), 0.22)
    assert not any(isinstance(c, Click) for c in result.commands)
    assert result.gesture is Gesture.MOVE


def test_slow_downward_movement_is_not_a_vertical_tap() -> None:
    engine = GestureEngine(actions=_vertical_bindings())
    point = SyntheticHand(pose="point")
    engine.process(obs(point), 0.0)
    for i in range(1, 45):
        t = i * 0.025
        result = engine.process(obs(point.moved(dy=min(i * 0.01, 0.30))), t)
        assert not any(isinstance(c, Click) for c in result.commands)


def test_small_dip_does_not_trigger_vertical_tap() -> None:
    engine = GestureEngine(actions=_vertical_bindings())
    point = SyntheticHand(pose="point")
    dip = point.moved(dy=0.02)
    engine.process(obs(point), 0.0)
    engine.process(obs(point), 0.05)
    engine.process(obs(dip), 0.10)
    result = engine.process(obs(point), 0.14)
    assert not any(isinstance(c, Click) for c in result.commands)


def test_vertical_tap_can_be_bound_to_right_click() -> None:
    actions = ActionBindings(
        left_click=Trigger.PINCH,
        right_click=Trigger.VERTICAL_TAP,
        drag=DragMode.PINCH,
    )
    engine = GestureEngine(actions=actions)
    point = SyntheticHand(pose="point")
    down = point.moved(dy=0.07)
    engine.process(obs(point), 0.0)
    engine.process(obs(point), 0.05)
    engine.process(obs(down), 0.10)
    result = engine.process(obs(point), 0.16)
    assert result.commands == (MoveTo(*point.index_tip), Click(Button.RIGHT))
    assert result.gesture is Gesture.RIGHT_CLICK


def test_vertical_tap_accepts_a_pause_at_the_bottom() -> None:
    engine = GestureEngine(actions=_vertical_bindings())
    point = SyntheticHand(pose="point")
    down = point.moved(dy=0.06)
    engine.process(obs(point), 0.0)
    engine.process(obs(point), 0.05)
    engine.process(obs(down), 0.10)
    # El dedo se queda abajo un instante antes de volver: sigue siendo un toque.
    assert engine.process(obs(down), 0.25).commands == ()
    assert engine.process(obs(down), 0.35).commands == ()
    result = engine.process(obs(point), 0.42)
    assert result.commands == (MoveTo(*point.index_tip), Click(Button.LEFT))
    assert result.gesture is Gesture.LEFT_CLICK


def test_sustained_downward_movement_resumes_pointer_quickly() -> None:
    engine = GestureEngine(actions=_vertical_bindings())
    point = SyntheticHand(pose="point")
    engine.process(obs(point), 0.0)
    engine.process(obs(point), 0.05)

    frozen_at: float | None = None
    resumed_at: float | None = None
    for i in range(1, 40):
        t = 0.05 + i * 0.025
        hand = point.moved(dy=i * 0.01)
        result = engine.process(obs(hand), t)
        assert not any(isinstance(c, Click) for c in result.commands)
        moved = any(isinstance(c, MoveTo) for c in result.commands)
        if frozen_at is None and not moved and i >= 4:
            frozen_at = t
        if frozen_at is not None and resumed_at is None and moved:
            resumed_at = t
    assert frozen_at is not None
    assert resumed_at is not None
    assert resumed_at - frozen_at <= 0.4


# ------------------------------------------------------------------ tijera
def _scissor_bindings() -> ActionBindings:
    return ActionBindings(
        left_click=Trigger.SCISSOR,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.NONE,
    )


def test_scissor_decisive_close_clicks_immediately_and_double_clicks() -> None:
    engine = GestureEngine(actions=_scissor_bindings())
    open_hand = SyntheticHand(pose="two", scissor_ratio=0.40)
    closed_hand = SyntheticHand(pose="two", scissor_ratio=0.12)

    engine.process(obs(open_hand), 0.00)
    assert engine.process(obs(open_hand), 0.05).commands == ()
    assert engine.scissor_phase == "open"
    # Un cierre decidido dispara el clic en el mismo fotograma (cámaras lentas).
    result = engine.process(obs(closed_hand), 0.10)
    assert result.commands == (Click(Button.LEFT),)
    assert result.gesture is Gesture.LEFT_CLICK
    assert engine.scissor_phase == "wait_open"

    # Mantener la tijera cerrada no repite clics.
    for t in (0.20, 0.30, 0.40):
        assert engine.process(obs(closed_hand), t).commands == ()

    # Hay que abrir y volver a cerrar para otro clic (doble clic natural).
    engine.process(obs(open_hand), 0.52)
    assert engine.scissor_phase == "open"
    result = engine.process(obs(closed_hand), 0.62)
    assert result.commands == (Click(Button.LEFT),)
    assert result.gesture is Gesture.LEFT_CLICK


def test_scissor_works_with_moderate_open_and_relative_close() -> None:
    # Un ✌️ moderado (0.26) ya arma la tijera; el cierre absoluto (0.16) hace clic.
    engine = GestureEngine(actions=_scissor_bindings())
    engine.process(obs(SyntheticHand(pose="two", scissor_ratio=0.26)), 0.0)
    result = engine.process(obs(SyntheticHand(pose="two", scissor_ratio=0.16)), 0.1)
    assert result.commands == (Click(Button.LEFT),)

    # Con una apertura muy amplia (0.55) basta con cerrar hasta ~0.26.
    engine = GestureEngine(actions=_scissor_bindings())
    engine.process(obs(SyntheticHand(pose="two", scissor_ratio=0.55)), 0.0)
    result = engine.process(obs(SyntheticHand(pose="two", scissor_ratio=0.25)), 0.1)
    assert result.commands == (Click(Button.LEFT),)


def test_scissor_borderline_crossing_uses_debounce() -> None:
    engine = GestureEngine(actions=_scissor_bindings())
    open_hand = SyntheticHand(pose="two", scissor_ratio=0.27)
    borderline = SyntheticHand(pose="two", scissor_ratio=0.195)
    engine.process(obs(open_hand), 0.00)
    # Cruce justo en el umbral: espera el antirrebote (30 ms).
    assert engine.process(obs(borderline), 0.10).commands == ()
    assert engine.scissor_phase == "closing"
    assert engine.process(obs(borderline), 0.11).commands == ()  # 10 ms < 30 ms
    # Se vuelve a abrir antes del antirrebote: no hay clic.
    assert engine.process(obs(open_hand), 0.12).commands == ()
    assert engine.scissor_phase == "open"
    # Un cierre mantenido posterior sí hace clic.
    assert engine.process(obs(borderline), 0.20).commands == ()
    result = engine.process(obs(borderline), 0.24)  # 40 ms >= 30 ms
    assert result.commands == (Click(Button.LEFT),)


def test_scissor_requires_an_open_pose_on_entry() -> None:
    engine = GestureEngine(actions=_scissor_bindings())
    open_hand = SyntheticHand(pose="two", scissor_ratio=0.32)
    closed_hand = SyntheticHand(pose="two", scissor_ratio=0.12)
    # Entrar en cuadro con la tijera ya cerrada nunca hace clic.
    for i in range(12):
        result = engine.process(obs(closed_hand), i * 0.05)
        assert not any(isinstance(c, Click) for c in result.commands)
    assert engine.scissor_phase == "idle"
    # Tras abrirla y volver a cerrarla, funciona.
    engine.process(obs(open_hand), 0.60)
    assert engine.scissor_phase == "open"
    result = engine.process(obs(closed_hand), 0.70)
    assert result.commands == (Click(Button.LEFT),)


def test_scissor_ignored_when_not_bound() -> None:
    engine = GestureEngine()
    open_hand = SyntheticHand(pose="two", scissor_ratio=0.32)
    closed_hand = SyntheticHand(pose="two", scissor_ratio=0.12)
    engine.process(obs(open_hand), 0.0)
    for t in (0.05, 0.10, 0.15, 0.20):
        result = engine.process(obs(closed_hand), t)
        assert not any(isinstance(c, Click) for c in result.commands)


def test_scissor_can_be_bound_to_right_click() -> None:
    actions = ActionBindings(
        left_click=Trigger.PINCH,
        right_click=Trigger.SCISSOR,
        drag=DragMode.PINCH,
    )
    engine = GestureEngine(actions=actions)
    engine.process(obs(SyntheticHand(pose="two", scissor_ratio=0.32)), 0.0)
    result = engine.process(obs(SyntheticHand(pose="two", scissor_ratio=0.12)), 0.10)
    assert result.commands == (Click(Button.RIGHT),)
    assert result.gesture is Gesture.RIGHT_CLICK


def test_scissor_works_with_slightly_curled_fingers() -> None:
    # Al juntar las puntas los dedos se curvan: dejan de ser «extendidos»
    # estrictos, pero la tijera debe seguir reconociéndolos como levantados.
    open_hand = SyntheticHand(pose="two", scissor_ratio=0.45, bend=40)
    closed_hand = SyntheticHand(pose="two", scissor_ratio=0.20, bend=40)
    engine = GestureEngine(actions=_scissor_bindings())
    assert engine.process(obs(open_hand), 0.0).commands == ()
    assert engine.scissor_phase == "open"
    result = engine.process(obs(closed_hand), 0.1)
    assert result.commands == (Click(Button.LEFT),)


def test_scissor_click_suppresses_accidental_two_finger_tap() -> None:
    engine = GestureEngine(actions=_scissor_bindings())
    open_hand = SyntheticHand(pose="two", scissor_ratio=0.32)
    closed_hand = SyntheticHand(pose="two", scissor_ratio=0.12)
    fist = SyntheticHand(pose="fist")

    engine.process(obs(open_hand), 0.00)
    result = engine.process(obs(closed_hand), 0.10)
    assert result.commands == (Click(Button.LEFT),)

    # Relajar los dedos a puño y volver a ✌️ justo después no debe hacer clic derecho.
    engine.process(obs(fist), 0.13)
    assert not any(
        isinstance(c, Click) for c in engine.process(obs(open_hand), 0.17).commands
    )

    # Pasado el enfriamiento, un toque de dos dedos deliberado sí funciona.
    engine.process(obs(open_hand), 0.36)
    engine.process(obs(open_hand), 0.42)
    engine.process(obs(fist), 0.48)
    result = engine.process(obs(open_hand), 0.54)
    assert result.commands == (Click(Button.RIGHT),)


def test_scissor_cancels_on_pause_and_action_change() -> None:
    engine = GestureEngine(actions=_scissor_bindings())
    open_hand = SyntheticHand(pose="two", scissor_ratio=0.40)
    closed_hand = SyntheticHand(pose="two", scissor_ratio=0.12)
    engine.process(obs(open_hand), 0.0)
    engine.force_pause(0.05)
    assert engine.scissor_phase == "idle"
    engine.force_resume(0.10)
    engine.process(obs(open_hand), 0.15)
    assert engine.scissor_phase == "open"
    engine.set_actions(ActionBindings())
    assert engine.scissor_phase == "idle"
    assert engine.process(obs(closed_hand), 0.25).commands == ()


# ---------------------------------------------------------- toque de índice
def _index_tap_bindings() -> ActionBindings:
    return ActionBindings(
        left_click=Trigger.INDEX_TAP,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.NONE,
    )


def test_index_tap_clicks_at_previous_point_and_uses_cooldown() -> None:
    engine = GestureEngine(actions=_index_tap_bindings())
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")

    engine.process(obs(point), 0.0)
    engine.process(obs(point), 0.05)
    result = engine.process(obs(fist), 0.10)
    assert not any(isinstance(c, (ButtonDown, ButtonUp, Click)) for c in result.commands)
    assert result.hold_action is None
    # Mantener plegado un momento corto sigue sin mostrar la barra de pausa.
    short = engine.process(obs(fist), 0.20)
    assert short.hold_action is None

    result = engine.process(obs(point), 0.22)
    assert result.commands == (MoveTo(*point.index_tip), Click(Button.LEFT))
    assert result.gesture is Gesture.LEFT_CLICK

    # Un nuevo pliegue dentro del tiempo de enfriamiento se ignora.
    engine.process(obs(fist), 0.30)
    result = engine.process(obs(point), 0.32)
    assert not any(isinstance(c, Click) for c in result.commands)

    # Pasado el enfriamiento vuelve a funcionar.
    engine.process(obs(point), 0.40)
    engine.process(obs(fist), 0.50)
    result = engine.process(obs(point), 0.62)
    assert result.commands == (MoveTo(*point.index_tip), Click(Button.LEFT))


def test_index_tap_hides_pause_bar_until_tap_window_ends() -> None:
    engine = GestureEngine(
        GestureSettings(pause_with_gestures=True), actions=_index_tap_bindings()
    )
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(point), 0.0)
    engine.process(obs(fist), 0.10)

    early = engine.process(obs(fist), 0.30)  # 200 ms plegado < 320 ms de ventana
    assert early.hold_action is None
    assert early.gesture is Gesture.NEUTRAL

    mid = engine.process(obs(fist), 0.45)  # 350 ms: ya asoma la barra de pausa
    assert mid.hold_action is HoldAction.PAUSE
    assert mid.hold_progress == pytest.approx((0.35 - 0.32) / (0.6 - 0.32), abs=1e-6)
    assert mid.paused is False

    result = engine.process(obs(fist), 0.75)  # 650 ms >= 600 ms
    assert result.gesture is Gesture.PAUSED
    assert result.paused is True


def test_index_hold_does_not_pause_or_click_when_gesture_pause_is_off() -> None:
    engine = GestureEngine(actions=_index_tap_bindings())
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(point), 0.0)
    engine.process(obs(fist), 0.10)
    for t in (0.20, 0.45, 0.75, 1.50):
        result = engine.process(obs(fist), t)
        assert not any(isinstance(c, Click) for c in result.commands)
        assert result.paused is False
        assert result.hold_action is None
        assert result.gesture is Gesture.NEUTRAL


def test_index_hold_pauses_and_does_not_click_on_fold() -> None:
    engine = GestureEngine(
        GestureSettings(pause_with_gestures=True), actions=_index_tap_bindings()
    )
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(point), 0.0)
    engine.process(obs(fist), 0.10)
    for t in (0.20, 0.40, 0.60):
        result = engine.process(obs(fist), t)
        assert not any(isinstance(c, Click) for c in result.commands)
    result = engine.process(obs(fist), 0.75)
    assert result.paused is True
    assert result.gesture is Gesture.PAUSED


def test_index_tap_does_not_fire_on_entry_or_resume() -> None:
    engine = GestureEngine(actions=_index_tap_bindings())
    fist = SyntheticHand(pose="fist")
    # La mano entra ya con el índice plegado: nunca debe hacer clic.
    for i in range(10):
        result = engine.process(obs(fist), i * 0.05)
        assert not any(isinstance(c, Click) for c in result.commands)

    # Pausar y reanudar con el dedo plegado tampoco dispara un clic.
    point = SyntheticHand(pose="point")
    engine2 = GestureEngine(actions=_index_tap_bindings())
    engine2.process(obs(point), 0.0)
    engine2.process(obs(point), 0.05)
    engine2.process(obs(fist), 0.10)
    engine2.force_pause(0.15)
    engine2.force_resume(0.20)
    result = engine2.process(obs(fist), 0.25)
    assert not any(isinstance(c, Click) for c in result.commands)
    result = engine2.process(obs(fist), 0.30)
    assert not any(isinstance(c, Click) for c in result.commands)
    # Al volver a apuntar y plegar de nuevo, el toque sí funciona.
    engine2.process(obs(point), 0.35)
    engine2.process(obs(fist), 0.42)
    result = engine2.process(obs(point), 0.56)
    assert result.commands == (MoveTo(*point.index_tip), Click(Button.LEFT))


def test_index_tap_can_be_bound_to_right_click() -> None:
    actions = ActionBindings(
        left_click=Trigger.PINCH,
        right_click=Trigger.INDEX_TAP,
        drag=DragMode.PINCH,
    )
    engine = GestureEngine(actions=actions)
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(point), 0.0)
    engine.process(obs(fist), 0.10)
    result = engine.process(obs(point), 0.22)
    assert result.commands == (MoveTo(*point.index_tip), Click(Button.RIGHT))
    assert result.gesture is Gesture.RIGHT_CLICK


# ---------------------------------------------------- arrastre con índice plegado
def _index_drag_bindings() -> ActionBindings:
    return ActionBindings(
        left_click=Trigger.VERTICAL_TAP,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.INDEX_HOLD,
    )


def test_index_hold_drag_presses_moves_and_releases() -> None:
    engine = GestureEngine(actions=_index_drag_bindings())
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(point), 0.0)
    engine.process(obs(point), 0.02)
    engine.process(obs(fist), 0.05)

    moved_small = fist.moved(dx=0.01)
    result = engine.process(obs(moved_small), 0.08)
    assert not any(isinstance(c, (ButtonDown, Click)) for c in result.commands)

    moved = fist.moved(dx=0.05)
    result = engine.process(obs(moved), 0.12)
    assert result.commands == (MoveTo(*point.index_tip), ButtonDown(Button.LEFT))
    assert result.gesture is Gesture.DRAG
    assert result.dragging is True

    further = fist.moved(dx=0.08)
    result = engine.process(obs(further), 0.16)
    assert result.commands == (MoveTo(point.index_tip[0] + 0.08, point.index_tip[1]),)
    assert result.gesture is Gesture.DRAG

    extend = point.moved(dx=0.08)
    result = engine.process(obs(extend), 0.20)
    assert result.commands == (ButtonUp(Button.LEFT), MoveTo(*extend.index_tip))
    assert result.gesture is Gesture.NEUTRAL
    assert result.dragging is False


def test_index_hold_drag_releases_on_hand_loss_and_pause() -> None:
    engine = GestureEngine(actions=_index_drag_bindings())
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(point), 0.0)
    engine.process(obs(point), 0.02)
    engine.process(obs(fist), 0.05)
    moved = fist.moved(dx=0.06)
    result = engine.process(obs(moved), 0.10)
    assert ButtonDown(Button.LEFT) in result.commands

    result = engine.process(None, 0.14)
    assert result.commands == (ButtonUp(Button.LEFT),)
    assert result.gesture is Gesture.NO_HAND

    # Repetir y pausar con el atajo/emergencia también debe soltar el botón.
    engine.process(obs(point), 0.30)
    engine.process(obs(point), 0.32)
    engine.process(obs(fist), 0.35)
    result = engine.process(obs(moved), 0.40)
    assert ButtonDown(Button.LEFT) in result.commands
    assert engine.force_pause(0.42) == (ButtonUp(Button.LEFT),)


def test_index_fold_without_drag_never_presses_button() -> None:
    engine = GestureEngine(actions=_index_tap_bindings())
    point = SyntheticHand(pose="point")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(point), 0.0)
    engine.process(obs(fist), 0.05)
    result = engine.process(obs(fist.moved(dx=0.10)), 0.10)
    assert not any(isinstance(c, (ButtonDown, Click)) for c in result.commands)


# ------------------------------------------------------------------ dos manos
def test_route_observations_single_and_two_hands() -> None:
    small = SyntheticHand(pose="point", cx=0.30, cy=0.55, handedness=HandSide.LEFT)
    big = SyntheticHand(pose="point", cx=0.72, cy=0.55, scale=1.4, handedness=HandSide.RIGHT)
    pair = (obs(small), obs(big))

    # En modo de una mano se elige la mano de mayor tamaño aparente.
    pointer, action = route_observations(pair, HandMode.SINGLE, HandSide.RIGHT)
    assert pointer == obs(big)
    assert action is None

    # En modo dos manos manda la lateralidad elegida.
    pointer, action = route_observations(pair, HandMode.TWO_HANDS, HandSide.RIGHT)
    assert pointer == obs(big)
    assert action == obs(small)
    pointer, action = route_observations(pair, HandMode.TWO_HANDS, HandSide.LEFT)
    assert pointer == obs(small)
    assert action == obs(big)

    # Si el detector no da lateralidad, se usa la posición (imagen espejada).
    left = SyntheticHand(pose="point", cx=0.25)
    right = SyntheticHand(pose="point", cx=0.75)
    pointer, action = route_observations(
        (obs(left), obs(right)), HandMode.TWO_HANDS, HandSide.RIGHT
    )
    assert pointer == obs(right)
    assert action == obs(left)


def test_pointer_role_only_moves_never_clicks_scrolls_or_pauses() -> None:
    engine = GestureEngine(role=HandRole.POINTER)
    point = SyntheticHand(pose="point")
    result = engine.process(obs(point), 0.0)
    assert result.gesture is Gesture.MOVE
    assert result.commands == (MoveTo(*point.index_tip),)

    pinched = point.with_pinch(0.1)
    for t in (0.05, 0.10, 0.15):
        result = engine.process(obs(pinched), t)
        assert not any(isinstance(c, (ButtonDown, ButtonUp, Click)) for c in result.commands)

    fist = SyntheticHand(pose="fist")
    for t in (0.20, 0.60, 0.90):
        result = engine.process(obs(fist), t)
        assert result.paused is False
        assert result.commands == ()


def test_two_hand_engine_pointer_moves_and_action_hand_clicks_drags_and_releases() -> None:
    engine = TwoHandGestureEngine(pointer_hand=HandSide.RIGHT)
    pointer = SyntheticHand(pose="point", cx=0.70, cy=0.50, handedness=HandSide.RIGHT)
    action = SyntheticHand(pose="point", cx=0.30, cy=0.60, handedness=HandSide.LEFT)

    first = engine.process(obs(pointer), obs(action), 0.0)
    assert first.gesture is Gesture.MOVE
    assert any(isinstance(c, MoveTo) for c in first.commands)
    assert engine.pointer_present is True and engine.action_present is True

    # La pinza de la mano de acciones pulsa el botón donde apunta la otra mano.
    pinched = action.with_pinch(0.1)
    engine.process(obs(pointer), obs(pinched), 0.05)
    result = engine.process(obs(pointer), obs(pinched), 0.10)
    assert ButtonDown(Button.LEFT) in result.commands
    assert all(isinstance(c, MoveTo) for c in result.commands if c != ButtonDown(Button.LEFT))
    assert result.gesture is Gesture.LEFT_CLICK
    assert result.dragging is False

    # Mover solo la mano de acciones no mueve el cursor ni inicia el arrastre:
    # el único MoveTo es el de la mano del puntero, que sigue apuntando.
    moved_action = pinched.moved(dx=0.15)
    result = engine.process(obs(pointer), obs(moved_action), 0.15)
    moves = [c for c in result.commands if isinstance(c, MoveTo)]
    assert all(c.x == pytest.approx(pointer.index_tip[0]) for c in moves)
    assert all(c.y == pytest.approx(pointer.index_tip[1]) for c in moves)
    assert result.dragging is False
    assert result.gesture is Gesture.LEFT_CLICK

    # Mover la mano del puntero con el botón pulsado sí arrastra.
    moved_pointer = pointer.moved(dx=0.08)
    result = engine.process(obs(moved_pointer), obs(pinched), 0.20)
    assert result.gesture is Gesture.DRAG
    assert result.dragging is True
    assert any(isinstance(c, MoveTo) for c in result.commands)

    # Al abrir la pinza se suelta el botón y termina el arrastre.
    result = engine.process(obs(moved_pointer), obs(action), 0.25)
    assert ButtonUp(Button.LEFT) in result.commands
    assert result.dragging is False


def test_two_hand_engine_action_hand_loss_releases_button_and_pointer_keeps_moving() -> None:
    engine = TwoHandGestureEngine()
    pointer = SyntheticHand(pose="point", cx=0.72, handedness=HandSide.RIGHT)
    action = SyntheticHand(pose="point", cx=0.28, handedness=HandSide.LEFT)
    pinched = action.with_pinch(0.1)
    engine.process(obs(pointer), obs(action), 0.0)
    engine.process(obs(pointer), obs(pinched), 0.05)
    result = engine.process(obs(pointer), obs(pinched), 0.10)
    assert ButtonDown(Button.LEFT) in result.commands

    moved = pointer.moved(dx=0.05)
    result = engine.process(obs(moved), None, 0.15)
    assert ButtonUp(Button.LEFT) in result.commands
    assert result.gesture is Gesture.MOVE
    assert result.dragging is False
    assert engine.pointer_present is True and engine.action_present is False


def test_two_hand_engine_pointer_loss_releases_button_held_by_action_hand() -> None:
    engine = TwoHandGestureEngine()
    pointer = SyntheticHand(pose="point", cx=0.72, handedness=HandSide.RIGHT)
    action = SyntheticHand(pose="point", cx=0.28, handedness=HandSide.LEFT)
    pinched = action.with_pinch(0.1)
    engine.process(obs(pointer), obs(action), 0.0)
    engine.process(obs(pointer), obs(pinched), 0.05)
    result = engine.process(obs(pointer), obs(pinched), 0.10)
    assert ButtonDown(Button.LEFT) in result.commands

    # Si la mano del puntero desaparece con el botón pulsado, se suelta.
    result = engine.process(None, obs(pinched), 0.15)
    assert ButtonUp(Button.LEFT) in result.commands
    assert result.dragging is False
    assert engine.pointer_present is False and engine.action_present is True

    # La acción sigue cerrada: al volver el puntero no debe repetir el clic.
    for t in (0.20, 0.26, 0.32):
        result = engine.process(obs(pointer), obs(pinched), t)
        assert not any(isinstance(c, ButtonDown) for c in result.commands)

    # Tampoco se emite un ButtonDown si la pinza se completa sin mano del puntero.
    engine2 = TwoHandGestureEngine()
    engine2.process(None, obs(action), 0.0)
    engine2.process(None, obs(pinched), 0.05)
    result = engine2.process(None, obs(pinched), 0.10)
    assert not any(isinstance(c, (ButtonDown, ButtonUp)) for c in result.commands)
    assert engine2.action_present is True


def test_two_hand_engine_pause_comes_from_action_hand_and_freezes_pointer() -> None:
    engine = TwoHandGestureEngine(GestureSettings(pause_with_gestures=True))
    pointer = SyntheticHand(pose="point", cx=0.72, handedness=HandSide.RIGHT)
    action = SyntheticHand(pose="point", cx=0.28, handedness=HandSide.LEFT)
    engine.process(obs(pointer), obs(action), 0.0)

    # Un puño con la mano del puntero no pausa ni hace clic.
    pointer_fist = SyntheticHand(pose="fist", cx=0.72, handedness=HandSide.RIGHT)
    result = engine.process(obs(pointer_fist), obs(action), 0.70)
    assert result.paused is False

    # El puño mantenido con la mano de acciones sí pausa.
    fist = SyntheticHand(pose="fist", cx=0.28, handedness=HandSide.LEFT)
    engine.process(obs(pointer), obs(fist), 0.75)
    engine.process(obs(pointer), obs(fist), 1.05)
    result = engine.process(obs(pointer.moved(dx=0.08)), obs(fist), 1.40)
    assert result.paused is True
    assert result.gesture is Gesture.PAUSED
    assert result.commands == ()  # el puntero queda congelado durante la pausa


def test_two_hand_engine_does_not_pause_with_gestures_by_default() -> None:
    engine = TwoHandGestureEngine()
    pointer = SyntheticHand(pose="point", cx=0.72, handedness=HandSide.RIGHT)
    action = SyntheticHand(pose="fist", cx=0.28, handedness=HandSide.LEFT)
    engine.process(obs(pointer), obs(action), 0.0)
    for t in (0.30, 0.70, 1.10):
        result = engine.process(obs(pointer), obs(action), t)
        assert result.paused is False
        assert result.hold_action is None
    result = engine.process(obs(pointer.moved(dx=0.05)), obs(action), 1.20)
    assert result.paused is False
    assert result.gesture is Gesture.MOVE
    assert any(isinstance(c, MoveTo) for c in result.commands)


def test_two_hand_engine_scroll_uses_action_hand_without_moving_pointer() -> None:
    engine = TwoHandGestureEngine()
    pointer = SyntheticHand(pose="point", cx=0.72, handedness=HandSide.RIGHT)
    action = SyntheticHand(pose="three", cx=0.28, handedness=HandSide.LEFT)
    engine.process(obs(pointer), obs(action), 0.0)
    result = engine.process(obs(pointer), obs(action.moved(dy=-0.10)), 0.05)
    # El scroll se emite, pero ningún MoveTo de la mano de acciones mueve el cursor.
    assert any(isinstance(c, Scroll) for c in result.commands)
    assert all(
        isinstance(c, (Scroll, MoveTo)) for c in result.commands
    )
    # Solo el MoveTo de la mano del puntero (si apunta) puede estar presente.
    for command in result.commands:
        if isinstance(command, MoveTo):
            assert command.x == pytest.approx(pointer.index_tip[0])
    assert result.scroll_direction == 1


def test_router_switches_mode_releasing_buttons_and_resetting_presence() -> None:
    router = GestureRouter(mode=HandMode.TWO_HANDS, pointer_hand=HandSide.RIGHT)
    left = SyntheticHand(pose="point", cx=0.28, handedness=HandSide.LEFT)
    right = SyntheticHand(pose="point", cx=0.72, handedness=HandSide.RIGHT)
    pinched = left.with_pinch(0.1)

    router.process((obs(left), obs(right)), 0.0)
    router.process((obs(pinched), obs(right)), 0.05)
    result = router.process((obs(pinched), obs(right)), 0.10)
    assert ButtonDown(Button.LEFT) in result.commands

    # Cambiar de modo libera el botón pulsado y fuerza a readquirir la mano.
    commands = router.set_mode(HandMode.SINGLE, HandSide.RIGHT, 0.20)
    assert commands == (ButtonUp(Button.LEFT),)
    assert router.mode is HandMode.SINGLE
    assert router.pointer_hand is HandSide.RIGHT
    assert router.pointer_present is False and router.action_present is False

    # La mano entra todavía con la pinza cerrada: no debe hacer clic al entrar.
    result = router.process((obs(pinched),), 0.25)
    assert not any(isinstance(c, ButtonDown) for c in result.commands)
    assert result.hand_present is True


def test_router_preserves_pause_and_swaps_pointer_hand_in_two_hands() -> None:
    router = GestureRouter(
        GestureSettings(pause_with_gestures=True),
        mode=HandMode.TWO_HANDS,
        pointer_hand=HandSide.RIGHT,
    )
    left = SyntheticHand(pose="point", cx=0.28, handedness=HandSide.LEFT)
    right = SyntheticHand(pose="point", cx=0.72, handedness=HandSide.RIGHT)
    fist = SyntheticHand(pose="fist", cx=0.28, handedness=HandSide.LEFT)

    router.process((obs(right), obs(left)), 0.0)
    router.process((obs(right), obs(fist)), 0.10)
    router.process((obs(right), obs(fist)), 0.40)
    assert router.process((obs(right), obs(fist)), 0.75).paused is True
    assert router.paused is True

    # Cambiar de modo estando en pausa mantiene la pausa en el nuevo motor.
    router.set_mode(HandMode.SINGLE, HandSide.RIGHT, 0.80)
    assert router.paused is True
    result = router.process((obs(right),), 0.85)
    assert result.paused is True
    assert result.gesture is Gesture.PAUSED

    # Reanudar con palma y cambiar la mano del puntero en dos manos.
    palm = SyntheticHand(pose="palm", cx=0.72, handedness=HandSide.RIGHT)
    router.process((obs(palm),), 0.90)
    assert router.process((obs(palm),), 1.55).paused is False
    router.set_mode(HandMode.TWO_HANDS, HandSide.LEFT, 1.60)
    assert router.paused is False
    assert router.pointer_hand is HandSide.LEFT
    router.process((obs(left), obs(right)), 1.65)
    assert router.pointer_present is True and router.action_present is True
    result = router.process((obs(left.moved(dx=-0.02)), obs(right)), 1.70)
    assert result.gesture is Gesture.MOVE
    assert any(
        isinstance(c, MoveTo) and c.x == pytest.approx(left.moved(dx=-0.02).index_tip[0])
        for c in result.commands
    )
