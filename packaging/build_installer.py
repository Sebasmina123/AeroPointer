"""Construye el ejecutable empaquetado y el instalador oficial de Windows.

Uso habitual (instala PyInstaller solo para esta construcción, sin tocar el
entorno del proyecto):

    uv run --with pyinstaller python packaging/build_installer.py

El instalador requiere Inno Setup 6 (`ISCC.exe` en el PATH o instalado en su
ruta habitual). Si solo quieres el ejecutable empaquetado, añade
``--skip-installer``.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"
DIST = ROOT / "dist"
BUILD = ROOT / "build"
APP_DIR = DIST / "AeroPointer"
EXE_PATH = APP_DIR / "AeroPointer.exe"


def project_version() -> str:
    """Versión declarada en ``pyproject.toml`` (la única fuente de verdad)."""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = str(data["project"]["version"])
    init = (ROOT / "src" / "aeropointer" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', init)
    if match is None or match.group(1) != version:
        raise SystemExit("La versión de pyproject.toml y __init__.py no coinciden")
    return version


def _version_parts(version: str) -> tuple[int, int, int, int]:
    parts = [int(part) for part in version.split(".")]
    parts = [*parts, 0, 0, 0, 0][:4]
    return parts[0], parts[1], parts[2], parts[3]


def write_version_info(path: Path, version: str) -> None:
    """Escribe el archivo de información de versión que PyInstaller incrusta."""
    quad = _version_parts(version)
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={quad!r},
    prodvers={quad!r},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '040904B0',
          [
            StringStruct('CompanyName', 'Sebasmina123'),
            StringStruct('FileDescription', 'AeroPointer'),
            StringStruct('FileVersion', '{version}'),
            StringStruct('InternalName', 'AeroPointer'),
            StringStruct('LegalCopyright', 'Copyright (c) Sebasmina123'),
            StringStruct('OriginalFilename', 'AeroPointer.exe'),
            StringStruct('ProductName', 'AeroPointer'),
            StringStruct('ProductVersion', '{version}')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def run(command: list[str], *, cwd: Path = ROOT) -> None:
    print("+", " ".join(command), flush=True)
    try:
        subprocess.run(command, cwd=cwd, check=True)
    except FileNotFoundError as exc:
        raise SystemExit(f"No se encontró el ejecutable: {command[0]}") from exc
    except subprocess.CalledProcessError as exc:
        if "PyInstaller" in " ".join(command):
            raise SystemExit(
                "La construcción con PyInstaller falló. Ejecuta con "
                "`uv run --with pyinstaller python packaging/build_installer.py`."
            ) from exc
        raise SystemExit(f"El comando falló con código {exc.returncode}: {command[0]}") from exc


def build_executable(version: str) -> None:
    version_info = BUILD / "version-info.txt"
    write_version_info(version_info, version)
    if APP_DIR.exists():
        shutil.rmtree(APP_DIR)
    run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onedir",
            "--windowed",
            "--name",
            "AeroPointer",
            "--icon",
            str(PACKAGING / "aeropointer.ico"),
            "--version-file",
            str(version_info),
            "--paths",
            str(ROOT / "src"),
            "--collect-binaries",
            "mediapipe",
            "--collect-data",
            "mediapipe",
            "--collect-binaries",
            "vosk",
            "--collect-data",
            "vosk",
            "--distpath",
            str(DIST),
            "--workpath",
            str(BUILD / "pyinstaller"),
            "--specpath",
            str(BUILD),
            str(ROOT / "src" / "aeropointer" / "__main__.py"),
        ]
    )
    if not EXE_PATH.is_file():
        raise SystemExit(f"PyInstaller no generó el ejecutable esperado: {EXE_PATH}")


def smoke_test() -> None:
    """``--version`` debe salir con 0 sin abrir la interfaz ni la cámara."""
    completed = subprocess.run(
        [str(EXE_PATH), "--version"],
        cwd=APP_DIR,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if completed.returncode != 0:
        raise SystemExit(
            "El ejecutable empaquetado falló al responder a --version "
            f"(código {completed.returncode}): {completed.stderr.strip()}"
        )
    print("Comprobación del ejecutable empaquetado: OK")


def find_iscc() -> str:
    configured = os.environ.get("ISCC_PATH")
    candidates = [
        configured,
        shutil.which("ISCC.exe"),
        shutil.which("iscc"),
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit(
        "No se encontró Inno Setup 6 (ISCC.exe). Instálalo o define ISCC_PATH, "
        "o construye solo el ejecutable con --skip-installer."
    )


def build_installer(version: str) -> Path:
    installer = DIST / f"AeroPointer-Setup-{version}.exe"
    if installer.exists():
        installer.unlink()
    run([find_iscc(), f"/DMyAppVersion={version}", str(PACKAGING / "AeroPointer.iss")])
    if not installer.is_file():
        raise SystemExit(f"Inno Setup no generó el instalador esperado: {installer}")

    digest = hashlib.sha256(installer.read_bytes()).hexdigest()
    (DIST / "SHA256SUMS.txt").write_text(
        f"{digest}  {installer.name}\n", encoding="utf-8"
    )
    print(f"Instalador: {installer} ({installer.stat().st_size / 1_000_000:.1f} MB)")
    print(f"SHA-256:  {digest}")
    return installer


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Etiqueta esperada (p. ej. v0.1.1); se valida contra la versión")
    parser.add_argument("--skip-installer", action="store_true", help="Solo construir el ejecutable")
    parser.add_argument("--skip-smoke-test", action="store_true", help="No ejecutar --version")
    args = parser.parse_args()

    version = project_version()
    if args.tag and args.tag != f"v{version}":
        raise SystemExit(f"La etiqueta {args.tag} no coincide con la versión {version}")

    print(f"AeroPointer {version}: construyendo ejecutable…")
    build_executable(version)
    if not args.skip_smoke_test:
        smoke_test()
    if not args.skip_installer:
        build_installer(version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
