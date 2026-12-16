from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from aeropointer.config import (
    AppConfig,
    CameraSettings,
    GestureSettings,
    PointerSettings,
    load_config,
    save_config,
)
from aeropointer.core.gesture_engine import ActionBindings
from aeropointer.core.keyboard import (
    KeyboardLanguage,
    KeyboardPosition,
    KeyboardPressMode,
    KeyboardSettings,
    KeyboardSize,
)
from aeropointer.core.types import DragMode, HandMode, HandSide, Trigger


def test_defaults_are_safe() -> None:
    config = AppConfig()
    assert config.start_in_simulation is True
    assert config.show_hud is True
    assert config.hand_mode is HandMode.SINGLE
    assert config.pointer_hand is HandSide.RIGHT
    assert config.action_hand is HandSide.LEFT
    assert config.two_hands is False
    assert config.camera == CameraSettings()
    assert config.pointer.active_region == (0.18, 0.14, 0.82, 0.78)
    assert config.pointer.smoothing == 50
    assert config.pointer.stabilization == 35
    assert config.gesture == GestureSettings()
    assert config.gesture.pause_with_gestures is False
    assert config.keyboard == KeyboardSettings()
    assert config.actions == ActionBindings(
        left_click=Trigger.PINCH,
        right_click=Trigger.TWO_FINGER_TAP,
        drag=DragMode.PINCH,
    )


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "config.json"
    config = AppConfig(
        show_hud=False,
        hand_mode=HandMode.TWO_HANDS,
        pointer_hand=HandSide.LEFT,
    )
    config.pointer.smoothing = 80
    config.pointer.stabilization = 70
    config.pointer = config.pointer.with_region((0.1, 0.2, 0.9, 0.8))
    config.gesture = replace(config.gesture, scroll_gain=25.0, pause_with_gestures=True)
    config.actions = ActionBindings(
        left_click=Trigger.VERTICAL_TAP,
        right_click=Trigger.PINCH,
        drag=DragMode.INDEX_HOLD,
    )
    config.camera.width = 1920
    saved = save_config(config, path)
    assert saved == path
    assert path.exists()

    loaded = load_config(path)
    assert loaded.show_hud is False
    assert loaded.hand_mode is HandMode.TWO_HANDS
    assert loaded.pointer_hand is HandSide.LEFT
    assert loaded.action_hand is HandSide.RIGHT
    assert loaded.pointer.smoothing == 80
    assert loaded.pointer.stabilization == 70
    assert loaded.pointer.active_region == (0.1, 0.2, 0.9, 0.8)
    assert loaded.gesture.scroll_gain == 25.0
    assert loaded.gesture.pause_with_gestures is True
    assert loaded.actions == config.actions
    assert loaded.camera.width == 1920
    assert not path.with_suffix(".json.tmp").exists()


def test_keyboard_settings_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    keyboard = KeyboardSettings(
        gesture_enabled=False,
        language=KeyboardLanguage.EN_UK,
        size=KeyboardSize.EXTENDED,
        position=KeyboardPosition.TOP_RIGHT,
        anchor_x=0.42,
        anchor_y=0.08,
        scale=1.25,
        opacity=64,
        accent="#ff5caa",
        dwell_ms=700,
        press_mode=KeyboardPressMode.PINCH,
        lock_position=True,
        show_trails=False,
        single_finger=False,
        voice_enabled=False,
    )
    save_config(AppConfig(keyboard=keyboard), path)
    loaded = load_config(path)
    assert loaded.keyboard == keyboard.sanitized()
    assert loaded.keyboard.accent == "#FF5CAA"


def test_v4_config_migrates_with_default_keyboard(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    raw = {
        "schema_version": 4,
        "show_hud": False,
        "hand_mode": "two_hands",
        "pointer_hand": "left",
        "pointer": {"smoothing": 10, "stabilization": 90},
        "gesture": {"scroll_gain": 24.0, "pause_with_gestures": True},
        "actions": {
            "left_click": "scissor",
            "right_click": "vertical_tap",
            "drag": "index_hold",
        },
        "keyboard": {"language": "en_us", "scale": 1.5},
    }
    path.write_text(json.dumps(raw), encoding="utf-8")
    loaded = load_config(path)
    assert loaded.hand_mode is HandMode.TWO_HANDS
    assert loaded.pointer_hand is HandSide.LEFT
    assert loaded.pointer.smoothing == 10
    assert loaded.gesture.scroll_gain == 24.0
    assert loaded.gesture.pause_with_gestures is False
    assert loaded.keyboard == KeyboardSettings()
    assert loaded.actions.left_click is Trigger.SCISSOR


def test_real_control_is_never_persisted_as_startup_mode(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    config = AppConfig(start_in_simulation=False)
    save_config(config, path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["start_in_simulation"] is True
    assert load_config(path).start_in_simulation is True


def test_missing_or_corrupt_file_falls_back_to_defaults(tmp_path: Path) -> None:
    assert load_config(tmp_path / "missing.json") == AppConfig()
    broken = tmp_path / "broken.json"
    broken.write_text("{esto no es json", encoding="utf-8")
    assert load_config(broken) == AppConfig()
    broken.write_text("[1, 2, 3]", encoding="utf-8")
    assert load_config(broken) == AppConfig()


def test_out_of_range_and_wrong_types_are_sanitized(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    raw = {
        "schema_version": 6,
        "show_hud": False,
        "hand_mode": "volar",
        "pointer_hand": 7,
        "camera": {"index": -4, "width": 99999, "height": "grande", "fps": 500},
        "pointer": {
            "active_x_min": 0.5,
            "active_x_max": 0.52,
            "active_y_min": -3,
            "active_y_max": 4,
            "smoothing": 900,
            "output_smoothing_ms": -10,
            "stabilization": 500,
        },
        "gesture": {
            "pinch_enter": 0.9,
            "pinch_exit": 0.01,
            "pause_with_gestures": "sí",
            "pause_hold_ms": 5,
            "scroll_gain": "x",
        },
        "actions": {
            "left_click": "vertical_tap",
            "right_click": "vertical_tap",
            "drag": "pinch",
        },
        "keyboard": {
            "gesture_enabled": "sí",
            "language": "klingon",
            "size": "gigante",
            "position": "luna",
            "anchor_x": 5,
            "anchor_y": -2,
            "scale": 99,
            "opacity": 1,
            "accent": "turquesa",
            "dwell_ms": 10,
            "press_mode": "magia",
            "lock_position": "no",
            "show_trails": 123,
        },
    }
    path.write_text(json.dumps(raw), encoding="utf-8")
    loaded = load_config(path)
    assert loaded.hand_mode is HandMode.SINGLE
    assert loaded.pointer_hand is HandSide.RIGHT
    assert loaded.camera.index == 0
    assert loaded.camera.width == 3840
    assert loaded.camera.height == CameraSettings().height
    assert loaded.camera.fps == 60
    # Un ancho de zona activa demasiado pequeño se restablece a la zona por defecto.
    # Y queda dentro del rango permitido [0, 1].
    assert loaded.pointer.active_region == (0.18, 0.0, 0.82, 1.0)
    assert loaded.pointer.smoothing == 100
    assert loaded.pointer.output_smoothing_ms == 0
    assert loaded.pointer.stabilization == 100
    assert loaded.gesture.pinch_enter == 0.60
    assert loaded.gesture.pinch_exit > loaded.gesture.pinch_enter
    assert loaded.gesture.pause_with_gestures is False
    assert loaded.gesture.pause_hold_ms == 200
    assert loaded.gesture.scroll_gain == GestureSettings().scroll_gain
    # El clic derecho no puede compartir disparador con el izquierdo; si el
    # izquierdo no es pinza, el arrastre con pinza pasa a índice plegado.
    assert loaded.actions.left_click is Trigger.VERTICAL_TAP
    assert loaded.actions.right_click is Trigger.TWO_FINGER_TAP
    assert loaded.actions.drag is DragMode.INDEX_HOLD
    assert loaded.keyboard == KeyboardSettings(
        anchor_x=1.0,
        anchor_y=0.0,
        scale=1.6,
        opacity=35,
        dwell_ms=200,
    )


def test_scissor_action_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    config = AppConfig(
        actions=ActionBindings(
            left_click=Trigger.SCISSOR,
            right_click=Trigger.TWO_FINGER_TAP,
            drag=DragMode.NONE,
        )
    )
    save_config(config, path)
    loaded = load_config(path)
    assert loaded.actions.left_click is Trigger.SCISSOR
    assert loaded.actions.right_click is Trigger.TWO_FINGER_TAP
    assert loaded.actions.drag is DragMode.NONE


def test_old_config_gets_new_gesture_defaults_and_keeps_preferences(tmp_path: Path) -> None:
    # Configuración guardada por la versión anterior: umbrales viejos de tijera
    # y toque vertical, con preferencias de la interfaz y scroll personalizados.
    path = tmp_path / "config.json"
    raw = {
        "schema_version": 1,
        "show_hud": False,
        "camera": {"index": 0, "width": 1280, "height": 720, "fps": 30},
        "pointer": {
            "active_x_min": 0.29,
            "active_x_max": 0.8,
            "active_y_min": 0.51,
            "active_y_max": 0.9,
            "smoothing": 0,
            "output_smoothing_ms": 14,
            "stabilization": 100,
        },
        "gesture": {
            "scroll_gain": 25.0,
            "right_tap_down_max_ms": 280,
            "right_tap_total_max_ms": 750,
            "right_tap_up_min_ms": 50,
            "scissor_close_ratio": 0.16,
            "scissor_open_ratio": 0.28,
            "scissor_debounce_ms": 35,
            "vertical_tap_distance": 0.055,
            "vertical_tap_max_distance": 0.24,
            "vertical_tap_max_ms": 550,
            "vertical_tap_return_margin": 0.018,
            "vertical_tap_cooldown_ms": 180,
        },
        "actions": {
            "left_click": "scissor",
            "right_click": "vertical_tap",
            "drag": "index_hold",
        },
    }
    path.write_text(json.dumps(raw), encoding="utf-8")
    loaded = load_config(path)
    defaults = GestureSettings()
    assert loaded.gesture == replace(defaults, scroll_gain=25.0)
    assert loaded.gesture.vertical_tap_distance == 0.04
    assert loaded.gesture.vertical_tap_max_ms == 900
    assert loaded.gesture.right_tap_down_max_ms == 400
    assert loaded.gesture.scissor_open_ratio == 0.24
    assert loaded.gesture.scissor_close_ratio == 0.20
    assert loaded.show_hud is False
    assert loaded.pointer.stabilization == 100
    assert loaded.actions.left_click is Trigger.SCISSOR
    assert loaded.actions.right_click is Trigger.VERTICAL_TAP
    assert loaded.actions.drag is DragMode.INDEX_HOLD
    # Al guardar de nuevo se escribe la versión actual del esquema.
    saved = save_config(loaded, path)
    saved_raw = json.loads(saved.read_text(encoding="utf-8"))
    assert saved_raw["schema_version"] == 6


def test_v2_config_migrates_with_single_hand_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    raw = {
        "schema_version": 2,
        "show_hud": False,
        "pointer": {"smoothing": 15, "stabilization": 80},
        "gesture": {"scroll_gain": 27.0, "vertical_tap_distance": 0.07},
        "actions": {
            "left_click": "scissor",
            "right_click": "vertical_tap",
            "drag": "index_hold",
        },
    }
    path.write_text(json.dumps(raw), encoding="utf-8")
    loaded = load_config(path)
    # Las preferencias se conservan y las manos arrancan en modo seguro de una mano.
    assert loaded.hand_mode is HandMode.SINGLE
    assert loaded.pointer_hand is HandSide.RIGHT
    assert loaded.show_hud is False
    assert loaded.pointer.smoothing == 15
    assert loaded.pointer.stabilization == 80
    assert loaded.gesture.scroll_gain == 27.0
    assert loaded.gesture.pause_with_gestures is False
    assert loaded.gesture.vertical_tap_distance == 0.04
    assert loaded.actions.left_click is Trigger.SCISSOR
    assert loaded.actions.right_click is Trigger.VERTICAL_TAP
    assert loaded.actions.drag is DragMode.INDEX_HOLD


def test_v3_config_migrates_with_gesture_pause_disabled(tmp_path: Path) -> None:
    # Configuración de la versión con modo dos manos: no existía la pausa por
    # gestos opcional, así que arranca desactivada para no pausar sin querer.
    path = tmp_path / "config.json"
    raw = {
        "schema_version": 3,
        "show_hud": False,
        "hand_mode": "two_hands",
        "pointer_hand": "left",
        "pointer": {"smoothing": 0, "stabilization": 100},
        "gesture": {"scroll_gain": 30.0, "pause_hold_ms": 900},
        "actions": {
            "left_click": "scissor",
            "right_click": "vertical_tap",
            "drag": "index_hold",
        },
    }
    path.write_text(json.dumps(raw), encoding="utf-8")
    loaded = load_config(path)
    assert loaded.hand_mode is HandMode.TWO_HANDS
    assert loaded.pointer_hand is HandSide.LEFT
    assert loaded.action_hand is HandSide.RIGHT
    assert loaded.show_hud is False
    assert loaded.pointer.smoothing == 0
    assert loaded.pointer.stabilization == 100
    assert loaded.gesture.pause_with_gestures is False
    assert loaded.gesture.scroll_gain == 30.0
    assert loaded.gesture.pause_hold_ms == GestureSettings().pause_hold_ms
    assert loaded.actions.left_click is Trigger.SCISSOR
    assert loaded.actions.right_click is Trigger.VERTICAL_TAP
    assert loaded.actions.drag is DragMode.INDEX_HOLD


def test_invalid_actions_fall_back_to_safe_defaults(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    raw = {
        "actions": {
            "left_click": "desconocido",
            "right_click": 42,
            "drag": "volar",
        }
    }
    path.write_text(json.dumps(raw), encoding="utf-8")
    loaded = load_config(path)
    assert loaded.actions == ActionBindings()


def test_pointer_settings_sanitization() -> None:
    bad = PointerSettings(active_x_min=-1, active_x_max=5, active_y_min=0.3, active_y_max=0.31)
    clean = bad.sanitized()
    assert clean.active_x_min == 0.0
    assert clean.active_x_max == 1.0
    assert clean.active_region == (0.0, 0.14, 1.0, 0.78)
    with_region = clean.with_region((0.2, 0.3, 0.7, 0.8))
    assert with_region.active_region == (0.2, 0.3, 0.7, 0.8)
    assert with_region.smoothing == clean.smoothing
    assert with_region.stabilization == clean.stabilization


def test_pointer_region_accepts_small_zone_anywhere() -> None:
    base = PointerSettings()
    # Zona mínima del 5 % en la esquina inferior derecha (0 a 100 % permitido).
    corner = base.with_region((0.95, 0.95, 1.0, 1.0)).sanitized()
    assert corner.active_region == (0.95, 0.95, 1.0, 1.0)
    # Zona pequeña pero válida en el centro.
    small = base.with_region((0.4, 0.4, 0.45, 0.45)).sanitized()
    assert small.active_region == (0.4, 0.4, 0.45, 0.45)
    # Menos del 5 % se restablece por eje a la zona por defecto.
    too_small = base.with_region((0.4, 0.4, 0.439, 0.6)).sanitized()
    assert too_small.active_region == (0.18, 0.4, 0.82, 0.6)
    # Fuera de rango se recorta a [0, 1].
    clamped = base.with_region((-0.2, -0.5, 1.3, 1.2)).sanitized()
    assert clamped.active_region == (0.0, 0.0, 1.0, 1.0)


def test_camera_settings_are_clamped() -> None:
    cam = CameraSettings(index=-1, width=10, height=99999, fps=1).sanitized()
    assert (cam.index, cam.width, cam.height, cam.fps) == (0, 320, 2160, 10)
