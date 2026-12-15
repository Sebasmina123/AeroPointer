from __future__ import annotations

import time
from collections.abc import Callable

import pytest

from aeropointer.core.types import Button
from aeropointer.platform.base import ScreenRect
from aeropointer.platform.simulation import VirtualMouseBackend
from aeropointer.runtime.pointer import PointerMapper, PointerOutput


def wait_until(condition: Callable[[], bool], timeout: float = 1.5) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.004)
    return condition()


# ------------------------------------------------------------------ PointerMapper
def test_mapper_maps_active_region_to_full_screen() -> None:
    mapper = PointerMapper(region=(0.2, 0.1, 0.8, 0.7), smoothing=50)
    assert mapper.to_screen_fraction(0.5, 0.4) == pytest.approx((0.5, 0.5))
    assert mapper.to_screen_fraction(0.2, 0.1) == pytest.approx((0.0, 0.0))
    assert mapper.to_screen_fraction(0.8, 0.7) == pytest.approx((1.0, 1.0))


def test_mapper_clamps_to_active_region() -> None:
    mapper = PointerMapper(region=(0.2, 0.1, 0.8, 0.7))
    assert mapper.to_screen_fraction(0.0, -1.0) == (0.0, 0.0)
    assert mapper.to_screen_fraction(1.0, 2.0) == (1.0, 1.0)


def test_mapper_first_sample_is_immediate_and_smoothing_adds_inertia() -> None:
    fast = PointerMapper(region=(0.0, 0.0, 1.0, 1.0), smoothing=0)
    slow = PointerMapper(region=(0.0, 0.0, 1.0, 1.0), smoothing=100)
    assert fast.map(0.2, 0.2, 0.0) == pytest.approx((0.2, 0.2))
    assert slow.map(0.2, 0.2, 0.0) == pytest.approx((0.2, 0.2))

    fast_x, fast_y = fast.map(0.8, 0.8, 0.05)
    slow_x, slow_y = slow.map(0.8, 0.8, 0.05)
    assert fast_x > slow_x
    assert fast_y > slow_y
    assert slow_x >= 0.2


def test_mapper_reset_makes_next_sample_immediate() -> None:
    mapper = PointerMapper(region=(0.0, 0.0, 1.0, 1.0), smoothing=100)
    mapper.map(0.1, 0.1, 0.0)
    for i in range(1, 20):
        mapper.map(0.9, 0.9, i / 30)
    mapper.reset()
    assert mapper.map(0.3, 0.4, 2.0) == pytest.approx((0.3, 0.4))


def test_mapper_handles_degenerate_region() -> None:
    mapper = PointerMapper(region=(0.5, 0.5, 0.5, 0.5))
    assert mapper.to_screen_fraction(0.5, 0.5) == (0.0, 0.0)


def test_mapper_stabilization_suppresses_rest_jitter() -> None:
    raw = PointerMapper(region=(0.0, 0.0, 1.0, 1.0), smoothing=50, stabilization=0)
    stable = PointerMapper(region=(0.0, 0.0, 1.0, 1.0), smoothing=50, stabilization=60)
    pattern = (0.0, 0.004, -0.003, 0.003, -0.004, 0.002, -0.002, 0.0)
    raw_xs: list[float] = []
    stable_xs: list[float] = []
    for i in range(90):
        offset = pattern[i % len(pattern)]
        t = i / 30.0
        raw_xs.append(raw.map(0.5 + offset, 0.5 + offset * 0.5, t)[0])
        stable_xs.append(stable.map(0.5 + offset, 0.5 + offset * 0.5, t)[0])
    raw_range = max(raw_xs[10:]) - min(raw_xs[10:])
    stable_range = max(stable_xs[10:]) - min(stable_xs[10:])
    assert raw_range > 0.0005
    assert stable_range < raw_range * 0.25


def test_mapper_stabilization_follows_movement_and_settles_exactly() -> None:
    mapper = PointerMapper(region=(0.0, 0.0, 1.0, 1.0), smoothing=50, stabilization=80)
    # Movimiento progresivo: debe seguir al objetivo con un retraso acotado.
    for i in range(60):
        x = 0.2 + 0.6 * (i / 59.0)
        mapper.map(x, 0.5, i / 30.0)
    followed = mapper.map(0.8, 0.5, 60 / 30.0)
    assert followed[0] > 0.75
    # Al quedarse quieto la señal (o la mano perfectamente estable), converge
    # exactamente al objetivo en lugar de quedarse a una banda muerta.
    final = (0.0, 0.0)
    for i in range(120):
        final = mapper.map(0.8, 0.5, 2.0 + i / 60.0)
    assert final == pytest.approx((0.8, 0.5), abs=1e-3)


def test_mapper_set_settings_updates_stabilization_without_reset_call() -> None:
    mapper = PointerMapper(region=(0.0, 0.0, 1.0, 1.0), smoothing=50, stabilization=0)
    mapper.map(0.5, 0.5, 0.0)
    mapper.set_settings((0.0, 0.0, 1.0, 1.0), 50, 100)
    first = mapper.map(0.5, 0.5, 0.03)
    # Tras cambiar ajustes, la primera muestra vuelve a ser inmediata.
    assert first == pytest.approx((0.5, 0.5))


# ------------------------------------------------------------------ PointerOutput
def make_output(**kwargs: object) -> tuple[PointerOutput, VirtualMouseBackend]:
    backend = VirtualMouseBackend(ScreenRect(0, 0, 1000, 500), initial_cursor=(500, 250))
    output = PointerOutput(backend, **kwargs)  # type: ignore[arg-type]
    return output, backend


def test_output_starts_at_backend_cursor() -> None:
    output, _ = make_output()
    assert output.current_position() == pytest.approx((500 / 999, 250 / 499))
    assert output.simulated is True
    assert output.backend_name == "simulation"


def test_output_interpolates_towards_target_and_reaches_it() -> None:
    output, backend = make_output(smooth_ms=18, rate_hz=120)
    output.start()
    try:
        output.set_target(1.0, 1.0)
        assert wait_until(
            lambda: backend.cursor_position() == (999, 499)
            and output.current_position() == pytest.approx((1.0, 1.0))
        )
        # Debe haber pasado por posiciones intermedias (no un salto seco).
        positions = [h[1:] for h in backend.history if h[0] == "move"]
        assert len(positions) >= 3
        xs = [p[0] for p in positions]
        assert xs == sorted(xs)
        assert positions[-1] == (999, 499)
        assert output.current_position() == pytest.approx((1.0, 1.0))
    finally:
        output.close()


def test_output_zero_smoothing_jumps_directly() -> None:
    output, backend = make_output(smooth_ms=0, rate_hz=120)
    output.start()
    try:
        output.set_target(0.0, 0.0)
        assert wait_until(lambda: backend.cursor_position() == (0, 0))
        moves = [h for h in backend.history if h[0] == "move"]
        assert len(moves) == 1
    finally:
        output.close()


def test_buttons_and_click_snap_to_target() -> None:
    output, backend = make_output()
    output.set_target(0.25, 0.75)
    output.button_down(Button.LEFT)
    assert backend.cursor_position() == (round(0.25 * 999), round(0.75 * 499))
    assert backend.button_is_down(Button.LEFT)
    output.button_up(Button.LEFT)
    assert not backend.button_is_down(Button.LEFT)

    output.set_target(0.5, 0.5)
    output.click(Button.RIGHT)
    kinds = [h[:2] for h in backend.history]
    assert ("down", Button.RIGHT) in kinds
    assert ("up", Button.RIGHT) in kinds
    # El clic derecho también fija el cursor en el objetivo antes de pulsar.
    history = list(backend.history)
    right_index = kinds.index(("down", Button.RIGHT))
    moves_before = [h for h in history[:right_index] if h[0] == "move"]
    assert moves_before[-1][1:] == (500, 250)
    output.close()


def test_scroll_and_release_all() -> None:
    output, backend = make_output()
    output.button_down(Button.LEFT)
    output.button_down(Button.MIDDLE)
    output.scroll(0, 2)
    output.release_all()
    assert not backend.button_is_down(Button.LEFT)
    assert not backend.button_is_down(Button.MIDDLE)
    assert ("scroll", 0, 2) in backend.history
    output.close()


def test_replace_backend_swaps_and_resets_to_new_cursor() -> None:
    output, first = make_output(smooth_ms=5, rate_hz=120)
    output.start()
    try:
        output.set_target(0.0, 0.0)
        assert wait_until(lambda: first.cursor_position() == (0, 0))

        second = VirtualMouseBackend(ScreenRect(0, 0, 1000, 500), initial_cursor=(300, 100))
        output.replace_backend(second)
        assert output.current_position() == pytest.approx((300 / 999, 100 / 499))
        assert output.simulated is True

        output.set_target(1.0, 1.0)
        assert wait_until(lambda: second.cursor_position() == (999, 499))
        # El backend antiguo ya no recibe movimiento.
        assert first.cursor_position() == (0, 0)
    finally:
        output.close()


def test_output_clamps_targets_to_unit_square() -> None:
    output, backend = make_output(smooth_ms=0, rate_hz=120)
    output.start()
    try:
        output.set_target(-5.0, 9.0)
        assert wait_until(lambda: backend.cursor_position() == (0, 499))
    finally:
        output.close()


def test_output_set_smoothing_changes_behaviour() -> None:
    output, backend = make_output(smooth_ms=40, rate_hz=120)
    output.set_smoothing(0)
    output.start()
    try:
        output.set_target(0.0, 0.0)
        assert wait_until(lambda: backend.cursor_position() == (0, 0))
    finally:
        output.close()


def test_button_release_does_not_jump_or_add_inertia() -> None:
    output, backend = make_output(smooth_ms=40, rate_hz=120)
    try:
        output.set_target(0.2, 0.2)
        output.button_down(Button.LEFT)
        start = output.current_position()
        assert start == pytest.approx((0.2, 0.2))
        # Mientras el botón está pulsado el objetivo avanza, pero al soltarlo
        # no debe haber un salto ni un cambio brusco de posición.
        output.set_target(0.6, 0.6)
        output.button_up(Button.LEFT)
        assert output.current_position() == pytest.approx(start)
        assert output.target_position() == pytest.approx((0.6, 0.6))
        assert backend.cursor_position() == (round(0.2 * 999), round(0.2 * 499))
    finally:
        output.close()
