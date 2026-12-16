"""Backend simulado: reproduce la API del mouse sin tocar el puntero real."""

from __future__ import annotations

import threading
from collections import deque

from aeropointer.core.types import Button
from aeropointer.platform.base import MouseBackend, ScreenRect


class VirtualMouseBackend(MouseBackend):
    """Mouse virtual en una pantalla de tamaño configurable.

    Registra las últimas acciones para depuración y pruebas; nunca llama a
    APIs del sistema operativo.
    """

    name = "simulation"
    simulated = True

    def __init__(
        self,
        screen: ScreenRect | None = None,
        initial_cursor: tuple[int, int] | None = None,
        history_size: int = 200,
    ) -> None:
        self._screen = screen or ScreenRect()
        self._lock = threading.Lock()
        if initial_cursor is None:
            s = self._screen
            initial_cursor = (s.left + s.width // 2, s.top + s.height // 2)
        self._x, self._y = self._clamp(*initial_cursor)
        self._buttons_down: set[Button] = set()
        self.history: deque[tuple[object, ...]] = deque(maxlen=history_size)
        self.move_count = 0
        self.typed_text = ""

    def _clamp(self, x: int, y: int) -> tuple[int, int]:
        s = self._screen
        max_x = s.left + max(s.width - 1, 0)
        max_y = s.top + max(s.height - 1, 0)
        return max(s.left, min(max_x, int(x))), max(s.top, min(max_y, int(y)))

    def screen_rect(self) -> ScreenRect:
        return self._screen

    def cursor_position(self) -> tuple[int, int]:
        with self._lock:
            return self._x, self._y

    def move_to(self, x: int, y: int) -> None:
        with self._lock:
            cx, cy = self._clamp(x, y)
            changed = (cx, cy) != (self._x, self._y)
            self._x, self._y = cx, cy
            if changed:
                self.move_count += 1
                self.history.append(("move", cx, cy))

    def button_down(self, button: Button) -> None:
        with self._lock:
            self._buttons_down.add(button)
            self.history.append(("down", button))

    def button_up(self, button: Button) -> None:
        with self._lock:
            self._buttons_down.discard(button)
            self.history.append(("up", button))

    def button_is_down(self, button: Button) -> bool:
        with self._lock:
            return button in self._buttons_down

    def scroll(self, dx: int, dy: int) -> None:
        with self._lock:
            self.history.append(("scroll", dx, dy))

    def type_text(self, text: str) -> None:
        with self._lock:
            self.typed_text += text
            self.history.append(("type", text))

    def press_key(self, key: str) -> None:
        with self._lock:
            self.history.append(("key", key))
            if key == "backspace" and self.typed_text:
                self.typed_text = self.typed_text[:-1]
            elif key == "enter":
                self.typed_text += "\n"
            elif key == "tab":
                self.typed_text += "\t"

    def release_all(self) -> None:
        with self._lock:
            for button in list(self._buttons_down):
                self._buttons_down.discard(button)
                self.history.append(("up", button))

    def close(self) -> None:
        self.release_all()
