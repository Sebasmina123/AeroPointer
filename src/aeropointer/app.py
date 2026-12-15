"""Arranque de la interfaz gráfica de AeroPointer."""

from __future__ import annotations

import ctypes
import logging
import logging.handlers
import sys
from collections.abc import Sequence

from aeropointer import __version__
from aeropointer.config import data_dir, load_config

logger = logging.getLogger(__name__)


def configure_logging(verbose: bool = False) -> None:
    """Configura logs a consola y a un archivo rotativo en la carpeta de datos."""
    level = logging.DEBUG if verbose else logging.INFO
    root = logging.getLogger()
    if getattr(root, "_aeropointer_configured", False):
        root.setLevel(level)
        return
    root.setLevel(level)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)

    try:
        log_dir = data_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_dir / "aeropointer.log",
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError:  # pragma: no cover - entorno sin permisos de escritura
        logger.debug("No se pudo crear el archivo de log", exc_info=True)

    root._aeropointer_configured = True  # type: ignore[attr-defined]


def _prepare_platform() -> None:
    if sys.platform != "win32":
        return
    try:
        from aeropointer.platform.windows import enable_dpi_awareness

        enable_dpi_awareness()
    except Exception:  # pragma: no cover - protección defensiva
        logger.debug("No se pudo activar DPI awareness", exc_info=True)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "Sebasmina123.AeroPointer"
        )
    except Exception:  # pragma: no cover - protección defensiva
        logger.debug("No se pudo fijar el AppUserModelID", exc_info=True)


def run_gui(argv: Sequence[str] | None = None, verbose: bool = False) -> int:
    """Crea la aplicación Qt, arranca el controlador y entra en el bucle de eventos."""
    configure_logging(verbose)
    _prepare_platform()

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from aeropointer.runtime.controller import RuntimeController
    from aeropointer.ui.main_window import MainWindow, RuntimeBridge
    from aeropointer.ui.theme import apply_theme, make_app_icon

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication([sys.argv[0], *list(argv or ())])
    app.setApplicationName("AeroPointer")
    app.setApplicationDisplayName("AeroPointer")
    app.setOrganizationName("AeroPointer")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(make_app_icon())
    apply_theme(app)

    config = load_config()
    bridge = RuntimeBridge()
    controller = RuntimeController(
        config,
        on_snapshot=bridge.handle_snapshot,
        on_preview=bridge.handle_preview,
    )
    window = MainWindow(controller, bridge, config)
    window.show()
    controller.start()
    app.aboutToQuit.connect(window.shutdown)

    logger.info("AeroPointer %s iniciado", __version__)
    exit_code = int(app.exec())
    window.shutdown()
    logger.info("AeroPointer cerrado")
    return exit_code
