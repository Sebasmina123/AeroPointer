from __future__ import annotations

import random

import pytest

from aeropointer.core.filters import OneEuroAxis, OneEuroFilter


def test_first_sample_passes_through_and_keeps_value_with_same_timestamp() -> None:
    f = OneEuroFilter()
    assert f.filter(0.25, 1.0) == 0.25
    assert f.filter(0.9, 1.0) == 0.25
    assert f.filter(0.9, 0.5) == 0.25  # reloj invertido: no cambia


def test_reduces_high_frequency_noise() -> None:
    random.seed(7)
    f = OneEuroFilter(min_cutoff=1.0, beta=0.0)
    t = 0.0
    raw: list[float] = []
    out: list[float] = []
    for i in range(120):
        t = i / 60.0
        noisy = 0.5 + random.uniform(-0.05, 0.05)
        raw.append(noisy)
        out.append(f.filter(noisy, t))
    raw_tail = raw[30:]
    out_tail = out[30:]
    raw_var = sum((x - sum(raw_tail) / len(raw_tail)) ** 2 for x in raw_tail) / len(raw_tail)
    out_var = sum((x - sum(out_tail) / len(out_tail)) ** 2 for x in out_tail) / len(out_tail)
    assert out_var < raw_var * 0.5


def test_tracks_fast_movement_with_small_lag() -> None:
    f = OneEuroFilter(min_cutoff=1.5, beta=3.0)
    value = 0.0
    for i in range(40):
        value = min(1.0, value + 0.025)
        out = f.filter(value, i / 60.0)
    # A velocidad alta el filtro debe acercarse bastante al valor real.
    assert out == pytest.approx(value, abs=0.06)


def test_reset_forgets_history() -> None:
    f = OneEuroFilter()
    f.filter(0.0, 0.0)
    for i in range(1, 30):
        f.filter(1.0, i / 60.0)
    f.reset()
    assert f.filter(0.2, 1.0) == 0.2


def test_axis_filters_both_coordinates() -> None:
    axis = OneEuroAxis()
    x, y = axis.filter(0.1, 0.9, 0.0)
    assert (x, y) == (0.1, 0.9)
    axis.reset()
    assert axis.filter(0.4, 0.6, 1.0) == (0.4, 0.6)


def test_rejects_invalid_cutoff() -> None:
    with pytest.raises(ValueError):
        OneEuroFilter(min_cutoff=0.0)
