"""Descarga y verificación del modelo Hand Landmarker de MediaPipe."""

from __future__ import annotations

import hashlib
import os
import shutil
import urllib.request
from collections.abc import Callable
from pathlib import Path

from aeropointer.config import models_dir

MODEL_FILENAME = "hand_landmarker.task"
MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)
MODEL_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"

ProgressCallback = Callable[[int, int], None]


class ModelError(RuntimeError):
    """No se pudo obtener o verificar el modelo."""


def default_model_path() -> Path:
    env_path = os.environ.get("AEROPOINTER_MODEL")
    if env_path:
        return Path(env_path)
    return models_dir() / MODEL_FILENAME


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, temp_path: Path, progress: ProgressCallback | None, timeout: float) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "AeroPointer/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response, temp_path.open("wb") as out:
        total_header = response.headers.get("Content-Length")
        total = int(total_header) if total_header and total_header.isdigit() else 0
        received = 0
        while True:
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            out.write(chunk)
            received += len(chunk)
            if progress is not None:
                progress(received, total)


def ensure_model(
    destination: Path | None = None,
    progress: ProgressCallback | None = None,
    url: str = MODEL_URL,
    expected_sha256: str = MODEL_SHA256,
    timeout: float = 30.0,
) -> Path:
    """Devuelve la ruta del modelo, descargándolo si falta o está corrupto."""
    target = destination or default_model_path()
    if target.exists():
        try:
            if sha256_of(target) == expected_sha256:
                return target
        except OSError:
            pass

    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".download")
    try:
        _download(url, temp, progress, timeout)
    except Exception as exc:
        temp.unlink(missing_ok=True)
        raise ModelError(
            "No se pudo descargar el modelo de detección de manos. "
            "Comprueba tu conexión a Internet e inténtalo de nuevo."
        ) from exc

    actual = sha256_of(temp)
    if actual != expected_sha256:
        temp.unlink(missing_ok=True)
        raise ModelError("El modelo descargado no superó la verificación de integridad (SHA-256).")

    os.replace(temp, target)
    return target


def remove_model(destination: Path | None = None) -> None:
    target = destination or default_model_path()
    target.unlink(missing_ok=True)
    shutil.rmtree(target.parent / "tmp", ignore_errors=True)
