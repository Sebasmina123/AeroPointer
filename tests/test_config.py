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


def test_defaults_are_safe() -> None:
    config = AppConfig()
    assert config.start_in_simulation is True
    assert config.show_hud is True
    assert config.camera == CameraSettings()
    assert config.pointer.active_region == (0.18, 0.14, 0.82, 0.78)
    assert config.pointer.smoothing == 50
    assert config.gesture == GestureSettings()


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "config.json"
    config = AppConfig(show_hud=False)
    config.pointer.smoothing = 80
    config.pointer = config.pointer.with_region((0.1, 0.2, 0.9, 0.8))
    config.gesture = replace(config.gesture, scroll_gain=25.0)
    config.camera.width = 1920
    saved = save_config(config, path)
    assert saved == path
    assert path.exists()

    loaded = load_config(path)
    assert loaded.show_hud is False
    assert loaded.pointer.smoothing == 80
    assert loaded.pointer.active_region == (0.1, 0.2, 0.9, 0.8)
    assert loaded.gesture.scroll_gain == 25.0
    assert loaded.camera.width == 1920
    assert not path.with_suffix(".json.tmp").exists()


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
        "show_hud": False,
        "camera": {"index": -4, "width": 99999, "height": "grande", "fps": 500},
        "pointer": {
            "active_x_min": 0.5,
            "active_x_max": 0.52,
            "active_y_min": -3,
            "active_y_max": 4,
            "smoothing": 900,
            "output_smoothing_ms": -10,
        },
        "gesture": {"pinch_enter": 0.9, "pinch_exit": 0.01, "pause_hold_ms": 5, "scroll_gain": "x"},
    }
    path.write_text(json.dumps(raw), encoding="utf-8")
    loaded = load_config(path)
    assert loaded.camera.index == 0
    assert loaded.camera.width == 3840
    assert loaded.camera.height == CameraSettings().height
    assert loaded.camera.fps == 60
    # Un ancho de zona activa demasiado pequeño se restablece a los valores por defecto.
    # X se restablece a la zona por defecto; Y queda en el rango v?lido [0.02, 0.98].
    assert loaded.pointer.active_region == (0.18, 0.02, 0.82, 0.98)
    assert loaded.pointer.smoothing == 100
    assert loaded.pointer.output_smoothing_ms == 0
    assert loaded.gesture.pinch_enter == 0.60
    assert loaded.gesture.pinch_exit > loaded.gesture.pinch_enter
    assert loaded.gesture.pause_hold_ms == 200
    assert loaded.gesture.scroll_gain == GestureSettings().scroll_gain


def test_pointer_settings_sanitization() -> None:
    bad = PointerSettings(active_x_min=-1, active_x_max=5, active_y_min=0.3, active_y_max=0.31)
    clean = bad.sanitized()
    assert clean.active_x_min == 0.02
    assert clean.active_x_max == 0.98
    assert clean.active_region == (0.02, 0.14, 0.98, 0.78)
    with_region = clean.with_region((0.2, 0.3, 0.7, 0.8))
    assert with_region.active_region == (0.2, 0.3, 0.7, 0.8)
    assert with_region.smoothing == clean.smoothing


def test_camera_settings_are_clamped() -> None:
    cam = CameraSettings(index=-1, width=10, height=99999, fps=1).sanitized()
    assert (cam.index, cam.width, cam.height, cam.fps) == (0, 320, 2160, 10)
