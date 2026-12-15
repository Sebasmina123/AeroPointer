<div align="center">

# AeroPointer

**Tu mano, tu puntero.**

Controla el mouse de Windows con gestos de la mano frente a la webcam. Sin hardware extra, sin cuentas y sin que ninguna imagen salga de tu equipo.

[![CI](https://github.com/Sebasmina123/AeroPointer/actions/workflows/ci.yml/badge.svg)](https://github.com/Sebasmina123/AeroPointer/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?logo=windows&logoColor=white)](#)
[![PySide6](https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![MediaPipe](https://img.shields.io/badge/Visi%C3%B3n-MediaPipe-0097A7)](https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker)
[![License: MIT](https://img.shields.io/badge/Licencia-MIT-yellow.svg)](LICENSE)

<br>

<img src="docs/assets/screenshot.png" alt="Panel de AeroPointer en modo simulación con una vista previa ilustrativa" width="860">

<sub>Vista previa ilustrativa en modo simulación: la imagen de la cámara es sintética; la tuya nunca sale de tu equipo.</sub>

</div>

---

## Índice

- [¿Qué hace?](#qué-hace)
- [Gestos](#gestos)
- [Seguridad y privacidad](#seguridad-y-privacidad)
- [Instalación](#instalación)
- [Uso](#uso)
- [Línea de comandos](#línea-de-comandos)
- [Configuración y archivos](#configuración-y-archivos)
- [Cómo funciona](#cómo-funciona)
- [Solución de problemas](#solución-de-problemas)
- [Desarrollo](#desarrollo)
- [Roadmap](#roadmap)
- [Contribuir y licencia](#contribuir-y-licencia)

## ¿Qué hace?

AeroPointer convierte la webcam en un dispositivo de entrada. Detecta los puntos de tu mano con **MediaPipe Hand Landmarker**, interpreta gestos con una máquina de estados propia y mueve el cursor con la API nativa de Windows (`SendInput`).

- **Puntero fluido**: el cursor se interpola a 120 Hz aunque la cámara vaya a 30 FPS.
- **Zona activa calibrable**: un asistente te guía para elegir las cuatro esquinas de tu área cómoda de movimiento.
- **Gestos completos**: mover, clic izquierdo, doble clic, arrastrar, clic derecho, scroll, pausa y reanudación.
- **Modo simulación por defecto**: al abrir la app tu mouse **no** se mueve hasta que lo actives expresamente.
- **HUD flotante**: vista previa y gesto actual siempre encima, incluso con otra aplicación a pantalla completa.
- **Bandeja del sistema**: el panel se puede ocultar y AeroPointer sigue trabajando en segundo plano.
- **100 % local**: el modelo se descarga una vez y todo el procesamiento ocurre en tu equipo.

## Gestos

| Gesto | Cómo hacerlo | Resultado |
| :--- | :--- | :--- |
| ☝️ **Índice** | Levanta solo el índice y muévelo dentro de la zona activa. | Mueve el puntero. |
| 🤏 **Pinza** | Junta la punta del pulgar y del índice y mantenla ~0,05 s. | Clic izquierdo. |
| 🤏🤏 **Doble pinza** | Haz dos pinzas seguidas. | Doble clic. |
| 🤏➡️ **Pinza + mover** | Mantén la pinza y desplaza la mano más de lo que permite un temblor. | Arrastrar y soltar. |
| ✌️ **Toque con dos dedos** | Levanta índice y medio, ciérralos un instante y vuelve a levantarlos. | Clic derecho. |
| 🖐️ **Tres dedos** | Levanta índice, medio y anillo y sube o baja la mano. | Scroll arriba / abajo. |
| ✊ **Puño mantenido** | Cierra el puño y mantenlo ~0,6 s. | Pausa los gestos. |
| 🖐️ **Palma mantenida** | Abre la palma y mantenla ~0,6 s. | Reanuda los gestos. |

Detalles que conviene conocer:

- **Histéresis y antirrebote** en la pinza: hace falta acercar los dedos por debajo de un umbral y separarlos por encima de otro más alto, durante un tiempo mínimo. Un roce no dispara clics.
- **Pinza al aparecer la mano**: si la mano entra en cuadro con la pinza ya cerrada, AeroPointer espera a que la abras para evitar clics accidentales.
- **Scroll proporcional**: la velocidad depende de cuánto muevas la mano con tres dedos.
- **La palma no pausa**: pausar es cosa del puño; la palma solo se usa para reanudar.
- **Temblor**: el suavizado de la interfaz ajusta el filtro One Euro de la posición y la inercia del cursor.

## Seguridad y privacidad

AeroPointer está pensado para usarse sin miedo en un equipo real:

- **Siempre arranca en simulación.** El estado del interruptor «Control real del mouse» nunca se guarda en la configuración: cada vez que abres la app, el mouse está a salvo hasta que pulses el interruptor y confirmes el aviso.
- **Atajo de emergencia global: `Ctrl + Alt + Espacio`.** Pausa o reanuda al instante desde cualquier aplicación y libera de inmediato cualquier botón que estuviera pulsado. No instala hooks de teclado ni pide permisos de administrador.
- **Liberación automática de botones** si se pierde la mano, si se pausa, si se cierra la app o si falla la salida del puntero.
- **Calibración sin efectos colaterales**: mientras el asistente está abierto, los gestos se suspenden y la palma no puede reanudar la sesión.
- **Sin imágenes guardadas ni enviadas.** Los fotogramas viven solo en memoria: no se escriben en disco, no se suben a ningún servidor y no hay telemetría. La única descarga de red es el modelo público de manos (~8 MB), verificado con SHA-256.
- **Sin dependencias nativas opacas**: el movimiento y los clics se inyectan con `SendInput` mediante `ctypes`, y MediaPipe/OpenCV se ejecutan en local.

## Instalación

### Requisitos

- Windows 10 u 11 (64 bits). La arquitectura está separada por plataformas para portarla en el futuro.
- Una webcam.
- [Python 3.12](https://www.python.org/downloads/) y [uv](https://docs.astral.sh/uv/) (recomendado).

### Con uv (recomendado)

```powershell
git clone https://github.com/Sebasmina123/AeroPointer.git
cd AeroPointer
uv sync
uv run aeropointer
```

La primera vez que se abre la app se descarga automáticamente el modelo `hand_landmarker.task` (~8 MB) en `%LOCALAPPDATA%\AeroPointer\models\` y se verifica su integridad. Si prefieres hacerlo antes de abrir la interfaz:

```powershell
uv run aeropointer download-model
uv run aeropointer doctor
```

### Con pip y un entorno virtual

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -e .
aeropointer
```

> Si PowerShell bloquea la activación del entorno virtual, ejecuta una vez
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` o usa directamente `.venv\Scripts\aeropointer.exe`.

## Uso

1. **Abre la app**: `uv run aeropointer` (o el acceso directo que crees para `aeropointer.exe`).
2. **Colócate frente a la cámara**: con buena luz frontal y la mano a unos 40–80 cm. Verás tu mano en la vista previa con el esqueleto dibujado.
3. **Prueba en simulación**: el indicador superior dirá «Simulación». La vista previa muestra el puntero virtual y la zona activa; el mouse real no se mueve.
4. **Calibra tu zona** (opcional pero muy recomendado): pulsa **Calibrar zona** y sigue las cuatro esquinas que propone el asistente. Cuanto más cómoda sea la zona, menos tendrás que estirar el brazo.
5. **Activa el control real**: pulsa el interruptor **Control real del mouse** y confirma el aviso. El indicador pasará a «En vivo».
6. **Para pausar**: cierra el puño 0,6 s, pulsa **Pausar** o usa `Ctrl + Alt + Espacio`. Para volver, abre la palma 0,6 s, pulsa **Reanudar** o repite el atajo.
7. **Ajusta la sensación**: los deslizadores de **Suavizado** y **Velocidad de scroll** se aplican al instante y se guardan solos.
8. **HUD flotante**: puedes activarlo o desactivarlo desde el panel o desde la bandeja. Arrástralo por cualquier zona libre para colocarlo donde quieras.
9. **Cerrar**: la «X» oculta el panel en la bandeja del sistema; para salir del todo usa **Salir** en el menú de la bandeja.

### Consejos para que los gestos respondan bien

- Mantén la mano **dentro de la zona activa** y con la palma orientada hacia la cámara.
- Para hacer pinza, junta las yemas del pulgar y del índice; no hace falta apretar.
- Haz los movimientos de scroll con tres dedos claramente separados del pulgar y del meñique.
- Si el cursor tiembla, sube el suavizado; si lo notas lento, bájalo.

## Línea de comandos

```text
aeropointer                    Abre el panel de control (opción por defecto).
aeropointer run [--verbose]    Igual que lo anterior; --verbose muestra más logs.
aeropointer doctor             Comprueba Python, dependencias, modelo, cámara y pantalla.
aeropointer download-model     Descarga y verifica el modelo de manos.
aeropointer --version          Muestra la versión.
```

`aeropointer doctor` es lo primero que deberías ejecutar si algo no funciona: abre la cámara un instante, lee un fotograma y comprueba que el modelo tiene la huella SHA-256 correcta.

## Configuración y archivos

AeroPointer guarda todo en `%LOCALAPPDATA%\AeroPointer\`:

| Archivo | Contenido |
| :--- | :--- |
| `config.json` | Ajustes de cámara, zona activa, suavizado, scroll y preferencia del HUD. |
| `models\hand_landmarker.task` | Modelo de detección de manos (regenerable con `download-model`). |
| `logs\aeropointer.log` | Registro rotativo de la última ejecución (máximo ~3 MB). |

- La configuración se escribe de forma **atómica** y se sanea al cargar: valores fuera de rango o tipos incorrectos vuelven a sus valores por defecto.
- Puedes forzar otra ubicación del modelo con la variable de entorno `AEROPOINTER_MODEL`.
- El botón **Restablecer** devuelve la zona activa, el suavizado y la velocidad de scroll a sus valores iniciales.
- El tamaño de la zona activa se limita para que no sea degenerada (mínimo 15 % de ancho y alto de la vista).

## Cómo funciona

```text
┌──────────────┐   fotograma BGR   ┌────────────────────┐   21 landmarks   ┌────────────────┐
│  Webcam      │ ────────────────▶ │ MediaPipe Hand     │ ───────────────▶ │ HandGeometry   │
│  (OpenCV)    │   (espejado)      │ Landmarker (video) │                  │ (características)│
└──────────────┘                   └────────────────────┘                  └───────┬────────┘
                                                                                     │
┌────────────────────┐    MoveTo / ButtonDown / ButtonUp / Click / Scroll          ▼
│  PointerOutput     │ ◀─────────────────────────────────────────────── ┌────────────────────┐
│  (120 Hz, lock)    │                                                  │  GestureEngine     │
└─────────┬──────────┘                                                  │  (máquina de       │
          │                                                             │   estados pura)    │
          ▼                                                             └─────────┬──────────┘
┌────────────────────┐    zona activa + One Euro                                     │
│ MouseBackend       │ ◀──────────── PointerMapper ◀────────────────────────────────┘
│ SendInput / virtual│
└────────────────────┘
```

- **`core/`** es código puro sin cámara ni Qt: tipos de comandos, geometría de la mano, filtros One Euro y el `GestureEngine`, que se prueba con manos sintéticas.
- **`vision/`** encapsula la captura OpenCV, la descarga/verificación del modelo, el detector MediaPipe y el dibujo de la vista previa.
- **`platform/`** aísla el sistema operativo: `WindowsMouseBackend` (`SendInput` + DPI awareness), el backend virtual de simulación y el sondeo del atajo global.
- **`runtime/`** orquesta todo en un hilo de trabajo: `RuntimeController` (cámara → detector → motor → puntero) y `PointerOutput`, que interpola el cursor a 120 Hz y serializa movimiento y botones con un lock.
- **`ui/`** es la capa PySide6: panel, HUD, asistente de calibración, tema oscuro y bandeja. Solo se comunica con el controlador mediante callbacks convertidos en señales Qt.

En [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) tienes el detalle de cada módulo, la prioridad de gestos, el modelo de hilos y cómo extender AeroPointer.

## Solución de problemas

| Síntoma | Qué probar |
| :--- | :--- |
| «No se pudo abrir la cámara» | Cierra otras apps que usen la webcam (Teams, Zoom, OBS…), reconecta la cámara y pulsa **Reiniciar cámara**. Ejecuta `aeropointer doctor`. |
| La app no descarga el modelo | Comprueba la conexión y ejecuta `aeropointer download-model`. Si tienes el archivo en otro sitio, define `AEROPOINTER_MODEL` con su ruta. |
| El mouse no se mueve | Revisa que el indicador diga «En vivo» y no «Simulación» ni «En pausa». Si perdiste la mano de vista, vuelve a colocarla en cuadro. |
| El cursor tiembla o va lento | Ajusta **Suavizado**; recalibra la zona activa si tienes que estirar demasiado el brazo. |
| Los gestos no se detectan bien | Busca luz frontal, evita fondos con mucho movimiento y mantén la mano completa dentro del encuadre. |
| El atajo `Ctrl + Alt + Espacio` no responde | Alguna aplicación puede estar capturándolo. Usa el botón **Pausar** del panel; el botón de emergencia de la interfaz siempre está disponible. |
| La app no arranca y no sé por qué | Mira `%LOCALAPPDATA%\AeroPointer\logs\aeropointer.log` o lanza `uv run aeropointer run --verbose`. |

## Desarrollo

```powershell
uv sync                              # crea el entorno e instala dependencias + dev
uv run pytest --cov=aeropointer      # pruebas (incluye UI en modo offscreen)
uv run ruff check .                  # estilo y errores comunes
uv run mypy                          # tipado estricto
```

- Las pruebas del motor de gestos usan manos sintéticas (`tests/conftest.py`), sin cámara.
- Las pruebas del controlador inyectan cámara, detector y backend falsos.
- Las pruebas de interfaz se ejecutan con `QT_QPA_PLATFORM=offscreen`.
- La integración continua se ejecuta en `windows-latest` con `uv sync --frozen`.

¿Quieres contribuir? Lee [`CONTRIBUTING.md`](CONTRIBUTING.md).

## Roadmap

- [ ] Perfiles de configuración por aplicación (sensibilidad distinta para el navegador, el editor, etc.).
- [ ] Clic por permanencia (*dwell click*) como alternativa a la pinza.
- [x] Calibración guiada de la zona activa.
- [x] HUD flotante, bandeja del sistema y atajo global de emergencia.
- [ ] Instalador de Windows (MSI/Inno Setup) con acceso directo y arranque automático opcional.
- [ ] Selector de cámara y resolución desde la interfaz.
- [ ] Soporte para macOS y Linux (el backend de puntero ya está aislado tras `MouseBackend`).
- [ ] Más gestos configurables (gesto de deshacer, cambiar de escritorio, etc.).

## Contribuir y licencia

Las contribuciones son bienvenidas: abre un *issue* con tu idea o error (incluye la salida de `aeropointer doctor` si es un problema técnico) o envía un *pull request* siguiendo [`CONTRIBUTING.md`](CONTRIBUTING.md).

Publicado bajo la licencia [MIT](LICENSE). AeroPointer usa [MediaPipe](https://ai.google.dev/edge/mediapipe), [OpenCV](https://opencv.org/), [PySide6](https://doc.qt.io/qtforpython-6/) y [platformdirs](https://github.com/platformdirs/platformdirs), cada uno con sus propias licencias.
