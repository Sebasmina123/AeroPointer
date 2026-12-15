# Contribuir a AeroPointer

¡Gracias por querer mejorar AeroPointer! Este documento explica cómo preparar el entorno, qué esperamos de un cambio y cómo enviarlo.

## Antes de empezar

- Abre un *issue* para discutir cambios grandes (nuevos gestos, nuevos backends de plataforma, refactorizaciones amplias) antes de escribir mucho código.
- Para errores, incluye la salida de `uv run aeropointer doctor`, tu versión de Windows, el tipo de cámara y los pasos para reproducirlo.
- **Nunca adjuntes fotogramas o capturas de tu cámara** en issues o pull requests. Si necesitas ilustrar algo, usa las manos sintéticas de `tests/conftest.py` o describe la situación.

## Entorno de desarrollo

Requisitos: Python 3.12 y [uv](https://docs.astral.sh/uv/).

```powershell
git clone https://github.com/Sebasmina123/AeroPointer.git
cd AeroPointer
uv sync
```

Comprobaciones que deben pasar antes de enviar un cambio:

```powershell
uv run ruff check .
uv run mypy
uv run pytest --cov=aeropointer --cov-report=term-missing
```

La integración continua ejecuta exactamente lo mismo en `windows-latest`.

## Estilo y arquitectura

- **Español** en la interfaz, los textos de usuario, la documentación y los comentarios. Identificadores y nombres de API en inglés.
- Respeta la separación por capas:
  - `core/`: lógica pura y testeable, sin Qt, cámara ni sistema operativo.
  - `vision/`, `platform/`, `runtime/`: integración con hardware y orquestación.
  - `ui/`: solo presentación; consume `RuntimeSnapshot`, vista previa y el controlador.
- Si tocas el motor de gestos o el mapeo, **añade pruebas con manos sintéticas** (`tests/conftest.py`) que no necesiten cámara.
- Si tocas el controlador, usa cámara, detector y backend falsos como en `tests/test_controller.py`.
- Si tocas la interfaz, prueba también en modo `offscreen` (`tests/test_ui.py`).
- Respeta las decisiones de seguridad: la app arranca siempre en simulación, el control real no se persiste, los botones se liberan ante cualquier pérdida de mano, pausa o cierre y las imágenes nunca se guardan ni se envían.
- Tipado estricto (`mypy --strict`) y estilo comprobado con `ruff` (línea máxima 100, aunque se permite dejar pasar URLs o textos largos).
- Los cambios visibles para el usuario deben documentarse en el `README.md` y, si afectan a la arquitectura, en `docs/ARCHITECTURE.md`.

## Flujo de trabajo con Git

1. Crea una rama descriptiva desde `main`: `feat/perfiles-por-app`, `fix/scroll-invertido`, `docs/instalacion`.
2. Haz commits pequeños y con mensajes claros en imperativo. Recomendamos [Conventional Commits](https://www.conventionalcommits.org/): `feat: ...`, `fix: ...`, `docs: ...`, `test: ...`, `refactor: ...`, `chore: ...`.
3. Mantén la rama actualizada con `main` y resuelve conflictos antes de pedir revisión.
4. Abre un *pull request* rellenando la plantilla: explica qué problema resuelve, cómo probarlo y adjunta capturas solo si son de la interfaz (nunca de tu cámara).

## Pruebas manuales recomendadas

Antes de un PR que afecte a gestos, puntero o interfaz:

1. `uv run aeropointer doctor` debe terminar en «todo listo».
2. Abre la app y comprueba que arranca en **Simulación**.
3. Prueba cada gesto en simulación (el puntero virtual de la vista previa se mueve).
4. Activa el control real, prueba mover, clic, arrastrar, clic derecho y scroll en una ventana cualquiera.
5. Pulsa `Ctrl + Alt + Espacio` y comprueba que se pausa y se reanuda.
6. Abre el asistente de calibración, completa las cuatro esquinas y aplica la zona.
7. Cierra el panel con la «X» (debe quedar en la bandeja) y sal con «Salir».

## Code of Conduct

Sé respetuoso y constructivo. Este proyecto sigue el espíritu del [Contributor Covenant](https://www.contributor-covenant.org/es/version/2/1/code_of_conduct/): se espera un ambiente colaborativo y libre de acoso. Los comportamientos abusivos pueden reportarse a los mantenedores.

## Licencia

Al contribuir aceptas que tus aportes se publiquen bajo la licencia [MIT](LICENSE) del proyecto.
