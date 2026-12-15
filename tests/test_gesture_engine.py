from __future__ import annotations

import pytest

from aeropointer.core.gesture_engine import GestureEngine, GestureSettings
from aeropointer.core.types import (
    Button,
    ButtonDown,
    ButtonUp,
    Click,
    Gesture,
    HandObservation,
    HoldAction,
    MoveTo,
    Scroll,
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
    assert result.commands == (ButtonDown(Button.LEFT),)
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
    # Mantener el puño acaba pausando, nunca hace clic derecho.
    result = engine.process(obs(fist), 0.90)
    assert result.gesture is Gesture.PAUSED
    assert result.paused is True


def test_slow_two_finger_tap_does_not_click() -> None:
    engine = GestureEngine()
    two = SyntheticHand(pose="two")
    fist = SyntheticHand(pose="fist")
    engine.process(obs(two), 0.0)
    engine.process(obs(two), 0.10)
    engine.process(obs(fist), 0.15)
    # El cierre dura más que right_tap_down_max_ms (280 ms).
    engine.process(obs(fist), 0.50)
    for t in (0.55, 0.60, 0.65):
        result = engine.process(obs(two), t)
        assert not any(isinstance(c, Click) for c in result.commands)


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
    engine = GestureEngine()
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


def test_palm_does_not_pause_while_active_and_fist_streak_resets() -> None:
    engine = GestureEngine()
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
