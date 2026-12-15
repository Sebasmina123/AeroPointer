"""Atajo global de emergencia (Ctrl+Alt+Espacio en Windows).

Se sondea el estado de las teclas con ``GetAsyncKeyState`` desde un hilo
ligero, sin instalar hooks de teclado ni pedir permisos de administrador.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from typing import Protocol

logger = logging.getLogger(__name__)


class HotkeyPoller(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...


class PollingHotkey:
    """Detector de flanco de subida sobre una función ``is_pressed``."""

    def __init__(
        self,
        is_pressed: Callable[[], bool],
        on_press: Callable[[], None],
        interval: float = 0.02,
    ) -> None:
        self._is_pressed = is_pressed
        self._on_press = on_press
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="AeroPointerHotkey", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        was_pressed = False
        while not self._stop.wait(self._interval):
            try:
                pressed = self._is_pressed()
            except Exception:  # pragma: no cover - protección defensiva
                logger.exception("Error consultando el atajo global")
                pressed = False
            if pressed and not was_pressed:
                try:
                    self._on_press()
                except Exception:  # pragma: no cover - protección defensiva
                    logger.exception("Error en el callback del atajo global")
            was_pressed = pressed

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        self._thread = None


class NullHotkey:
    """Implementación vacía para sistemas sin atajo global."""

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None


def _windows_ctrl_alt_space() -> bool:
    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    down = 0x8000
    vk_control, vk_menu, vk_space = 0x11, 0x12, 0x20
    return bool(
        user32.GetAsyncKeyState(vk_control) & down
        and user32.GetAsyncKeyState(vk_menu) & down
        and user32.GetAsyncKeyState(vk_space) & down
    )


def create_hotkey_poller(on_press: Callable[[], None]) -> HotkeyPoller:
    if sys.platform == "win32":
        return PollingHotkey(_windows_ctrl_alt_space, on_press)
    return NullHotkey()
