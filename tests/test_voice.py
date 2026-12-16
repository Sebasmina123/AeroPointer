from __future__ import annotations

import hashlib
import shutil
import time
import zipfile
from collections.abc import Callable
from pathlib import Path

from aeropointer.core.keyboard import KeyboardLanguage
from aeropointer.runtime import voice as voice_module
from aeropointer.runtime.voice import VoiceListener, ensure_voice_model, voice_code


def wait_until(condition: Callable[[], bool], timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return condition()


class FakeRecognizer:
    def __init__(self) -> None:
        self.chunks: list[bytes] = []
        self._final = False

    def accept_waveform(self, data: bytes) -> bool:
        self.chunks.append(data)
        self._final = data == b"final"
        return self._final

    def partial_result(self) -> str:
        return "ho" if self.chunks else ""

    def final_result(self) -> str:
        return "hola mundo" if self._final else "hola"


class FakeStream:
    def __init__(self, callback: Callable[[bytes], None]) -> None:
        self._callback = callback
        self.started = False
        self.closed = False

    def start(self) -> None:
        self.started = True
        self._callback(b"part")
        self._callback(b"final")

    def stop(self) -> None:
        self.started = False

    def close(self) -> None:
        self.closed = True


def test_voice_code_maps_keyboard_languages() -> None:
    assert voice_code(KeyboardLanguage.ES_ES) == "es"
    assert voice_code(KeyboardLanguage.ES_LATAM) == "es"
    assert voice_code(KeyboardLanguage.EN_US) == "en"
    assert voice_code("en_uk") == "en"


def test_voice_listener_types_final_phrases_and_updates_partial() -> None:
    texts: list[str] = []
    partials: list[str] = []
    states: list[str] = []
    recognizer = FakeRecognizer()
    stream_holder: dict[str, FakeStream] = {}

    def stream_factory(callback: Callable[[bytes], None]) -> FakeStream:
        stream = FakeStream(callback)
        stream_holder["stream"] = stream
        return stream

    listener = VoiceListener(
        on_text=texts.append,
        on_partial=partials.append,
        on_state=lambda state, _message: states.append(state),
        stream_factory=stream_factory,
        recognizer_factory=lambda _path: recognizer,
    )
    listener.start("es")
    assert wait_until(lambda: listener.state == "listening")
    assert wait_until(lambda: texts == ["hola mundo"])
    assert partials == ["ho", ""]
    assert recognizer.chunks == [b"part", b"final"]

    listener.stop(flush=False)
    assert listener.state == "off"
    assert stream_holder["stream"].closed is True
    assert "off" in states


def test_voice_listener_stop_flushes_pending_phrase() -> None:
    texts: list[str] = []
    listener = VoiceListener(
        on_text=texts.append,
        recognizer_factory=lambda _path: FakeRecognizer(),
        stream_factory=lambda callback: FakeStream(lambda data: None),
    )
    # Sin stream real: se inyecta el recognizer para probar el vaciado al parar.
    listener._recognizer = FakeRecognizer()
    listener._state = "listening"
    listener.stop(flush=True)
    assert texts == ["hola"]
    assert listener.state == "off"


def test_ensure_voice_model_extracts_and_verifies(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    source = tmp_path / "vosk-model-small-es-0.42"
    (source / "conf").mkdir(parents=True)
    (source / "conf" / "model").write_text("modelo", encoding="utf-8")
    archive = tmp_path / "model.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.write(source / "conf" / "model", "vosk-model-small-es-0.42/conf/model")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    prepared = tmp_path / "prepared.zip"
    shutil.copyfile(archive, prepared)

    def fake_download(url: str, destination: Path, progress) -> str:  # type: ignore[no-untyped-def]
        shutil.copyfile(prepared, destination)
        return digest

    monkeypatch.setattr(
        voice_module,
        "VOICE_MODELS",
        {"es": voice_module._ModelInfo("https://example.invalid/model.zip", digest)},
    )
    monkeypatch.setattr(voice_module, "_download", fake_download)

    model_path = ensure_voice_model("es", base_dir=tmp_path / "models")
    assert (model_path / "conf" / "model").read_text(encoding="utf-8") == "modelo"
    # La segunda llamada reutiliza lo extraído sin volver a descargar.
    assert ensure_voice_model("es", base_dir=tmp_path / "models") == model_path
