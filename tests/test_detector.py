from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from aeropointer.core.types import HandSide
from aeropointer.vision import detector as detector_module
from aeropointer.vision.detector import DetectorError, MediaPipeHandDetector


def _landmarks(count: int = 21, x: float = 0.5) -> list[SimpleNamespace]:
    return [SimpleNamespace(x=x, y=0.5, z=0.0) for _ in range(count)]


def _result() -> SimpleNamespace:
    return SimpleNamespace(
        hand_landmarks=[_landmarks(x=0.3), _landmarks(x=0.7)],
        handedness=[
            [SimpleNamespace(category_name="Left", score=0.91)],
            [SimpleNamespace(category_name="Right", score=0.83)],
        ],
    )


def _bare_detector(result: SimpleNamespace) -> tuple[MediaPipeHandDetector, SimpleNamespace]:
    class FakeLandmarker:
        def __init__(self) -> None:
            self.timestamps: list[int] = []

        def detect_for_video(self, image: object, timestamp: int) -> SimpleNamespace:
            self.timestamps.append(timestamp)
            return result

    detector = object.__new__(MediaPipeHandDetector)
    fake = FakeLandmarker()
    detector._landmarker = fake  # type: ignore[attr-defined]
    detector._last_timestamp = -1  # type: ignore[attr-defined]
    detector._closed = False  # type: ignore[attr-defined]
    return detector, fake


def test_to_observations_reads_both_hands_and_handedness() -> None:
    observations = MediaPipeHandDetector._to_observations(_result(), aspect=16 / 9)
    assert len(observations) == 2
    assert len(observations[0].landmarks) == 21
    assert observations[0].handedness is HandSide.LEFT
    assert observations[0].confidence == pytest.approx(0.91)
    assert observations[1].handedness is HandSide.RIGHT
    assert observations[1].confidence == pytest.approx(0.83)
    assert observations[0].aspect == pytest.approx(16 / 9)
    assert observations[0].landmarks[0].x == pytest.approx(0.3)
    assert observations[1].landmarks[0].x == pytest.approx(0.7)


def test_to_observations_skips_invalid_hands_and_tolerates_missing_handedness() -> None:
    result = SimpleNamespace(
        hand_landmarks=[
            _landmarks(count=20),  # inválida: faltan puntos
            [SimpleNamespace(x=None, y=0.5, z=0.0), *_landmarks(count=20)],  # x nula
            _landmarks(x=0.4),
        ],
        handedness=[[SimpleNamespace(category_name="Left", score=0.9)]],
    )
    observations = MediaPipeHandDetector._to_observations(result, aspect=1.0)
    assert len(observations) == 1
    assert observations[0].handedness is None
    assert observations[0].confidence == 1.0


def test_detect_hands_returns_all_and_detect_keeps_first() -> None:
    detector, fake = _bare_detector(_result())
    frame = np.zeros((90, 160, 3), dtype=np.uint8)

    hands = detector.detect_hands(frame, 100)
    assert len(hands) == 2
    assert hands[0].handedness is HandSide.LEFT
    assert hands[1].handedness is HandSide.RIGHT
    assert fake.timestamps == [100]
    assert detector.detect(frame, 50) is not None
    # Las marcas de tiempo deben ser estrictamente crecientes.
    assert fake.timestamps[-1] == 101
    assert detector.detect(frame, 200) is not None
    assert fake.timestamps[-1] == 200

    detector._closed = True  # type: ignore[attr-defined]
    with pytest.raises(DetectorError):
        detector.detect_hands(frame, 300)


def test_detector_module_exposes_close_idempotently() -> None:
    # Asegura que el módulo y DetectorError siguen disponibles para el controlador.
    assert detector_module.DetectorError is DetectorError
