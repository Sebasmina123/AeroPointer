"""Configuración persistente de AeroPointer (JSON en la carpeta del usuario)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from platformdirs import user_config_dir, user_data_dir

from aeropointer.core.gesture_engine import GestureSettings
from aeropointer.core.mathutil import clamp

APP_NAME = "AeroPointer"
SCHEMA_VERSION = 1


@dataclass(slots=True)
class CameraSettings:
    index: int = 0
    width: int = 1280
    height: int = 720
    fps: int = 30

    def sanitized(self) -> CameraSettings:
        return CameraSettings(
            index=max(0, int(self.index)),
            width=int(clamp(self.width, 320, 3840)),
            height=int(clamp(self.height, 240, 2160)),
            fps=int(clamp(self.fps, 10, 60)),
        )


@dataclass(slots=True)
class PointerSettings:
    """Zona activa de la mano y suavizado del puntero."""

    active_x_min: float = 0.18
    active_x_max: float = 0.82
    active_y_min: float = 0.14
    active_y_max: float = 0.78
    smoothing: int = 50
    output_smoothing_ms: int = 14

    @property
    def active_region(self) -> tuple[float, float, float, float]:
        return (self.active_x_min, self.active_y_min, self.active_x_max, self.active_y_max)

    def with_region(self, region: tuple[float, float, float, float]) -> PointerSettings:
        x_min, y_min, x_max, y_max = region
        return PointerSettings(
            active_x_min=x_min,
            active_y_min=y_min,
            active_x_max=x_max,
            active_y_max=y_max,
            smoothing=self.smoothing,
            output_smoothing_ms=self.output_smoothing_ms,
        )

    def sanitized(self) -> PointerSettings:
        x0 = clamp(float(self.active_x_min), 0.02, 0.90)
        x1 = clamp(float(self.active_x_max), 0.10, 0.98)
        y0 = clamp(float(self.active_y_min), 0.02, 0.90)
        y1 = clamp(float(self.active_y_max), 0.10, 0.98)
        if x1 - x0 < 0.15:
            x0, x1 = 0.18, 0.82
        if y1 - y0 < 0.15:
            y0, y1 = 0.14, 0.78
        return PointerSettings(
            active_x_min=round(x0, 4),
            active_x_max=round(x1, 4),
            active_y_min=round(y0, 4),
            active_y_max=round(y1, 4),
            smoothing=int(clamp(self.smoothing, 0, 100)),
            output_smoothing_ms=int(clamp(self.output_smoothing_ms, 0, 80)),
        )


@dataclass(slots=True)
class AppConfig:
    schema_version: int = SCHEMA_VERSION
    start_in_simulation: bool = True
    show_hud: bool = True
    camera: CameraSettings = field(default_factory=CameraSettings)
    pointer: PointerSettings = field(default_factory=PointerSettings)
    gesture: GestureSettings = field(default_factory=GestureSettings)

    def sanitized(self) -> AppConfig:
        return AppConfig(
            schema_version=SCHEMA_VERSION,
            start_in_simulation=True,  # Por seguridad siempre se inicia en simulación.
            show_hud=bool(self.show_hud),
            camera=self.camera.sanitized(),
            pointer=self.pointer.sanitized(),
            gesture=self.gesture.sanitized(),
        )


# --------------------------------------------------------------------- rutas
def config_path() -> Path:
    return Path(user_config_dir(APP_NAME, appauthor=False)) / "config.json"


def data_dir() -> Path:
    return Path(user_data_dir(APP_NAME, appauthor=False))


def models_dir() -> Path:
    return data_dir() / "models"


# ------------------------------------------------------------- serialización
def _config_to_dict(config: AppConfig) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "start_in_simulation": True,
        "show_hud": config.show_hud,
        "camera": {
            "index": config.camera.index,
            "width": config.camera.width,
            "height": config.camera.height,
            "fps": config.camera.fps,
        },
        "pointer": {
            "active_x_min": config.pointer.active_x_min,
            "active_x_max": config.pointer.active_x_max,
            "active_y_min": config.pointer.active_y_min,
            "active_y_max": config.pointer.active_y_max,
            "smoothing": config.pointer.smoothing,
            "output_smoothing_ms": config.pointer.output_smoothing_ms,
        },
        "gesture": {
            f.name: getattr(config.gesture, f.name) for f in fields(GestureSettings)
        },
    }


def _clamp_number(value: Any, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return clamp(number, low, high)


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _dict_section(raw: dict[str, Any], key: str) -> dict[str, Any]:
    value = raw.get(key)
    return value if isinstance(value, dict) else {}


def _config_from_dict(raw: Any) -> AppConfig:
    config = AppConfig()
    if not isinstance(raw, dict):
        return config

    config.show_hud = bool(raw.get("show_hud", True))
    config.start_in_simulation = True

    cam = _dict_section(raw, "camera")
    dc = CameraSettings()
    config.camera = CameraSettings(
        index=_clamp_int(cam.get("index", dc.index), 0, 10, dc.index),
        width=_clamp_int(cam.get("width", dc.width), 320, 3840, dc.width),
        height=_clamp_int(cam.get("height", dc.height), 240, 2160, dc.height),
        fps=_clamp_int(cam.get("fps", dc.fps), 10, 60, dc.fps),
    )

    ptr = _dict_section(raw, "pointer")
    dp = PointerSettings()
    config.pointer = PointerSettings(
        active_x_min=_clamp_number(ptr.get("active_x_min", dp.active_x_min), 0.02, 0.98, dp.active_x_min),
        active_x_max=_clamp_number(ptr.get("active_x_max", dp.active_x_max), 0.02, 0.98, dp.active_x_max),
        active_y_min=_clamp_number(ptr.get("active_y_min", dp.active_y_min), 0.02, 0.98, dp.active_y_min),
        active_y_max=_clamp_number(ptr.get("active_y_max", dp.active_y_max), 0.02, 0.98, dp.active_y_max),
        smoothing=_clamp_int(ptr.get("smoothing", dp.smoothing), 0, 100, dp.smoothing),
        output_smoothing_ms=_clamp_int(
            ptr.get("output_smoothing_ms", dp.output_smoothing_ms), 0, 80, dp.output_smoothing_ms
        ),
    )

    ges = _dict_section(raw, "gesture")
    defaults = GestureSettings()
    values: dict[str, Any] = {}
    for f in fields(GestureSettings):
        default = getattr(defaults, f.name)
        if isinstance(default, int) and not isinstance(default, bool):
            values[f.name] = _clamp_int(ges.get(f.name, default), -10_000, 10_000, default)
        else:
            values[f.name] = _clamp_number(ges.get(f.name, default), -10_000.0, 10_000.0, float(default))
    config.gesture = GestureSettings(**values).sanitized()

    return config.sanitized()


def load_config(path: Path | None = None) -> AppConfig:
    """Carga la configuración; si no existe o está dañada, usa los valores por defecto."""
    target = path or config_path()
    try:
        text = target.read_text(encoding="utf-8")
        raw = json.loads(text)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return AppConfig()
    return _config_from_dict(raw)


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    """Guarda la configuración de forma atómica."""
    target = path or config_path()
    clean = config.sanitized()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    payload = json.dumps(_config_to_dict(clean), ensure_ascii=False, indent=2) + "\n"
    tmp.write_text(payload, encoding="utf-8")
    os.replace(tmp, target)
    return target
