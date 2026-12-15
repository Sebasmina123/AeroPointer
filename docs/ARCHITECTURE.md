# Arquitectura de AeroPointer

Este documento explica cómo está organizado el código, cómo fluye un fotograma desde la webcam hasta el cursor y qué decisiones de diseño hay detrás. Está pensado para quien quiera entender, modificar o portar AeroPointer.

## Principios

1. **El núcleo es puro y testeable.** La interpretación de gestos y el mapeo a pantalla no dependen de la cámara, de Qt ni de Windows. Se prueban con manos sintéticas y coordenadas normalizadas.
2. **La seguridad es el valor por defecto.** La app arranca siempre en simulación, el control real requiere confirmación explícita y cualquier pérdida de la mano libera los botones.
3. **Todo ocurre en local.** No hay red salvo para descargar el modelo de manos, que se verifica con SHA-256. Las imágenes nunca se escriben ni se envían.
4. **Los detalles de plataforma están aislados.** El resto del código habla con la interfaz `MouseBackend` y con `HotkeyPoller`; añadir otro sistema operativo es implementar esas interfaces.
5. **La UI no bloquea ni tumba al motor.** El worker corre en su propio hilo y la interfaz solo consume instantáneas ligeras y fotogramas ya renderizados.

## Vista general

```text
                         HILO DE TRABAJO (RuntimeController)
 ┌──────────────┐   ┌──────────────┐   ┌────────────────┐   ┌──────────────┐
 │ CameraStream │──▶│ HandDetector │──▶│ GestureEngine  │──▶│ PointerMapper│──▶ PointerOutput
 │  (OpenCV)    │   │ (MediaPipe)  │   │  (máquina de   │   │ zona activa │      (hilo 120 Hz)
 └──────────────┘   └──────────────┘   │   estados)     │   │  + One Euro  │            │
        │                   │           └────────────────┘   └──────────────┘            ▼
        │                   │                                                      MouseBackend
        ▼                   ▼                                                   (SendInput / virtual)
   render_preview(frame, observation, región, puntero)
        │
        ├──▶ on_preview(np.ndarray BGR 640×360) ──▶ RuntimeBridge ──▶ MainWindow / HUD / CalibrationDialog
        └──▶ RuntimeSnapshot (20 Hz)             ──▶ RuntimeBridge ──▶ MainWindow / HUD
```

`RuntimeController` es independiente de Qt. La interfaz se conecta con dos callbacks (`on_snapshot`, `on_preview`) que `RuntimeBridge` (un `QObject`) convierte en señales `snapshot_received` y `frame_received`. Al cruzar de hilo, Qt encola las señales automáticamente.

## Módulos

```text
src/aeropointer/
├── __init__.py              Versión del paquete
├── __main__.py              Permite `python -m aeropointer`
├── cli.py                   Argumentos: run (por defecto), doctor, download-model
├── app.py                   Arranque de Qt: DPI, tema, controlador, bucle de eventos
├── config.py                AppConfig, validación, carga/guardado atómico y rutas
├── core/                    Lógica pura, sin dependencias de hardware
│   ├── types.py             Point, HandObservation, comandos, EngineResult, enums
│   ├── landmarks.py         HandGeometry: distancias y características de los 21 puntos
│   ├── filters.py           One Euro Filter por eje
│   ├── mathutil.py          clamp, lerp, distancia
│   └── gesture_engine.py    GestureEngine + GestureSettings
├── vision/
│   ├── model.py             Descarga y verificación SHA-256 del modelo
│   ├── detector.py          MediaPipeHandDetector → HandObservation | None
│   ├── camera.py            CameraStream (OpenCV VideoCapture)
│   └── overlay.py           render_preview: zona activa, esqueleto y puntero
├── platform/
│   ├── base.py              MouseBackend, ScreenRect
│   ├── simulation.py        VirtualMouseBackend (sin efectos reales, con historial)
│   ├── windows.py           WindowsMouseBackend con SendInput + DPI awareness
│   ├── hotkey.py            PollingHotkey (GetAsyncKeyState), NullHotkey
│   └── factory.py           create_backend, create_emergency_hotkey
├── runtime/
│   ├── controller.py        RuntimeController, RuntimeSnapshot, CalibrationProbe
│   └── pointer.py           PointerMapper, PointerOutput
└── ui/
    ├── theme.py             Paleta, hoja de estilos, icono dibujado por código
    ├── presentation.py      Traducción de estados a textos en español
    ├── widgets.py           StatusPill, ToggleSwitch, MetricTile, CameraView, GestureRow
    ├── hud.py               HUD flotante sin marco y siempre encima
    ├── calibration.py       CalibrationDialog (cuatro esquinas)
    └── main_window.py       MainWindow + RuntimeBridge + bandeja del sistema
```

## Flujo de un fotograma

1. **Captura.** `CameraStream.read()` obtiene un fotograma BGR. Si no llega imagen, el controlador reintenta; tras 15 fallos consecutivos publica un aviso y tras 90 lanza `CameraError`.
2. **Espejo.** El worker aplica `cv2.flip(frame, 1)`. Así, mover la mano a la derecha en la vista previa mueve el cursor a la derecha.
3. **Detección.** `MediaPipeHandDetector.detect(frame, timestamp_ms)` ejecuta el `HandLandmarker` en modo vídeo (con marcas de tiempo estrictamente crecientes) y devuelve una `HandObservation` con 21 puntos normalizados o `None`.
4. **Características.** `HandGeometry(observation).features()` calcula distancias isotrópicas (corrigiendo por la relación de aspecto), ángulos y poses: dedos extendidos, pinza pulgar–índice, etc.
5. **Gestos.** `GestureEngine.process(observation, now)` actualiza su máquina de estados y devuelve un `EngineResult` con los comandos del fotograma.
6. **Ejecución.** Cada comando se traduce en una llamada al puntero:
   - `MoveTo(x, y)` → `PointerMapper.map` → `PointerOutput.set_target`.
   - `ButtonDown/Up`, `Click`, `Scroll` → métodos equivalentes de `PointerOutput`.
7. **Estado y vista previa.** El controlador arma un `RuntimeSnapshot` (gesto, progreso de sostenimiento, FPS, latencia, modo…) y lo publica como máximo a 20 Hz (o al momento si hay un error puntual). Cada fotograma se reduce a 640×360 y se anota con `render_preview`, que se envía a la UI.

## El motor de gestos

`GestureEngine` es una máquina de estados determinista que solo depende del tiempo y de las características de la mano. Su prioridad por fotograma es:

1. **Sin mano** → si había un botón pulsado se emite `ButtonUp(LEFT)` y se olvida la actividad. Al readquirir la mano se activa una supresión temporal de pinza: si la mano aparece con la pinza cerrada, hay que abrirla una vez antes de poder hacer clic.
2. **En pausa** → solo se evalúa la palma mantenida (`resume_hold_ms`, 600 ms). Cualquier otro gesto se ignora y el resultado es `Gesture.PAUSED`.
3. **Pinza (pendiente / pulsada)** → tiene prioridad sobre el resto de gestos.
   - Se entra en `pending` cuando la relación de pinza baja de `pinch_enter` (0,28).
   - Si se mantiene al menos `pinch_debounce_ms` (45 ms), se emite `ButtonDown(LEFT)`. Si se abre antes, se descarta como ruido y se aplica `pinch_release_cooldown_ms` (70 ms).
   - Para salir hay que superar `pinch_exit` (0,42) (histéresis) y se emite `ButtonUp(LEFT)`.
   - Mientras el botón está pulsado, los movimientos menores que `drag_threshold` se ignoran (permite hacer clic sin arrastrar); al superarlo se emite `MoveTo` y el gesto pasa a `Gesture.DRAG`.
   - El doble clic surge de forma natural: dos pinzas seguidas producen dos ciclos completos down/up, que Windows interpreta como doble clic.
4. **Puño mantenido para pausar** → si el puño se mantiene `pause_hold_ms` (600 ms), se emite `HoldAction.PAUSE` y se informa del progreso. La palma nunca pausa.
5. **Toque con dos dedos (clic derecho)** → exige la secuencia completa: índice y medio extendidos (`two`), cierre (ambos dedos recogidos durante al menos `right_tap_down_min_ms` y como máximo `right_tap_down_max_ms`) y apertura de nuevo. Si el cierre se prolonga, el puño acaba pausando en lugar de hacer clic. Tras el clic hay un enfriamiento (`right_tap_cooldown_ms`).
6. **Scroll con tres dedos** → el desplazamiento vertical de la mano se convierte en fracciones de muesca de rueda (`scroll_gain` muescas por altura de fotograma); las fracciones se acumulan y solo se emiten `Scroll` enteros. El gesto de dos dedos funciona como «embrague»: congela el puntero para no moverlo mientras se prepara el clic derecho.
7. **Movimiento** → con el índice extendido se emite `MoveTo` con la punta del índice. Otras poses devuelven `Gesture.NEUTRAL` sin comandos.

`GestureSettings` es un `dataclass` congelado con todos los umbrales; `sanitized()` garantiza que la histéresis sea coherente y que los tiempos estén en rangos seguros. El motor expone además `force_pause(now)` (devuelve los comandos necesarios para soltar botones) y `force_resume(now)`, que usan el botón de pausa, el atajo global y la calibración. Ambos son idempotentes y `force_resume` mantiene la supresión de pinza si la mano estaba cerrada.

## Del gesto al cursor

### PointerMapper

- Recorta la posición del índice a la **zona activa** `(x0, y0, x1, y1)` expresada en coordenadas normalizadas de la imagen y la reescala a `[0, 1]`.
- Suaviza cada eje con un **One Euro Filter**: con `smoothing = 0` el filtro es muy reactivo (`min_cutoff=2.6`, `beta=5.0`); con `smoothing = 100` prima la estabilidad (`min_cutoff=0.65`, `beta=1.2`).
- `reset()` hace que la siguiente muestra sea inmediata (útil tras pausar o calibrar).

### PointerOutput

- Corre un hilo propio a 120 Hz que interpola la posición actual hacia el objetivo con una constante de tiempo `smooth_ms` (14 ms por defecto): `alpha = 1 - exp(-dt / tau)`.
- Los botones, el clic y la rueda se ejecutan de inmediato; antes de pulsar o hacer clic, el cursor se «ajusta» al objetivo para que el clic caiga exactamente donde apunta la mano.
- Todo el acceso al backend está serializado con un `RLock`: el movimiento interpolado y los botones nunca se pisan.
- `replace_backend(backend)` detiene el hilo, libera y cierra el backend anterior, cambia al nuevo, recoloca la posición actual en el cursor real de ese backend y rearranca. Así se alterna entre simulación y control real sin reiniciar la cámara.
- Los errores del backend no matan el hilo: se contabilizan y se exponen en `PointerOutput.error`, que acaba en `RuntimeSnapshot.error`.

### Backends

| Backend | Uso | Notas |
| :--- | :--- | :--- |
| `VirtualMouseBackend` | Simulación y pruebas | Guarda posición, botones e historial; nunca toca el mouse real. |
| `WindowsMouseBackend` | Control real en Windows | `SendInput` con coordenadas absolutas normalizadas a 0..65535; botones y rueda con sus flags nativos. |

`enable_dpi_awareness()` se llama antes de crear `QApplication` para que el proceso trabaje en píxeles físicos y `SendInput` coincida con lo que ve el usuario. En Windows modernos se usa `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)` con vuelta a `SetProcessDpiAwareness`.

## Hilos y sincronización

| Hilo | Responsabilidad |
| :--- | :--- |
| Hilo principal (Qt) | Bucle de eventos, pintado, interacción del usuario. |
| `AeroPointerWorker` (`RuntimeController`) | Cámara, detección, gestos y publicación de estado/vista previa. |
| `AeroPointerOutput` (`PointerOutput`) | Interpolación del cursor a 120 Hz e inyección de eventos. |
| `AeroPointerHotkey` (`PollingHotkey`) | Sondea `Ctrl+Alt+Espacio` cada 20 ms. |

Puntos clave:

- El worker y la UI comparten un `RLock` en el controlador para la configuración, la instantánea, la sonda de calibración y las órdenes de pausa. Las operaciones de pausa se encolan y las aplica el worker en su siguiente fotograma; además, `toggle_pause`/`set_paused(True)` liberan botones de forma síncrona como red de seguridad.
- `set_calibration_mode(True)` hace que el worker pause el motor (guardando si ya estaba en pausa) y descarte órdenes de pausa pendientes. Al salir, solo reanuda si antes no estaba pausado. La UI obtiene la posición del índice mediante `get_probe()`.
- Al pausar, liberar o cerrar se llama a `release_all()` en el backend, que envía los eventos de subida de todos los botones aunque no consten pulsados.
- `stop()` es idempotente y `shutdown()` se invoca tanto desde `aboutToQuit` como al cerrar la ventana principal.

## Seguridad en detalle

- **Arranque simulado.** `AppConfig.sanitized()` y `_config_to_dict()` fuerzan `start_in_simulation = True`; `load_config` ignora cualquier otro valor guardado. El toggle «Control real» solo vive en memoria y en la UI.
- **Confirmación explícita.** Activar el control real abre un `QMessageBox` que explica las consecuencias y recuerda el atajo de emergencia. Si el backend real falla, el controlador revierte a simulación y muestra el error.
- **Pinza suprimida al readquirir.** Evita clics al entrar en cuadro o al reanudar con la mano cerrada.
- **Pérdida de mano.** `GestureEngine._handle_no_hand` emite `ButtonUp(LEFT)` si había una pinza pulsada; el clic derecho y el scroll no dejan estado pulsado.
- **Calibración aislada.** Durante el asistente, el motor está forzado a pausa, los botones liberados y la palma no reanuda. El asistente solo acepta la punta del índice con el índice extendido (`is_point`), exige estabilidad (dispersión máxima 7 % de la vista) y una zona mínima del 25 % de ancho y alto.
- **Configuración a prueba de errores.** Carga tolerante a JSON corrupto, tipos incorrectos o valores fuera de rango, y escritura atómica mediante archivo temporal + `os.replace`.
- **Modelo verificado.** `ensure_model()` descarga a un archivo temporal, comprueba el SHA-256 y solo entonces lo mueve a su destino. Si el archivo existente no coincide, se reemplaza.

## Interfaz

- **Tema** (`theme.py`): paleta oscura con acento turquesa, hoja de estilos Qt y un icono de aplicación dibujado con `QPainter` (sin binarios externos).
- **MainWindow**: cabecera con estado, vista de cámara con esquinas redondeadas, tira de gesto actual con barra de sostenimiento, tres métricas (FPS, inferencia, salida), y columna derecha con control del mouse, ajustes, calibración y guía de gestos. El cierre se minimiza a la bandeja si está disponible.
- **HUD**: ventana `Tool | FramelessWindowHint | WindowStaysOnTopHint` con translucidez, vista previa, gesto actual y barra de sostenimiento. Se arrastra con `startSystemMove()`. Se reposiciona en la esquina superior derecha del área útil.
- **CalibrationDialog**: máquina de pasos con periodo de gracia de 1,2 s, captura la mediana de las muestras estables durante 0,65 s por esquina y calcula la zona activa a partir de las cuatro esquinas (arriba-izquierda, arriba-derecha, abajo-derecha, abajo-izquierda). Rechaza zonas demasiado pequeñas y muestra qué hacer en cada momento.
- **Presentación** (`presentation.py`): funciones puras que traducen `RuntimeSnapshot` a títulos, ayudas y tonos. Se prueban sin Qt.
- **Accesibilidad de uso**: el atajo de emergencia aparece en el pie de la ventana, en el HUD y en el aviso de confirmación.

## Pruebas

| Archivo | Qué cubre |
| :--- | :--- |
| `tests/test_gesture_engine.py` | Movimiento, pinza (antirrebote, histéresis, ruido), arrastre, doble pinza, clic derecho, scroll, pausa/reanudación, pérdida de mano, supresión, ajustes. |
| `tests/test_landmarks.py` | Características de la geometría de la mano con poses sintéticas. |
| `tests/test_filters.py` | One Euro Filter: estabilidad, seguimiento y reinicio. |
| `tests/test_pointer.py` | Mapeo de zona, suavizado, interpolación, botones, scroll, cambio de backend. |
| `tests/test_config.py` | Valores seguros, saneado, guardado atómico, nunca persistir el control real. |
| `tests/test_model.py` | Descarga, verificación de hash, archivos corruptos, errores. |
| `tests/test_platform.py` | Backend virtual, sondeo de atajo, conversión absoluta de Windows. |
| `tests/test_controller.py` | Orquestación completa con cámara/detector/backend falsos: simulación, cambio a real, atajo, calibración, errores, ajustes en vivo. |
| `tests/test_ui.py` | Tema, HUD, MainWindow, flujo del interruptor real, asistente de calibración (con reloj simulado), en modo `offscreen`. |
| `tests/test_presentation.py` | Textos y tonos de estado, superposición de la vista previa. |
| `tests/test_cli.py` | Enrutado de comandos, `--version`, descarga y diagnóstico. |

La cobertura se ejecuta con `uv run pytest --cov=aeropointer --cov-report=term-missing`.

## Cómo extender AeroPointer

- **Nuevo backend de mouse**: implementa `MouseBackend` (`name`, `simulated`, `screen_rect`, `cursor_position`, `move_to`, `button_down`, `button_up`, `click`, `scroll`, `release_all`, `close`) y elige la implementación en `platform/factory.py`.
- **Nuevo atajo global**: implementa `HotkeyPoller` (`start`, `stop`) y devuélvelo desde `create_emergency_hotkey`.
- **Nuevo gesto o umbral**: añade la lógica en `GestureEngine` con su ajuste en `GestureSettings` (se sanea y se guarda automáticamente) y pruébalo con `SyntheticHand` en `tests/conftest.py`.
- **Nuevo panel o control en la UI**: consume `RuntimeSnapshot` en `MainWindow` o `HUD`; si necesitas un dato nuevo, añádelo al snapshot en `RuntimeController._run`.
- **Perfiles por aplicación** (roadmap): el punto natural es un `ActiveWindowProbe` en `platform/` que consulte la ventana en primer plano y seleccione un `PointerSettings`/`GestureSettings` efectivo antes de llamar a `mapper.set_settings` y `engine.set_settings`.
- **Portar a otro sistema operativo**: añade el backend y el hotkey para esa plataforma en `platform/factory.py`; el resto del código no necesita cambios salvo detalles de bandeja/HUD.
