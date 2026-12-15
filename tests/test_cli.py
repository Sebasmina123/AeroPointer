from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

import pytest

from aeropointer import __version__, cli
from aeropointer.vision import model as model_module


def test_main_without_command_opens_the_gui(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[bool] = []

    def fake_run_gui(verbose: bool = False) -> int:
        calls.append(verbose)
        return 0

    monkeypatch.setattr("aeropointer.app.run_gui", fake_run_gui)
    assert cli.main([]) == 0
    assert cli.main(["run", "--verbose"]) == 0
    assert calls == [False, True]


def test_main_routes_doctor_and_download(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(cli, "run_doctor", lambda: calls.append("doctor") or 0)
    monkeypatch.setattr(cli, "run_download_model", lambda: calls.append("download-model") or 0)
    assert cli.main(["doctor"]) == 0
    assert cli.main(["download-model"]) == 0
    assert calls == ["doctor", "download-model"]


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--version"])
    assert excinfo.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_download_model_success(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "source.task"
    content = b"modelo-de-prueba" * 500
    source.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    target = tmp_path / "models" / "hand_landmarker.task"
    original = model_module.ensure_model

    def fake_ensure_model(
        destination: Path | None = None,
        progress: Callable[[int, int], None] | None = None,
    ) -> Path:
        return original(
            destination=destination,
            progress=progress,
            url=source.as_uri(),
            expected_sha256=digest,
        )

    monkeypatch.setattr(model_module, "ensure_model", fake_ensure_model)
    monkeypatch.setattr(model_module, "default_model_path", lambda: target)

    assert cli.run_download_model() == 0
    assert target.read_bytes() == content
    out = capsys.readouterr().out
    assert "Modelo listo" in out or "verificado" in out


def test_download_model_reports_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "models" / "hand_landmarker.task"
    original = model_module.ensure_model

    def fake_ensure_model(
        destination: Path | None = None,
        progress: Callable[[int, int], None] | None = None,
    ) -> Path:
        return original(
            destination=destination,
            progress=progress,
            url="file:///no/existe/modelo.task",
            expected_sha256="0" * 64,
        )

    monkeypatch.setattr(model_module, "ensure_model", fake_ensure_model)
    monkeypatch.setattr(model_module, "default_model_path", lambda: target)

    assert cli.run_download_model() == 1
    assert "FALLO" in capsys.readouterr().out
    assert not target.exists()


def test_doctor_checks_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_check_camera", lambda: True)
    monkeypatch.setattr(model_module, "default_model_path", lambda: tmp_path / "missing.task")
    from aeropointer.config import config_path as real_config_path

    monkeypatch.setattr("aeropointer.config.config_path", lambda: tmp_path / "config.json")
    _ = real_config_path

    # run_doctor importa las funciones dentro de la función: parcheamos el módulo real.
    assert cli.run_doctor() == 0
    out = capsys.readouterr().out
    assert "AeroPointer" in out
    assert "Diagnóstico completado" in out
    assert "Modelo" in out
