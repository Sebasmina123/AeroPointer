"""Interfaz de línea de comandos de AeroPointer.

Uso:
    aeropointer                 Abre la aplicación de escritorio.
    aeropointer run             Igual que el anterior.
    aeropointer doctor          Comprueba cámara, modelo y configuración.
    aeropointer download-model  Descarga y verifica el modelo de manos.
"""

from __future__ import annotations

import argparse
import platform
from collections.abc import Sequence

from aeropointer import __version__


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aeropointer",
        description="Controla el mouse con gestos de la mano usando la webcam.",
    )
    parser.add_argument("--version", action="version", version=f"AeroPointer {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="comando")

    run = subparsers.add_parser("run", help="Abre la aplicación de escritorio (opción por defecto).")
    run.add_argument("--verbose", action="store_true", help="Muestra más detalles en la consola.")

    subparsers.add_parser("doctor", help="Comprueba cámara, modelo y configuración.")
    subparsers.add_parser("download-model", help="Descarga y verifica el modelo de manos.")
    return parser


def _mark(ok: bool, warn: bool = False) -> str:
    if ok:
        return "[ OK ]"
    return "[AVISO]" if warn else "[FALLO]"


def _check_camera() -> bool:
    from aeropointer.config import CameraSettings
    from aeropointer.vision.camera import CameraError, CameraStream

    camera = CameraStream(CameraSettings())
    try:
        camera.open()
        frame = camera.read()
    except CameraError as exc:
        print(f"{_mark(False)} Cámara: {exc}")
        return False
    except Exception as exc:  # pragma: no cover - hardware impredecible
        print(f"{_mark(False)} Cámara: error inesperado: {exc}")
        return False
    finally:
        camera.close()

    if frame is None:
        print(f"{_mark(False)} Cámara: se abrió pero no devolvió ningún fotograma.")
        return False
    height, width = frame.shape[:2]
    print(f"{_mark(True)} Cámara: funciona ({width}×{height}).")
    return True


def run_doctor() -> int:
    """Comprueba el entorno y devuelve 0 si lo esencial funciona."""
    from aeropointer.config import config_path, data_dir, load_config
    from aeropointer.platform.factory import create_backend
    from aeropointer.vision.model import (
        MODEL_URL,
        default_model_path,
        sha256_of,
    )

    print(f"AeroPointer {__version__} · diagnóstico\n")
    print(f"{_mark(True)} Sistema: {platform.system()} {platform.release()} · Python {platform.python_version()}")
    print(f"{_mark(True)} Configuración: {config_path()}")
    config = load_config()
    print(f"        Datos: {data_dir()}")
    print(
        "        Ajustes: "
        f"suavizado {config.pointer.smoothing} · scroll {config.gesture.scroll_gain:g} · "
        f"inicio en simulación {'sí' if config.start_in_simulation else 'no'}"
    )

    try:
        backend = create_backend(True)
        print(f"{_mark(True)} Backend de puntero: {backend.name} · pantalla {backend.screen_rect()}")
        backend.close()
    except Exception as exc:  # pragma: no cover - defensivo
        print(f"{_mark(False)} Backend de puntero: {exc}")

    try:
        backend = create_backend(False)
        print(f"{_mark(True)} Control real: disponible ({backend.name}).")
        backend.close()
    except Exception as exc:
        print(f"{_mark(False, warn=True)} Control real: no disponible ({exc}).")

    essential_ok = True
    try:
        import cv2

        print(f"{_mark(True)} OpenCV: {cv2.__version__}")
    except Exception as exc:  # pragma: no cover - dependencia obligatoria
        print(f"{_mark(False)} OpenCV: {exc}")
        essential_ok = False

    try:
        import mediapipe

        print(f"{_mark(True)} MediaPipe: {mediapipe.__version__}")
    except Exception as exc:  # pragma: no cover - dependencia obligatoria
        print(f"{_mark(False)} MediaPipe: {exc}")
        essential_ok = False

    model_path = default_model_path()
    if not model_path.exists():
        print(
            f"{_mark(False, warn=True)} Modelo: aún no se ha descargado ({model_path}). "
            "Ejecuta «aeropointer download-model» o abre la app."
        )
    else:
        try:
            from aeropointer.vision.model import MODEL_SHA256

            valid = sha256_of(model_path) == MODEL_SHA256
        except OSError:
            valid = False
        if valid:
            print(f"{_mark(True)} Modelo: verificado ({model_path}).")
        else:
            print(
                f"{_mark(False, warn=True)} Modelo: el archivo no coincide con la huella esperada "
                f"({model_path})."
            )

    camera_ok = _check_camera()
    if not camera_ok:
        print(
            f"        Si la cámara está en uso, ciérrala y reintenta. "
            f"El modelo se descarga de {MODEL_URL}"
        )
    essential_ok = essential_ok and camera_ok
    print("\nDiagnóstico completado:", "todo listo." if essential_ok else "revisa los avisos de arriba.")
    return 0 if essential_ok else 1


def run_download_model() -> int:
    from aeropointer.vision.model import ModelError, default_model_path, ensure_model

    target = default_model_path()
    print(f"Modelo de manos → {target}")
    state = {"percent": -1}

    def progress(received: int, total: int) -> None:
        if total > 0:
            percent = received * 100 // total
            if percent != state["percent"]:
                state["percent"] = percent
                print(f"\r  Descargando… {percent:3d} %", end="", flush=True)
        else:
            mb = received / (1024 * 1024)
            print(f"\r  Descargando… {mb:.1f} MB", end="", flush=True)

    try:
        ensure_model(destination=target, progress=progress)
    except ModelError as exc:
        print(f"\n[FALLO] {exc}")
        return 1
    if state["percent"] >= 0:
        print()
    print(f"[ OK ] Modelo listo y verificado: {target}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    command = args.command or "run"

    if command == "doctor":
        return run_doctor()
    if command == "download-model":
        return run_download_model()

    from aeropointer.app import run_gui

    return run_gui(verbose=bool(getattr(args, "verbose", False)))


if __name__ == "__main__":
    raise SystemExit(main())
