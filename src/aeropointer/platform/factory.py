"""Fábricas de backend de mouse y atajo global según el sistema operativo."""

from __future__ import annotations

import sys
from collections.abc import Callable

from aeropointer.platform.base import MouseBackend
from aeropointer.platform.hotkey import HotkeyPoller as HotkeyPoller
from aeropointer.platform.hotkey import NullHotkey, create_hotkey_poller


def create_backend(simulated: bool) -> MouseBackend:
    """Crea el backend simulado o el real. El real solo existe en Windows por ahora."""
    if simulated:
        from aeropointer.platform.simulation import VirtualMouseBackend

        return VirtualMouseBackend()
    if sys.platform == "win32":
        from aeropointer.platform.windows import WindowsMouseBackend

        return WindowsMouseBackend()
    raise RuntimeError("El control real del mouse solo está disponible en Windows por ahora.")


def create_emergency_hotkey(on_press: Callable[[], None]) -> HotkeyPoller:
    if sys.platform == "win32":
        return create_hotkey_poller(on_press)
    return NullHotkey()


__all__ = ["MouseBackend", "create_backend", "create_emergency_hotkey"]
