"""Detector de manos basado en MediaPipe Hand Landmarker."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

# MediaPipe escribe bastante en stderr; silenciamos los logs informativos.
os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import cv2
import numpy as np
from mediapipe.tasks.python.components.containers.category import Category
from mediapipe.tasks.python.components.containers.landmark import (
    NormalizedLandmark,
)
from mediapipe.tasks.python.core.base_options import BaseOptions
from mediapipe.tasks.python.vision import (
    HandLandmarker,
    HandLandmarkerOptions,
    HandLandmarkerResult,
    RunningMode,
)
from mediapipe.tasks.python.vision.core.image import Image, ImageFormat

from aeropointer.core.types import HandObservation, HandSide, Point


class DetectorError(RuntimeError):
    """Error al cargar o ejecutar el detector de manos."""


class MediaPipeHandDetector:
    """Envuelve ``HandLandmarker`` en modo vídeo y devuelve ``HandObservation``."""

    def __init__(
        self,
        model_path: Path | str,
        min_detection_confidence: float = 0.5,
        min_presence_confidence: float = 0.5,
        min_tracking_confidence: float = 0.5,
    ) -> None:
        path = Path(model_path)
        if not path.exists():
            raise DetectorError(f"No se encontró el modelo en {path}")
        options = HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(path)),
            running_mode=RunningMode.VIDEO,
            # Hasta dos manos para el modo dos manos; en modo de una mano el
            # motor elige una sola observación.
            num_hands=2,
            min_hand_detection_confidence=min_detection_confidence,
            min_hand_presence_confidence=min_presence_confidence,
            min_tracking_confidence=min_tracking_confidence,
        )
        try:
            self._landmarker = HandLandmarker.create_from_options(options)
        except Exception as exc:
            raise DetectorError("No se pudo inicializar MediaPipe Hand Landmarker.") from exc
        self._last_timestamp = -1
        self._closed = False

    def detect_hands(
        self, frame_bgr: np.ndarray, timestamp_ms: int
    ) -> tuple[HandObservation, ...]:
        """Devuelve todas las manos detectadas (hasta dos, con su lateralidad)."""
        if self._closed:
            raise DetectorError("El detector ya está cerrado")
        if frame_bgr.ndim != 3 or frame_bgr.shape[2] != 3:
            raise ValueError("Se esperaba una imagen BGR de 3 canales")

        # detect_for_video exige marcas de tiempo estrictamente crecientes.
        timestamp = max(int(timestamp_ms), self._last_timestamp + 1)
        self._last_timestamp = timestamp

        rgb = np.ascontiguousarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
        image = Image(image_format=ImageFormat.SRGB, data=rgb)
        try:
            result: HandLandmarkerResult = self._landmarker.detect_for_video(image, timestamp)
        except Exception as exc:
            raise DetectorError("Falló la inferencia de MediaPipe.") from exc

        return self._to_observations(
            result, aspect=float(frame_bgr.shape[1]) / float(frame_bgr.shape[0])
        )

    def detect(self, frame_bgr: np.ndarray, timestamp_ms: int) -> HandObservation | None:
        """Compatibilidad: devuelve la primera mano detectada o ``None``."""
        hands = self.detect_hands(frame_bgr, timestamp_ms)
        return hands[0] if hands else None

    @staticmethod
    def _to_observations(result: Any, aspect: float) -> tuple[HandObservation, ...]:
        landmark_sets: list[list[NormalizedLandmark]] = result.hand_landmarks or []
        handedness: list[list[Category]] = result.handedness or []
        observations: list[HandObservation] = []
        for index, landmarks in enumerate(landmark_sets):
            if len(landmarks) != 21:
                continue
            if not all(lm.x is not None and lm.y is not None for lm in landmarks):
                continue
            points = tuple(
                Point(float(lm.x), float(lm.y), float(lm.z or 0.0))
                for lm in landmarks
            )
            confidence = 1.0
            side: HandSide | None = None
            categories = handedness[index] if index < len(handedness) else None
            if categories:
                category = categories[0]
                score = category.score
                if score is not None:
                    confidence = float(score)
                name = (category.category_name or "").strip().lower()
                if name == "left":
                    side = HandSide.LEFT
                elif name == "right":
                    side = HandSide.RIGHT
            observations.append(
                HandObservation(
                    landmarks=points,
                    confidence=confidence,
                    aspect=aspect,
                    handedness=side,
                )
            )
        return tuple(observations)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._landmarker.close()

    def __enter__(self) -> MediaPipeHandDetector:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
