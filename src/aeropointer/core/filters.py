"""Filtros de suavizado para la señal del puntero.

Se implementa el filtro *One Euro* (Casiez et al.): poca latencia a velocidades
altas y mucho suavizado cuando la mano está casi quieta, justo lo que necesita
un puntero controlado con la mano en el aire.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


def _alpha(cutoff_hz: float, dt: float) -> float:
    tau = 1.0 / (2.0 * math.pi * max(cutoff_hz, 1e-6))
    return 1.0 / (1.0 + tau / dt)


@dataclass(slots=True)
class _LowPass:
    initialized: bool = False
    value: float = 0.0

    def filter(self, x: float, alpha: float) -> float:
        if not self.initialized:
            self.initialized = True
            self.value = x
        else:
            self.value = alpha * x + (1.0 - alpha) * self.value
        return self.value

    def reset(self) -> None:
        self.initialized = False
        self.value = 0.0


class OneEuroFilter:
    """Filtro One Euro para una señal escalar muestreada a intervalos irregulares."""

    def __init__(self, min_cutoff: float = 1.4, beta: float = 0.9, d_cutoff: float = 1.0) -> None:
        if min_cutoff <= 0:
            raise ValueError("min_cutoff debe ser positivo")
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self._x = _LowPass()
        self._dx = _LowPass()
        self._prev_raw: float | None = None
        self._prev_time: float | None = None

    def reset(self) -> None:
        self._x.reset()
        self._dx.reset()
        self._prev_raw = None
        self._prev_time = None

    def filter(self, value: float, timestamp: float) -> float:
        """Filtra ``value`` en el instante ``timestamp`` (segundos monótonos)."""
        if self._prev_time is None or self._prev_raw is None:
            self._prev_time = timestamp
            self._prev_raw = value
            self._dx.filter(0.0, 1.0)
            return self._x.filter(value, 1.0)

        dt = timestamp - self._prev_time
        if dt <= 0:
            # Misma marca de tiempo o reloj invertido: mantenemos el estado.
            return self._x.value
        dt = min(dt, 0.25)
        self._prev_time = timestamp

        raw_derivative = (value - self._prev_raw) / dt
        self._prev_raw = value
        edx = self._dx.filter(raw_derivative, _alpha(self.d_cutoff, dt))
        cutoff = self.min_cutoff + self.beta * abs(edx)
        return self._x.filter(value, _alpha(cutoff, dt))


class OneEuroAxis:
    """One Euro aplicado a dos ejes (x, y)."""

    def __init__(self, min_cutoff: float = 1.4, beta: float = 0.9, d_cutoff: float = 1.0) -> None:
        self.x = OneEuroFilter(min_cutoff, beta, d_cutoff)
        self.y = OneEuroFilter(min_cutoff, beta, d_cutoff)

    def reset(self) -> None:
        self.x.reset()
        self.y.reset()

    def filter(self, x: float, y: float, timestamp: float) -> tuple[float, float]:
        return self.x.filter(x, timestamp), self.y.filter(y, timestamp)
