"""Backend real para Windows usando ``SendInput`` (sin dependencias externas)."""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

from aeropointer.core.types import Button
from aeropointer.platform.base import MouseBackend, ScreenRect

if sys.platform != "win32":  # pragma: no cover - módulo específico de Windows
    raise RuntimeError("aeropointer.platform.windows solo funciona en Windows")

logger = logging.getLogger(__name__)

ULONG_PTR = ctypes.c_size_t
INPUT_MOUSE = 0

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
WHEEL_DELTA = 120

_BUTTON_FLAGS: dict[Button, tuple[int, int]] = {
    Button.LEFT: (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    Button.RIGHT: (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    Button.MIDDLE: (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
_user32.SendInput.restype = wintypes.UINT
_user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
_user32.GetSystemMetrics.restype = ctypes.c_int
_user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
_user32.GetCursorPos.restype = wintypes.BOOL


def to_absolute(x: int, y: int, rect: ScreenRect) -> tuple[int, int]:
    """Convierte píxeles de pantalla a la escala absoluta 0..65535 de SendInput."""
    width = max(rect.width - 1, 1)
    height = max(rect.height - 1, 1)
    nx = round((x - rect.left) * 65535 / width)
    ny = round((y - rect.top) * 65535 / height)
    return max(0, min(65535, nx)), max(0, min(65535, ny))


def enable_dpi_awareness() -> None:
    """Declara el proceso consciente del DPI para que SendInput use píxeles físicos."""
    try:
        _user32.SetProcessDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
        _user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        if _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        shcore = ctypes.WinDLL("shcore")
        shcore.SetProcessDpiAwareness.argtypes = (ctypes.c_int,)
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        logger.debug("No se pudo activar DPI awareness", exc_info=True)


class WindowsMouseBackend(MouseBackend):
    """Inyecta eventos de mouse en Windows con ``SendInput``."""

    name = "windows"
    simulated = False

    def __init__(self) -> None:
        self._screen = ScreenRect(
            left=0,
            top=0,
            width=max(_user32.GetSystemMetrics(0), 1),
            height=max(_user32.GetSystemMetrics(1), 1),
        )
        self._send_failures = 0

    def screen_rect(self) -> ScreenRect:
        return self._screen

    def cursor_position(self) -> tuple[int, int]:
        point = wintypes.POINT()
        if not _user32.GetCursorPos(ctypes.byref(point)):
            return self._screen.width // 2, self._screen.height // 2
        return int(point.x), int(point.y)

    def _send_mouse(self, flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> None:
        event = INPUT()
        event.type = INPUT_MOUSE
        event.mi.dx = dx
        event.mi.dy = dy
        event.mi.mouseData = data & 0xFFFFFFFF
        event.mi.dwFlags = flags
        event.mi.time = 0
        event.mi.dwExtraInfo = 0
        sent = _user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(INPUT))
        if sent != 1:
            self._send_failures += 1
            if self._send_failures in (1, 100) or self._send_failures % 1000 == 0:
                logger.warning(
                    "SendInput no pudo inyectar el evento (fallo #%d, error %d)",
                    self._send_failures,
                    ctypes.get_last_error(),
                )

    def move_to(self, x: int, y: int) -> None:
        ax, ay = to_absolute(x, y, self._screen)
        self._send_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, dx=ax, dy=ay)

    def button_down(self, button: Button) -> None:
        self._send_mouse(_BUTTON_FLAGS[button][0])

    def button_up(self, button: Button) -> None:
        self._send_mouse(_BUTTON_FLAGS[button][1])

    def click(self, button: Button) -> None:
        down, up = _BUTTON_FLAGS[button]
        self._send_mouse(down)
        self._send_mouse(up)

    def scroll(self, dx: int, dy: int) -> None:
        if dy:
            self._send_mouse(MOUSEEVENTF_WHEEL, data=dy * WHEEL_DELTA)
        if dx:
            self._send_mouse(MOUSEEVENTF_HWHEEL, data=dx * WHEEL_DELTA)

    def release_all(self) -> None:
        for _down_flag, up_flag in _BUTTON_FLAGS.values():
            self._send_mouse(up_flag)

    def close(self) -> None:
        self.release_all()
