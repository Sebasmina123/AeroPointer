"""Configuración persistente de AeroPointer (JSON en la carpeta del usuario)."""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from platformdirs import user_config_dir, user_data_dir

from aeropointer.core.gesture_engine import ActionBindings, GestureSettings
from aeropointer.core.keyboard import (
    KeyboardLanguage,
    KeyboardPosition,
    KeyboardPressMode,
    KeyboardSettings,
    KeyboardSize,
)
from aeropointer.core.mathutil import clamp
from aeropointer.core.types import DragMode, HandMode, HandSide, Trigger

APP_NAME = "AeroPointer"
# v2: nuevos umbrales de tijera y de toque vertical; al cargar una versión
# anterior se conservan las preferencias de la interfaz y se estrenan los
# valores por defecto actuales del reconocimiento de gestos.
# v3: modo de una o dos manos y elección de la mano que mueve el puntero.
# Las configuraciones anteriores arrancan en modo de una mano (el
# comportamiento de siempre) y con la mano derecha como puntero.
# v4: la pausa por gestos (puño/palma) pasa a ser opcional y desactivada por
# defecto; las configuraciones anteriores arrancan con ella desactivada y
# conservan sus preferencias y su velocidad de scroll.
# v5: teclado en pantalla (idioma, tamaño, posición, color y opacidad). Las
# configuraciones anteriores estrenan los valores por defecto del teclado y
# conservan el resto de preferencias.
# v6: escritura con un solo dedo (índice del puntero) y dictado por voz
# (Vosk en local). Las anteriores estrenan ambos ajustes activados.
SCHEMA_VERSION = 6

# Límites de la zona activa. Ahora puede colocarse en cualquier parte del
# encuadre y ser mucho más pequeña para reducir el recorrido de la mano.
DEFAULT_ACTIVE_REGION: tuple[float, float, float, float] = (0.18, 0.14, 0.82, 0.78)
MIN_REGION_SPAN = 0.05
DEFAULT_STABILIZATION = 35


def sanitize_region(region: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Recorta la zona a [0, 1] y restablece por eje si es demasiado pequeña."""
    raw = (region[0], region[1], region[2], region[3])
    clean: list[float] = []
    for value, default in zip(raw, DEFAULT_ACTIVE_REGION, strict=True):
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = default
        if not math.isfinite(number):
            number = default
        clean.append(round(clamp(number, 0.0, 1.0), 4))
    x0, y0, x1, y1 = clean
    if x1 - x0 < MIN_REGION_SPAN - 1e-9:
        x0, x1 = DEFAULT_ACTIVE_REGION[0], DEFAULT_ACTIVE_REGION[2]
    if y1 - y0 < MIN_REGION_SPAN - 1e-9:
        y0, y1 = DEFAULT_ACTIVE_REGION[1], DEFAULT_ACTIVE_REGION[3]
    return (x0, y0, x1, y1)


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
    """Zona activa de la mano, estabilización y suavizado del puntero."""

    active_x_min: float = 0.18
    active_x_max: float = 0.82
    active_y_min: float = 0.14
    active_y_max: float = 0.78
    smoothing: int = 50
    output_smoothing_ms: int = 14
    stabilization: int = DEFAULT_STABILIZATION

    @property
    def active_region(self) -> tuple[float, float, float, float]:
        return (self.active_x_min, self.active_y_min, self.active_x_max, self.active_y_max)

    def with_region(self, region: tuple[float, float, float, float]) -> PointerSettings:
        x_min, y_min, x_max, y_max = sanitize_region(region)
        return replace(
            self,
            active_x_min=x_min,
            active_y_min=y_min,
            active_x_max=x_max,
            active_y_max=y_max,
        )

    def sanitized(self) -> PointerSettings:
        x0, y0, x1, y1 = sanitize_region(self.active_region)
        return PointerSettings(
            active_x_min=x0,
            active_x_max=x1,
            active_y_min=y0,
            active_y_max=y1,
            smoothing=int(clamp(self.smoothing, 0, 100)),
            output_smoothing_ms=int(clamp(self.output_smoothing_ms, 0, 80)),
            stabilization=int(clamp(self.stabilization, 0, 100)),
        )


@dataclass(slots=True)
class AppConfig:
    schema_version: int = SCHEMA_VERSION
    start_in_simulation: bool = True
    show_hud: bool = True
    hand_mode: HandMode = HandMode.SINGLE
    pointer_hand: HandSide = HandSide.RIGHT
    camera: CameraSettings = field(default_factory=CameraSettings)
    pointer: PointerSettings = field(default_factory=PointerSettings)
    gesture: GestureSettings = field(default_factory=GestureSettings)
    actions: ActionBindings = field(default_factory=ActionBindings)
    keyboard: KeyboardSettings = field(default_factory=KeyboardSettings)

    @property
    def action_hand(self) -> HandSide:
        """Mano que hace clics, arrastre y scroll en el modo dos manos."""
        return self.pointer_hand.opposite

    @property
    def two_hands(self) -> bool:
        return self.hand_mode is HandMode.TWO_HANDS

    def sanitized(self) -> AppConfig:
        hand_mode = self.hand_mode if isinstance(self.hand_mode, HandMode) else HandMode.SINGLE
        pointer_hand = self.pointer_hand if isinstance(self.pointer_hand, HandSide) else HandSide.RIGHT
        return AppConfig(
            schema_version=SCHEMA_VERSION,
            start_in_simulation=True,  # Por seguridad siempre se inicia en simulación.
            show_hud=bool(self.show_hud),
            hand_mode=hand_mode,
            pointer_hand=pointer_hand,
            camera=self.camera.sanitized(),
            pointer=self.pointer.sanitized(),
            gesture=self.gesture.sanitized(),
            actions=self.actions.sanitized(),
            keyboard=self.keyboard.sanitized(),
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
        "hand_mode": config.hand_mode.value,
        "pointer_hand": config.pointer_hand.value,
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
            "stabilization": config.pointer.stabilization,
        },
        "gesture": {
            f.name: getattr(config.gesture, f.name) for f in fields(GestureSettings)
        },
        "actions": {
            "left_click": config.actions.left_click.value,
            "right_click": config.actions.right_click.value,
            "drag": config.actions.drag.value,
        },
        "keyboard": {
            "gesture_enabled": config.keyboard.gesture_enabled,
            "language": config.keyboard.language.value,
            "size": config.keyboard.size.value,
            "position": config.keyboard.position.value,
            "anchor_x": config.keyboard.anchor_x,
            "anchor_y": config.keyboard.anchor_y,
            "scale": config.keyboard.scale,
            "opacity": config.keyboard.opacity,
            "accent": config.keyboard.accent,
            "dwell_ms": config.keyboard.dwell_ms,
            "press_mode": config.keyboard.press_mode.value,
            "lock_position": config.keyboard.lock_position,
            "show_trails": config.keyboard.show_trails,
            "single_finger": config.keyboard.single_finger,
            "voice_enabled": config.keyboard.voice_enabled,
        },
    }


def _clamp_number(value: Any, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):  # NaN o infinito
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


def _schema_version(raw: dict[str, Any]) -> int:
    value = raw.get("schema_version")
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return 0
    try:
        return int(value)
    except ValueError:
        return 0


def _parse_enum(value: Any, enum_type: type[Any], default: Any) -> Any:
    if isinstance(value, str):
        try:
            return enum_type(value)
        except ValueError:
            return default
    return default


def _config_from_dict(raw: Any) -> AppConfig:
    config = AppConfig()
    if not isinstance(raw, dict):
        return config

    config.show_hud = bool(raw.get("show_hud", True))
    config.start_in_simulation = True
    config.hand_mode = _parse_enum(raw.get("hand_mode"), HandMode, HandMode.SINGLE)
    config.pointer_hand = _parse_enum(raw.get("pointer_hand"), HandSide, HandSide.RIGHT)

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
        active_x_min=_clamp_number(ptr.get("active_x_min", dp.active_x_min), 0.0, 1.0, dp.active_x_min),
        active_x_max=_clamp_number(ptr.get("active_x_max", dp.active_x_max), 0.0, 1.0, dp.active_x_max),
        active_y_min=_clamp_number(ptr.get("active_y_min", dp.active_y_min), 0.0, 1.0, dp.active_y_min),
        active_y_max=_clamp_number(ptr.get("active_y_max", dp.active_y_max), 0.0, 1.0, dp.active_y_max),
        smoothing=_clamp_int(ptr.get("smoothing", dp.smoothing), 0, 100, dp.smoothing),
        output_smoothing_ms=_clamp_int(
            ptr.get("output_smoothing_ms", dp.output_smoothing_ms), 0, 80, dp.output_smoothing_ms
        ),
        stabilization=_clamp_int(
            ptr.get("stabilization", dp.stabilization), 0, 100, dp.stabilization
        ),
    )

    ges = _dict_section(raw, "gesture")
    defaults = GestureSettings()
    values: dict[str, Any] = {
        f.name: getattr(defaults, f.name) for f in fields(GestureSettings)
    }
    if _schema_version(raw) >= SCHEMA_VERSION:
        for f in fields(GestureSettings):
            default = getattr(defaults, f.name)
            if isinstance(default, bool):
                raw_value = ges.get(f.name, default)
                values[f.name] = raw_value if isinstance(raw_value, bool) else default
            elif isinstance(default, int):
                values[f.name] = _clamp_int(ges.get(f.name, default), -10_000, 10_000, default)
            else:
                values[f.name] = _clamp_number(
                    ges.get(f.name, default), -10_000.0, 10_000.0, float(default)
                )
    elif "scroll_gain" in ges:
        # El único umbral que se ajusta desde la interfaz se conserva; el resto
        # se actualiza a los valores por defecto de esta versión.
        values["scroll_gain"] = _clamp_number(
            ges["scroll_gain"], -10_000.0, 10_000.0, float(defaults.scroll_gain)
        )
    config.gesture = GestureSettings(**values).sanitized()

    act = _dict_section(raw, "actions")
    default_actions = ActionBindings()
    config.actions = ActionBindings(
        left_click=_parse_enum(act.get("left_click"), Trigger, default_actions.left_click),
        right_click=_parse_enum(act.get("right_click"), Trigger, default_actions.right_click),
        drag=_parse_enum(act.get("drag"), DragMode, default_actions.drag),
    ).sanitized()

    if _schema_version(raw) >= SCHEMA_VERSION:
        kb = _dict_section(raw, "keyboard")
        default_kb = KeyboardSettings()
        config.keyboard = KeyboardSettings(
            gesture_enabled=bool(kb.get("gesture_enabled", default_kb.gesture_enabled))
            if isinstance(kb.get("gesture_enabled", default_kb.gesture_enabled), bool)
            else default_kb.gesture_enabled,
            language=_parse_enum(kb.get("language"), KeyboardLanguage, default_kb.language),
            size=_parse_enum(kb.get("size"), KeyboardSize, default_kb.size),
            position=_parse_enum(kb.get("position"), KeyboardPosition, default_kb.position),
            anchor_x=_clamp_number(kb.get("anchor_x", default_kb.anchor_x), 0.0, 1.0, default_kb.anchor_x),
            anchor_y=_clamp_number(kb.get("anchor_y", default_kb.anchor_y), 0.0, 1.0, default_kb.anchor_y),
            scale=_clamp_number(kb.get("scale", default_kb.scale), 0.6, 1.6, default_kb.scale),
            opacity=_clamp_int(kb.get("opacity", default_kb.opacity), 35, 98, default_kb.opacity),
            accent=kb.get("accent", default_kb.accent) if isinstance(kb.get("accent", default_kb.accent), str) else default_kb.accent,
            dwell_ms=_clamp_int(kb.get("dwell_ms", default_kb.dwell_ms), 200, 1200, default_kb.dwell_ms),
            press_mode=_parse_enum(kb.get("press_mode"), KeyboardPressMode, default_kb.press_mode),
            lock_position=bool(kb.get("lock_position", default_kb.lock_position))
            if isinstance(kb.get("lock_position", default_kb.lock_position), bool)
            else default_kb.lock_position,
            show_trails=bool(kb.get("show_trails", default_kb.show_trails))
            if isinstance(kb.get("show_trails", default_kb.show_trails), bool)
            else default_kb.show_trails,
            single_finger=bool(kb.get("single_finger", default_kb.single_finger))
            if isinstance(kb.get("single_finger", default_kb.single_finger), bool)
            else default_kb.single_finger,
            voice_enabled=bool(kb.get("voice_enabled", default_kb.voice_enabled))
            if isinstance(kb.get("voice_enabled", default_kb.voice_enabled), bool)
            else default_kb.voice_enabled,
        ).sanitized()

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
