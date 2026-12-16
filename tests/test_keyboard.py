from __future__ import annotations

import pytest

from aeropointer.core.keyboard import (
    KeyboardEngine,
    KeyboardLanguage,
    KeyboardLayer,
    KeyboardPosition,
    KeyboardPressMode,
    KeyboardSettings,
    KeyboardSize,
    KeyKind,
    build_layout,
    keyboard_rect_norm,
    with_position_preset,
)
from aeropointer.core.types import HandSide
from tests.conftest import ASPECT, SyntheticHand

REGION = (0.0, 0.0, 1.0, 1.0)
FULL_RECT = (0.0, 0.0, 1.0, 1.0)


def hand_at(
    side: HandSide,
    tip_x: float,
    tip_y: float,
    *,
    pose: str = "point",
    pinch_ratio: float | None = None,
) -> SyntheticHand:
    """Mano sintética cuya punta del índice cae en ``(tip_x, tip_y)``."""
    # Punta local del índice extendido: (-0.085, -0.325) en alturas de fotograma.
    return SyntheticHand(
        pose=pose,
        pinch_ratio=pinch_ratio,
        cx=tip_x + 0.085 / ASPECT,
        cy=tip_y + 0.325,
        handedness=side,
    )


def fist(side: HandSide) -> SyntheticHand:
    return SyntheticHand(pose="fist", cx=0.3 if side is HandSide.LEFT else 0.7, handedness=side)


def process(engine: KeyboardEngine, hands, now: float, *, active_side=HandSide.RIGHT):
    return engine.process(
        tuple(hand.observation() for hand in hands),
        now,
        active_region=REGION,
        keyboard_rect=FULL_RECT,
        active_side=active_side,
    )


# --------------------------------------------------------------------- layouts
def test_layouts_by_language_and_size() -> None:
    compact_es = build_layout(KeyboardLanguage.ES_ES, KeyboardSize.COMPACT, KeyboardLayer.LETTERS, False)
    standard_es = build_layout(KeyboardLanguage.ES_ES, KeyboardSize.STANDARD, KeyboardLayer.LETTERS, False)
    extended_en = build_layout(KeyboardLanguage.EN_US, KeyboardSize.EXTENDED, KeyboardLayer.LETTERS, False)

    assert len(compact_es.all_keys()) < len(standard_es.all_keys()) < len(extended_en.all_keys())
    assert any(key.text == "ñ" for key in compact_es.all_keys())
    assert not any(key.text == "ñ" for key in extended_en.all_keys())
    assert any(key.special == "f1" for key in extended_en.all_keys())
    assert any(key.special in {"left", "up", "down", "right"} for key in extended_en.all_keys())
    assert any(key.kind is KeyKind.SPACE for key in compact_es.all_keys())
    assert any(key.kind is KeyKind.BACKSPACE for key in standard_es.all_keys())

    symbols_es = build_layout(KeyboardLanguage.ES_ES, KeyboardSize.STANDARD, KeyboardLayer.SYMBOLS, False)
    assert any(key.text == "¡" for key in symbols_es.all_keys())

    shifted = build_layout(KeyboardLanguage.ES_ES, KeyboardSize.STANDARD, KeyboardLayer.LETTERS, True)
    a_key = next(key for key in shifted.all_keys() if key.id == "char:a")
    assert a_key.text == "A"
    assert a_key.label == "A"


def test_layout_hit_test_edges() -> None:
    layout = build_layout(KeyboardLanguage.ES_ES, KeyboardSize.STANDARD, KeyboardLayer.LETTERS, False)
    assert layout.hit_test(-0.1, 0.5) is None
    assert layout.hit_test(0.5, 1.1) is None
    first_number = layout.hit_test(0.01, 0.01)
    assert first_number is not None and first_number.text == "1"


def test_keyboard_rect_and_presets_are_clamped() -> None:
    settings = KeyboardSettings(size=KeyboardSize.EXTENDED, scale=1.6, anchor_x=0.9, anchor_y=0.9)
    x, y, w, h = keyboard_rect_norm(settings, 16 / 9, 2.5)
    assert x >= 0.0 and x + w <= 1.0
    assert y >= 0.0 and y + h <= 1.0
    moved = with_position_preset(settings, KeyboardPosition.TOP_LEFT, 16 / 9, 2.5)
    assert moved.position is KeyboardPosition.TOP_LEFT
    assert moved.anchor_x == pytest.approx(0.03)
    assert moved.anchor_y == pytest.approx(0.04)


# --------------------------------------------------------------- gesto de puños
def test_two_fists_for_two_seconds_toggles_keyboard() -> None:
    engine = KeyboardEngine()
    hands = (fist(HandSide.LEFT), fist(HandSide.RIGHT))

    result = process(engine, hands, 0.0)
    assert result.open is False
    assert result.suppress_gestures is True
    assert result.finger_points == ()

    result = process(engine, hands, 1.90)
    assert result.open is False
    assert result.summon_progress == pytest.approx(0.95)

    result = process(engine, hands, 2.00)
    assert result.open is True
    assert result.toggled is True
    assert len(result.finger_points) == 10
    assert {point.finger for point in result.finger_points} == {
        "thumb",
        "index",
        "middle",
        "ring",
        "pinky",
    }

    # Repetir el gesto durante otros 2 s lo cierra y ya no hay puntos.
    process(engine, hands, 2.10)
    result = process(engine, hands, 4.10)
    assert result.open is False
    assert result.toggled is True
    assert result.finger_points == ()


def test_summon_resets_if_a_hand_opens() -> None:
    engine = KeyboardEngine()
    both = (fist(HandSide.LEFT), fist(HandSide.RIGHT))
    process(engine, both, 0.0)
    opened = (SyntheticHand(pose="point", handedness=HandSide.LEFT), both[1])
    result = process(engine, opened, 1.0)
    assert result.summon_progress == 0.0
    result = process(engine, both, 1.50)
    assert result.open is False
    assert result.summon_progress == pytest.approx(0.0)


def test_finger_points_only_appear_when_keyboard_is_open() -> None:
    engine = KeyboardEngine()
    hands = (
        hand_at(HandSide.LEFT, 0.2, 0.5),
        hand_at(HandSide.RIGHT, 0.8, 0.5),
    )
    assert process(engine, hands, 0.0).finger_points == ()
    engine.set_open(True)
    result = process(engine, hands, 0.1)
    assert len(result.finger_points) == 10
    engine.close()
    assert process(engine, hands, 0.2).finger_points == ()


# ------------------------------------------------------------------- escritura
def test_dwell_press_types_once_until_leaving_the_key() -> None:
    engine = KeyboardEngine(KeyboardSettings(dwell_ms=450))
    engine.set_open(True)
    # 'a' está en la fila 3 (índice 2) de 5 y es su primera tecla.
    hands = (hand_at(HandSide.RIGHT, 0.045, 0.5),)

    result = process(engine, hands, 0.0)
    assert result.texts == ()
    assert result.highlighted_key_id == "char:a"

    result = process(engine, hands, 0.44)
    assert result.texts == ()

    result = process(engine, hands, 0.45)
    assert result.texts == ("a",)

    # Seguir sobre la tecla no repite; salir y volver sí.
    assert process(engine, hands, 0.70).texts == ()
    away = (hand_at(HandSide.RIGHT, 0.045, 0.15),)  # fila de números
    process(engine, away, 0.80)
    assert process(engine, hands, 0.90).texts == ()
    assert process(engine, hands, 1.35).texts == ("a",)


def test_shift_is_one_shot_and_layer_toggle_works() -> None:
    engine = KeyboardEngine(KeyboardSettings(dwell_ms=300))
    engine.set_open(True)
    shift_hand = (hand_at(HandSide.RIGHT, 0.075, 0.7),)
    process(engine, shift_hand, 0.0)
    result = process(engine, shift_hand, 0.30)
    assert result.shifted is True
    assert result.texts == ()

    a_hand = (hand_at(HandSide.RIGHT, 0.045, 0.5),)
    process(engine, a_hand, 0.40)
    assert process(engine, a_hand, 0.70).texts == ("A",)
    away = (hand_at(HandSide.RIGHT, 0.045, 0.15),)
    process(engine, away, 0.80)
    process(engine, a_hand, 0.90)
    assert process(engine, a_hand, 1.20).texts == ("a",)

    layer_hand = (hand_at(HandSide.RIGHT, 0.08, 0.9),)
    process(engine, layer_hand, 1.30)
    result = process(engine, layer_hand, 1.60)
    assert result.layer is KeyboardLayer.SYMBOLS
    layout = engine.layout()
    assert any(key.text == "¡" for key in layout.all_keys())


def test_backspace_repeats_while_holding() -> None:
    engine = KeyboardEngine(KeyboardSettings(dwell_ms=300))
    engine.set_open(True)
    hand = (hand_at(HandSide.RIGHT, 0.94, 0.226),)  # ⌫ de la fila de números
    process(engine, hand, 0.0)
    assert process(engine, hand, 0.30).specials == ("backspace",)
    assert process(engine, hand, 0.40).specials == ()
    assert process(engine, hand, 0.50).specials == ("backspace",)


def test_pinch_press_mode_types_on_pinch() -> None:
    engine = KeyboardEngine(
        KeyboardSettings(dwell_ms=450, press_mode=KeyboardPressMode.PINCH)
    )
    engine.set_open(True)
    pinched = (hand_at(HandSide.LEFT, 0.14, 0.5, pinch_ratio=0.1),)  # 's'
    result = process(engine, pinched, 0.0, active_side=HandSide.LEFT)
    assert result.texts == ("s",)
    assert process(engine, pinched, 0.10).texts == ()


def test_single_finger_mode_only_pointer_index_presses() -> None:
    engine = KeyboardEngine(KeyboardSettings(dwell_ms=250))
    engine.set_open(True)

    # El índice de la otra mano y el dedo medio (aunque estén extendidos)
    # muestran su punto, pero no escriben ni resaltan teclas.
    other_index = (hand_at(HandSide.LEFT, 0.045, 0.5, pose="palm"),)
    process(engine, other_index, 0.0, active_side=HandSide.RIGHT)
    result = process(engine, other_index, 0.50, active_side=HandSide.RIGHT)
    assert result.texts == ()
    assert result.highlighted_key_id is None
    assert len(result.finger_points) == 5

    # Con el modo desactivado, índice y medio de ambas manos vuelven a pulsar.
    engine2 = KeyboardEngine(KeyboardSettings(dwell_ms=250, single_finger=False))
    engine2.set_open(True)
    palm = (hand_at(HandSide.LEFT, 0.045, 0.5, pose="palm"),)
    process(engine2, palm, 0.0, active_side=HandSide.RIGHT)
    result = process(engine2, palm, 0.50, active_side=HandSide.RIGHT)
    assert result.texts == ("a", "q")  # índice y dedo medio extendidos


def test_title_bar_voice_and_close_keys_by_dwell() -> None:
    engine = KeyboardEngine(KeyboardSettings(dwell_ms=250))
    engine.set_open(True)

    # Centro de la barra (fuera de los botones): sin tecla.
    title = (hand_at(HandSide.RIGHT, 0.5, 0.07),)
    process(engine, title, 0.0)
    result = process(engine, title, 0.50)
    assert result.texts == ()
    assert result.specials == ()
    assert result.highlighted_key_id is None

    # Mini botón de micrófono: permanencia con el dedo activo lo pulsa.
    mic = (hand_at(HandSide.RIGHT, 0.85, 0.07),)
    process(engine, mic, 0.60)
    result = process(engine, mic, 0.85)
    assert result.specials == ("voice_toggle",)
    assert result.highlighted_key_id == "special:voice"

    # Boton de cierre de la barra: cierra el teclado.
    close = (hand_at(HandSide.RIGHT, 0.97, 0.07),)
    process(engine, close, 0.90)
    result = process(engine, close, 1.15)
    assert result.specials == ("keyboard_close",)


def test_both_fists_suppress_key_presses() -> None:
    engine = KeyboardEngine(KeyboardSettings(dwell_ms=200))
    engine.set_open(True)
    hands = (fist(HandSide.LEFT), fist(HandSide.RIGHT))
    process(engine, hands, 0.0)
    result = process(engine, hands, 1.0)
    assert result.texts == ()
    assert result.suppress_gestures is True
    assert result.open is True  # aún no han pasado los 2 s de cierre
