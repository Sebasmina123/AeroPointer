"""Genera ``packaging/aeropointer.ico`` desde el icono dibujado por la app.

El icono de la interfaz se crea por código en ``ui.theme.make_app_pixmap``;
este script lo rasteriza en varios tamaños y lo guarda como ``.ico`` para el
ejecutable empaquetado y para el instalador. Solo hay que volver a ejecutarlo
si cambia el dibujo del icono:

    .venv\\Scripts\\python.exe packaging\\generate_icon.py
"""

from __future__ import annotations

import os
import sys
from io import BytesIO
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from aeropointer.ui.theme import make_app_pixmap  # noqa: E402


def main() -> int:
    app = QGuiApplication([])  # noqa: F841 (necesario para QPixmap offscreen)
    sizes = (256, 128, 64, 48, 32, 16)
    images: list[Image.Image] = []
    for size in sizes:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not make_app_pixmap(size).save(buffer, "PNG"):
            raise RuntimeError(f"No se pudo rasterizar el icono a {size}px")
        buffer.close()
        images.append(Image.open(BytesIO(bytes(buffer.data()))).copy())

    target = Path(__file__).resolve().parent / "aeropointer.ico"
    images[0].save(
        target,
        format="ICO",
        sizes=[(size, size) for size in sizes],
        append_images=images[1:],
    )
    print(f"Icono generado: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
