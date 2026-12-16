"""Dictado por voz en local con Vosk (sin enviar audio a ningún servidor).

El modelo de voz (pequeño, ~40 MB) se descarga una sola vez en
``%LOCALAPPDATA%\\AeroPointer\\models\\voice\\`` y se verifica con SHA-256,
igual que el modelo de manos. El audio solo pasa por memoria: se alimenta al
reconocedor en tiempo real y nunca se guarda ni se envía.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from aeropointer.config import models_dir
from aeropointer.core.keyboard import KeyboardLanguage

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000


class VoiceError(RuntimeError):
    """Error de descarga del modelo o de inicio del reconocimiento."""


class _VoiceModelInfo(Protocol):
    url: str
    sha256: str


class _ModelInfo:
    def __init__(self, url: str, sha256: str) -> None:
        self.url = url
        self.sha256 = sha256


VOICE_MODELS: dict[str, _ModelInfo] = {
    "es": _ModelInfo(
        "https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip",
        "09b239888f633ef2f0b4e09736e3d9936acfd810bc65d53fad45261762c6511f",
    ),
    "en": _ModelInfo(
        "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
        "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498",
    ),
}

ProgressCallback = Callable[[int, int], None]
TextCallback = Callable[[str], None]
StateCallback = Callable[[str, str], None]  # (estado, mensaje)
StreamFactory = Callable[[Callable[[bytes], None]], Any]
RecognizerFactory = Callable[[Path], object]


def voice_code(language: KeyboardLanguage | str) -> str:
    """Código de modelo (`es`/`en`) para un idioma del teclado."""
    value = language.value if isinstance(language, KeyboardLanguage) else str(language)
    return "en" if value.startswith("en") else "es"


def voice_models_dir(base: Path | None = None) -> Path:
    return (base or models_dir()) / "voice"


def _download(url: str, destination: Path, progress: ProgressCallback | None) -> str:
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "AeroPointer"})
    received = 0
    digest = hashlib.sha256()
    with urllib.request.urlopen(request, timeout=120) as response, destination.open("wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        while True:
            chunk = response.read(1024 * 256)
            if not chunk:
                break
            received += len(chunk)
            digest.update(chunk)
            out.write(chunk)
            if progress is not None:
                progress(received, total)
    return digest.hexdigest()


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_voice_model(
    code: str,
    *,
    base_dir: Path | None = None,
    progress: ProgressCallback | None = None,
) -> Path:
    """Descarga (si falta) y verifica el modelo de voz; devuelve su carpeta."""
    info = VOICE_MODELS.get(code)
    if info is None:
        raise VoiceError(f"Idioma de voz no soportado: {code}")
    root = voice_models_dir(base_dir) / code
    marker = root / ".complete"
    candidates = sorted(p for p in root.glob("vosk-model-*") if (p / "conf").is_dir()) if root.is_dir() else []
    if marker.is_file() and candidates:
        return candidates[0]

    root.mkdir(parents=True, exist_ok=True)
    archive = root / "model.zip"
    _download(info.url, archive, progress)
    actual = _sha256_of(archive)
    if actual.lower() != info.sha256.lower():
        archive.unlink(missing_ok=True)
        raise VoiceError("La descarga del modelo de voz no coincide con la huella SHA-256.")

    # Extracción segura: ningún miembro puede escapar de la carpeta destino.
    root_resolved = root.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            target = (root / member.filename).resolve()
            if not target.is_relative_to(root_resolved):
                continue
            bundle.extract(member, root)
    archive.unlink(missing_ok=True)
    candidates = sorted(p for p in root.glob("vosk-model-*") if (p / "conf").is_dir())
    if not candidates:
        raise VoiceError("El modelo de voz descargado no tiene la estructura esperada.")
    marker.write_text("ok\n", encoding="utf-8")
    return candidates[0]


class _VoskRecognizer:
    """Adaptador mínimo sobre ``vosk.KaldiRecognizer``."""

    def __init__(self, model_path: Path) -> None:
        from vosk import KaldiRecognizer, Model, SetLogLevel

        SetLogLevel(-1)
        self._recognizer = KaldiRecognizer(Model(str(model_path)), SAMPLE_RATE)

    def accept_waveform(self, data: bytes) -> bool:
        return bool(self._recognizer.AcceptWaveform(data))

    def partial_result(self) -> str:
        return str(json.loads(self._recognizer.PartialResult()).get("partial", ""))

    def final_result(self) -> str:
        return str(json.loads(self._recognizer.FinalResult()).get("text", ""))


def _default_stream_factory(callback: Callable[[bytes], None]) -> Any:
    import sounddevice as sd

    def _audio_callback(indata: Any, frames: int, time_info: Any, status: Any) -> None:
        if status:
            logger.debug("Estado del micrófono: %s", status)
        callback(bytes(indata))

    return sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        callback=_audio_callback,
    )


class VoiceListener:
    """Escucha el micrófono y entrega frases reconocidas por callback."""

    def __init__(
        self,
        *,
        on_text: TextCallback | None = None,
        on_partial: Callable[[str], None] | None = None,
        on_state: StateCallback | None = None,
        stream_factory: StreamFactory | None = None,
        recognizer_factory: RecognizerFactory | None = None,
    ) -> None:
        self._on_text = on_text
        self._on_partial = on_partial
        self._on_state = on_state
        self._stream_factory = stream_factory or _default_stream_factory
        self._recognizer_factory = recognizer_factory
        self._lock = threading.Lock()
        self._state = "off"
        self._message = ""
        self._partial = ""
        self._code: str | None = None
        self._recognizer: object | None = None
        self._stream: object | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ estado
    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def is_listening(self) -> bool:
        return self.state == "listening"

    @property
    def partial(self) -> str:
        with self._lock:
            return self._partial

    @property
    def message(self) -> str:
        with self._lock:
            return self._message

    def _set_state(self, state: str, message: str = "") -> None:
        with self._lock:
            self._state = state
            self._message = message
        if self._on_state is not None:
            self._on_state(state, message)

    # ------------------------------------------------------------------ control
    def start(self, code: str = "es", *, model_base: Path | None = None) -> None:
        with self._lock:
            if self._state in {"starting", "listening"} and self._code == code:
                return
            self._code = code
        if self.state in {"starting", "listening"}:
            self.stop(flush=False)
        self._stop_event.clear()
        self._set_state("starting", "Preparando el micrófono…")
        self._thread = threading.Thread(
            target=self._start_worker, args=(code, model_base), daemon=True, name="AeroPointerVoice"
        )
        self._thread.start()

    def stop(self, *, flush: bool = True) -> None:
        self._stop_event.set()
        with self._lock:
            stream, recognizer = self._stream, self._recognizer
            self._stream = None
            self._recognizer = None
            was_active = self._state in {"starting", "listening"}
            self._state = "off"
            self._message = ""
            self._partial = ""
        if stream is not None:
            try:
                stream.stop()  # type: ignore[attr-defined]
            except Exception:  # pragma: no cover - transporte del SO
                logger.debug("Error deteniendo el micrófono", exc_info=True)
            try:
                stream.close()  # type: ignore[attr-defined]
            except Exception:  # pragma: no cover - transporte del SO
                logger.debug("Error cerrando el micrófono", exc_info=True)
        if flush and was_active and recognizer is not None:
            try:
                text = str(recognizer.final_result()).strip()  # type: ignore[attr-defined]
            except Exception:  # pragma: no cover - recognizer defensivo
                text = ""
            if text and self._on_text is not None:
                self._on_text(text)
        if was_active and self._on_state is not None:
            self._on_state("off", "")

    def toggle(self, code: str = "es", *, model_base: Path | None = None) -> None:
        if self.is_listening or self.state == "starting":
            self.stop()
        else:
            self.start(code, model_base=model_base)

    def _start_worker(self, code: str, model_base: Path | None) -> None:
        try:
            if self._recognizer_factory is not None:
                recognizer = self._recognizer_factory(Path(""))
            else:
                def _progress(received: int, total: int) -> None:
                    if total > 0:
                        self._set_state(
                            "starting",
                            f"Descargando modelo de voz… {received * 100 // total} %",
                        )

                model_path = ensure_voice_model(code, base_dir=model_base, progress=_progress)
                if self._stop_event.is_set():
                    return
                recognizer = _VoskRecognizer(model_path)
            if self._stop_event.is_set():
                return
            stream = self._stream_factory(self._on_audio)
            with self._lock:
                self._recognizer = recognizer
                self._stream = stream
            stream.start()
            if self._stop_event.is_set():
                self.stop(flush=False)
                return
            self._set_state("listening", "Te escucho. Habla cerca del micrófono.")
        except Exception as exc:
            logger.exception("No se pudo iniciar la escucha por voz")
            self._set_state("error", f"No se pudo iniciar el micrófono: {exc}")

    # -------------------------------------------------------------------- audio
    def _on_audio(self, data: bytes) -> None:
        if not self._stop_event.is_set():
            self.handle_chunk(data)

    def handle_chunk(self, data: bytes) -> None:
        """Procesa un bloque de audio PCM16 (lo usan el stream y las pruebas)."""
        with self._lock:
            recognizer = self._recognizer
        if recognizer is None or not data:
            return
        try:
            is_final = bool(recognizer.accept_waveform(data))  # type: ignore[attr-defined]
            final_text = ""
            if is_final:
                final_text = str(recognizer.final_result()).strip()  # type: ignore[attr-defined]
            partial = "" if is_final else str(recognizer.partial_result()).strip()  # type: ignore[attr-defined]
        except Exception:  # pragma: no cover - recognizer defensivo
            logger.exception("Error en el reconocedor de voz")
            self._set_state("error", "El reconocimiento de voz falló.")
            return
        with self._lock:
            changed = partial != self._partial
            self._partial = partial
        if changed and self._on_partial is not None:
            self._on_partial(partial)
        if final_text and self._on_text is not None:
            self._on_text(final_text)
