from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from aeropointer.vision.model import ModelError, default_model_path, ensure_model, sha256_of


def fake_model(tmp_path: Path, content: bytes = b"modelo-de-prueba" * 100) -> tuple[Path, str]:
    source = tmp_path / "source.task"
    source.write_bytes(content)
    return source, hashlib.sha256(content).hexdigest()


def test_existing_valid_model_is_used_without_download(tmp_path: Path) -> None:
    target = tmp_path / "models" / "hand_landmarker.task"
    target.parent.mkdir()
    target.write_bytes(b"contenido-valido")
    digest = sha256_of(target)
    calls: list[tuple[int, int]] = []
    result = ensure_model(
        destination=target,
        expected_sha256=digest,
        progress=lambda r, t: calls.append((r, t)),
        url="file:///ruta/que/no/existe",
    )
    assert result == target
    assert calls == []


def test_downloads_from_url_and_verifies_hash(tmp_path: Path) -> None:
    source, digest = fake_model(tmp_path)
    target = tmp_path / "models" / "hand_landmarker.task"
    progress: list[tuple[int, int]] = []
    result = ensure_model(
        destination=target,
        progress=lambda r, t: progress.append((r, t)),
        url=source.as_uri(),
        expected_sha256=digest,
    )
    assert result == target
    assert target.read_bytes() == source.read_bytes()
    assert progress and progress[-1][0] == target.stat().st_size
    assert not target.with_name(target.name + ".download").exists()

    # Una segunda llamada ya no descarga ni vuelve a llamar a progress.
    progress.clear()
    ensure_model(destination=target, progress=lambda r, t: progress.append((r, t)), url=source.as_uri(), expected_sha256=digest)
    assert progress == []


def test_corrupt_existing_file_is_replaced(tmp_path: Path) -> None:
    source, digest = fake_model(tmp_path)
    target = tmp_path / "model.task"
    target.write_bytes(b"corrupto")
    ensure_model(destination=target, url=source.as_uri(), expected_sha256=digest)
    assert target.read_bytes() == source.read_bytes()


def test_hash_mismatch_raises_and_cleans_up(tmp_path: Path) -> None:
    source, _ = fake_model(tmp_path)
    target = tmp_path / "model.task"
    with pytest.raises(ModelError, match="integridad"):
        ensure_model(destination=target, url=source.as_uri(), expected_sha256="0" * 64)
    assert not target.exists()
    assert not target.with_name(target.name + ".download").exists()


def test_download_failure_raises_model_error(tmp_path: Path) -> None:
    target = tmp_path / "model.task"
    with pytest.raises(ModelError, match="descargar"):
        ensure_model(destination=target, url="file:///no/existe/modelo.task", expected_sha256="0" * 64)
    assert not target.exists()


def test_default_model_path_can_be_overridden(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("AEROPOINTER_MODEL", raising=False)
    assert default_model_path().name == "hand_landmarker.task"
    custom = tmp_path / "custom.task"
    monkeypatch.setenv("AEROPOINTER_MODEL", str(custom))
    assert default_model_path() == custom
