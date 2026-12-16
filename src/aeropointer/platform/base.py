"""Contrato común para los backends de mouse (real o simulado)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from aeropointer.core.types import Button


@dataclass(frozen=True, slots=True)
class ScreenRect:
    left: int = 0
    top: int = 0
    width: int = 1920
    height: int = 1080


class MouseBackend(ABC):
    """Interfaz de bajo nivel para mover el puntero y pulsar botones."""

    name: str = "base"
    simulated: bool = False

    @abstractmethod
    def screen_rect(self) -> ScreenRect: ...

    @abstractmethod
    def cursor_position(self) -> tuple[int, int]: ...

    @abstractmethod
    def move_to(self, x: int, y: int) -> None: ...

    @abstractmethod
    def button_down(self, button: Button) -> None: ...

    @abstractmethod
    def button_up(self, button: Button) -> None: ...

    def click(self, button: Button) -> None:
        self.button_down(button)
        self.button_up(button)

    @abstractmethod
    def scroll(self, dx: int, dy: int) -> None: ...

    def type_text(self, text: str) -> None:
        """Escribe texto (teclado en pantalla). Por defecto no hace nada."""
        return None

    def press_key(self, key: str) -> None:
        """Pulsa una tecla especial por nombre. Por defecto no hace nada."""
        return None

    def release_all(self) -> None:
        for button in (Button.LEFT, Button.RIGHT, Button.MIDDLE):
            self.button_up(button)

    def close(self) -> None:
        self.release_all()
