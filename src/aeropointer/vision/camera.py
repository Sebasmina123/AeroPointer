"""Captura de vídeo con OpenCV."""

from __future__ import annotations

import logging
import sys

import cv2
import numpy as np

from aeropointer.config import CameraSettings

logger = logging.getLogger(__name__)


class CameraError(RuntimeError):
    """No se pudo abrir la cámara."""


class CameraStream:
    """Envoltorio sencillo sobre ``cv2.VideoCapture`` orientado a webcams."""

    def __init__(self, settings: CameraSettings) -> None:
        self.settings = settings
        self._capture: cv2.VideoCapture | None = None

    def open(self) -> None:
        if self._capture is not None:
            return
        settings = self.settings
        backends: list[int] = [cv2.CAP_DSHOW, cv2.CAP_ANY] if sys.platform == "win32" else [cv2.CAP_ANY]
        last_error: str | None = None
        for backend in backends:
            capture = cv2.VideoCapture(settings.index, backend)
            if capture.isOpened():
                self._capture = capture
                break
            capture.release()
            last_error = f"backend {backend}"

        if self._capture is None:
            raise CameraError(
                f"No se pudo abrir la cámara {settings.index} ({last_error}). "
                "Comprueba que no esté en uso por otra aplicación y que exista una webcam."
            )

        try:
            self._capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*"MJPG"))
            self._capture.set(cv2.CAP_PROP_FRAME_WIDTH, float(settings.width))
            self._capture.set(cv2.CAP_PROP_FRAME_HEIGHT, float(settings.height))
            self._capture.set(cv2.CAP_PROP_FPS, float(settings.fps))
            self._capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except cv2.error:
            logger.debug("La cámara no aceptó alguna propiedad de captura", exc_info=True)

    def read(self) -> np.ndarray | None:
        capture = self._capture
        if capture is None:
            raise CameraError("La cámara no está abierta")
        try:
            ok, frame = capture.read()
        except cv2.error:
            logger.debug("Error leyendo fotograma", exc_info=True)
            return None
        if not ok or frame is None or frame.size == 0:
            return None
        return frame

    def close(self) -> None:
        capture = self._capture
        self._capture = None
        if capture is not None:
            try:
                capture.release()
            except cv2.error:
                logger.debug("Error liberando la cámara", exc_info=True)

    def __enter__(self) -> CameraStream:
        self.open()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
