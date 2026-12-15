from __future__ import annotations

import pytest

from aeropointer.core.landmarks import (
    HandFeatures,
    HandGeometry,
)
from tests.conftest import SyntheticHand


def features(hand: SyntheticHand) -> HandFeatures:
    return HandGeometry(hand.observation()).features()


@pytest.mark.parametrize(
    ("pose", "expected"),
    [
        ("point", {"index"}),
        ("palm", {"index", "middle", "ring", "pinky"}),
        ("fist", set()),
        ("two", {"index", "middle"}),
        ("three", {"index", "middle", "ring"}),
    ],
)
def test_finger_extension_matches_pose(pose: str, expected: set[str]) -> None:
    f = features(SyntheticHand(pose=pose))
    actual = {
        name
        for name, extended in (
            ("index", f.index_extended),
            ("middle", f.middle_extended),
            ("ring", f.ring_extended),
            ("pinky", f.pinky_extended),
        )
        if extended
    }
    assert actual == expected


def test_pose_predicates() -> None:
    assert features(SyntheticHand(pose="point")).is_point
    assert features(SyntheticHand(pose="palm")).is_palm
    assert features(SyntheticHand(pose="fist")).is_fist
    assert features(SyntheticHand(pose="two")).is_two_fingers
    assert features(SyntheticHand(pose="three")).is_three_fingers


def test_pinch_ratio_reflects_tip_distance() -> None:
    open_hand = SyntheticHand(pose="point", pinch_ratio=0.9)
    touching = SyntheticHand(pose="point", pinch_ratio=0.1)
    assert features(open_hand).pinch_ratio == pytest.approx(0.9, abs=1e-6)
    assert features(touching).pinch_ratio == pytest.approx(0.1, abs=1e-6)


def test_scissor_ratio_reflects_tip_gap_without_losing_extension() -> None:
    open_hand = features(SyntheticHand(pose="two", scissor_ratio=0.32))
    closed_hand = features(SyntheticHand(pose="two", scissor_ratio=0.10))
    assert open_hand.is_two_fingers is True
    assert closed_hand.is_two_fingers is True
    assert open_hand.scissor_ratio == pytest.approx(0.32, abs=1e-3)
    assert closed_hand.scissor_ratio == pytest.approx(0.10, abs=1e-3)
    assert open_hand.scissor_ratio > closed_hand.scissor_ratio


def test_scissor_pose_accepts_slightly_curled_fingers() -> None:
    soft = features(SyntheticHand(pose="two", scissor_ratio=0.20, bend=40))
    # Al juntar las puntas el índice deja de ser «extendido» estricto, pero
    # ambos dedos siguen levantados y la pose de tijera se reconoce.
    assert soft.index_extended is False
    assert soft.index_raised is True
    assert soft.middle_raised is True
    assert soft.is_two_fingers is False
    assert soft.is_scissor_pose is True

    three = features(SyntheticHand(pose="three"))
    assert three.is_scissor_pose is False
    fist = features(SyntheticHand(pose="fist"))
    assert fist.index_raised is False
    assert fist.middle_raised is False
    assert fist.is_scissor_pose is False


def test_landmarks_are_aspect_corrected() -> None:
    # La misma mano en un fotograma 4:3 no debe cambiar su pinza normalizada.
    wide = features(SyntheticHand(pose="pinch", pinch_ratio=0.2, aspect=16 / 9))
    square = features(SyntheticHand(pose="pinch", pinch_ratio=0.2, aspect=4 / 3))
    assert wide.pinch_ratio == pytest.approx(0.2, abs=1e-6)
    assert square.pinch_ratio == pytest.approx(0.2, abs=1e-6)


def test_observation_requires_21_landmarks() -> None:
    with pytest.raises(ValueError):
        SyntheticHand().observation().__class__(landmarks=())
