from __future__ import annotations

import sys
import threading
import time

import pytest

from aeropointer.core.types import Button
from aeropointer.platform.base import ScreenRect
from aeropointer.platform.hotkey import NullHotkey, PollingHotkey
from aeropointer.platform.simulation import VirtualMouseBackend


def wait_until(condition: object, timeout: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():  # type: ignore[operator]
            return True
        time.sleep(0.004)
    return condition()  # type: ignore[operator]


# ------------------------------------------------------------------ simulación
def test_virtual_backend_clamps_and_tracks_buttons() -> None:
    backend = VirtualMouseBackend(ScreenRect(100, 50, 800, 600))
    assert backend.cursor_position() == (500, 350)
    backend.move_to(-100, 9999)
    assert backend.cursor_position() == (100, 649)
    backend.move_to(899, 50)
    assert backend.cursor_position() == (899, 50)
    assert backend.move_count == 2

    backend.button_down(Button.LEFT)
    backend.button_down(Button.RIGHT)
    assert backend.button_is_down(Button.LEFT)
    backend.release_all()
    assert not backend.button_is_down(Button.LEFT)
    assert not backend.button_is_down(Button.RIGHT)
    backend.click(Button.MIDDLE)
    backend.scroll(0, -3)
    assert ("scroll", 0, -3) in backend.history
    assert backend.simulated is True


def test_virtual_backend_types_text_and_special_keys() -> None:
    backend = VirtualMouseBackend()
    backend.type_text("Hola")
    backend.press_key("enter")
    backend.type_text("ñ")
    backend.press_key("backspace")
    backend.press_key("tab")
    assert backend.typed_text == "Hola\n\t"
    assert ("type", "Hola") in backend.history
    assert ("key", "backspace") in backend.history


def test_virtual_backend_default_screen_and_initial_cursor() -> None:
    backend = VirtualMouseBackend()
    assert backend.screen_rect() == ScreenRect(0, 0, 1920, 1080)
    assert backend.cursor_position() == (960, 540)
    backend = VirtualMouseBackend(initial_cursor=(10**6, -50))
    assert backend.cursor_position() == (1919, 0)


# ------------------------------------------------------------------ atajo global
def test_polling_hotkey_fires_once_per_press() -> None:
    pressed = threading.Event()
    calls: list[float] = []
    poller = PollingHotkey(
        is_pressed=pressed.is_set,
        on_press=lambda: calls.append(time.monotonic()),
        interval=0.005,
    )
    poller.start()
    try:
        pressed.set()
        assert wait_until(lambda: len(calls) == 1)
        time.sleep(0.04)
        assert len(calls) == 1  # mantener pulsado no repite
        pressed.clear()
        time.sleep(0.03)
        pressed.set()
        assert wait_until(lambda: len(calls) == 2)
    finally:
        poller.stop()


def test_polling_hotkey_survives_callback_errors() -> None:
    pressed = threading.Event()
    calls = 0

    def flaky() -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("fallo simulado")

    poller = PollingHotkey(pressed.is_set, flaky, interval=0.005)
    poller.start()
    try:
        pressed.set()
        assert wait_until(lambda: calls == 1)
        time.sleep(0.03)
        pressed.clear()
        time.sleep(0.02)
        pressed.set()
        assert wait_until(lambda: calls == 2)
    finally:
        poller.stop()


def test_polling_hotkey_start_stop_are_idempotent() -> None:
    poller = PollingHotkey(lambda: False, lambda: None, interval=0.005)
    poller.start()
    poller.start()
    poller.stop()
    poller.stop()
    NullHotkey().start()
    NullHotkey().stop()


# ------------------------------------------------------------------ Windows
@pytest.mark.skipif(sys.platform != "win32", reason="Solo Windows")
def test_windows_to_absolute_edges() -> None:
    from aeropointer.platform.windows import to_absolute

    rect = ScreenRect(0, 0, 1920, 1080)
    assert to_absolute(0, 0, rect) == (0, 0)
    assert to_absolute(1919, 1079, rect) == (65535, 65535)
    mid = to_absolute(960, 540, rect)
    assert 32700 <= mid[0] <= 32840
    assert 32700 <= mid[1] <= 32840
    clamped = to_absolute(-500, 5000, rect)
    assert clamped == (0, 65535)


@pytest.mark.skipif(sys.platform != "win32", reason="Solo Windows")
def test_windows_backend_queries_screen_and_cursor_safely() -> None:
    from aeropointer.platform.windows import WindowsMouseBackend

    backend = WindowsMouseBackend()
    rect = backend.screen_rect()
    assert rect.width > 0 and rect.height > 0
    x, y = backend.cursor_position()
    assert 0 <= x <= 20000
    assert 0 <= y <= 20000
    # No llamamos a move_to/click para no interferir con el mouse del usuario.
