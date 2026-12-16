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
 │ CameraStream │──▶│ HandDetector │──▶│ GestureRouter  │──▶│ PointerMapper│──▶ PointerOutput
 │  (OpenCV)    │   │ (MediaPipe)  │   │ 1 o 2 manos    │   │ zona activa │      (hilo 120 Hz)
 └──────────────┘   └──────────────┘   │  (máquina de   │   │  + One Euro  │            │
        │              detect_hands()   │   estados)     │   └──────────────┘            ▼
        │                   │           └────────────────┘                      MouseBackend
        ▼                   ▼                                                  (SendInput / virtual)
   render_preview(frame, manos, región, puntero)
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
│   ├── gesture_engine.py    GestureEngine, TwoHandGestureEngine, GestureRouter,
│   │                        GestureSettings y ActionBindings
│   └── keyboard.py          Teclado en pantalla: layouts ES/EN, KeyboardEngine
│                            (dos puños 2 s, puntos de dedos, permanencia/pinza)
│                            y KeyboardSettings
├── vision/
│   ├── model.py             Descarga y verificación SHA-256 del modelo
│   ├── detector.py          MediaPipeHandDetector → detect_hands() (hasta 2 manos)
│   ├── camera.py            CameraStream (OpenCV VideoCapture)
│   └── overlay.py           render_preview: zona activa, esqueletos por rol y puntero
├── platform/
│   ├── base.py              MouseBackend, ScreenRect
│   ├── simulation.py        VirtualMouseBackend (sin efectos reales, con historial)
│   ├── windows.py           WindowsMouseBackend con SendInput + DPI awareness
│   ├── hotkey.py            PollingHotkey (GetAsyncKeyState), NullHotkey
│   └── factory.py           create_backend, create_emergency_hotkey
├── runtime/
│   ├── controller.py        RuntimeController, RuntimeSnapshot, CalibrationProbe
│   ├── pointer.py           PointerMapper, PointerOutput
│   └── voice.py             Dictado por voz en local (Vosk + sounddevice)
└── ui/
    ├── theme.py             Paleta, hoja de estilos, icono dibujado por código
    ├── presentation.py      Traducción de estados a textos en español
    ├── widgets.py           StatusPill, ToggleSwitch, MetricTile, CameraView, GestureRow
    ├── hud.py               HUD flotante sin marco y siempre encima
    ├── keyboard_overlay.py  Teclado flotante translúcido (arrastrable/redimensionable)
    ├── calibration.py       CalibrationDialog (cuatro esquinas)
    ├── zone_editor.py       ZoneEditorDialog + ZoneCanvas (editor manual con 8 tiradores)
    └── main_window.py       MainWindow + RuntimeBridge + bandeja del sistema
```

## Flujo de un fotograma

1. **Captura.** `CameraStream.read()` obtiene un fotograma BGR. Si no llega imagen, el controlador reintenta; tras 15 fallos consecutivos publica un aviso y tras 90 lanza `CameraError`.
2. **Espejo.** El worker aplica `cv2.flip(frame, 1)`. Así, mover la mano a la derecha en la vista previa mueve el cursor a la derecha.
3. **Detección.** `MediaPipeHandDetector.detect_hands(frame, timestamp_ms)` ejecuta el `HandLandmarker` en modo vídeo (`num_hands=2`, con marcas de tiempo estrictamente crecientes) y devuelve una tupla con hasta dos `HandObservation` de 21 puntos normalizados, cada una con su `handedness: HandSide | None` deducida de la categoría `Left`/`Right`. `detect()` se mantiene por compatibilidad y devuelve la primera mano o `None`.
4. **Características.** `HandGeometry(observation).features()` calcula distancias isotrópicas (corrigiendo por la relación de aspecto), ángulos y poses: dedos extendidos (`*_extended`), dedos levantados con tolerancia a una curvatura ligera (`index_raised`, `middle_raised`), pinza pulgar–índice, apertura de tijera índice–medio (`scissor_ratio`), etc. `is_scissor_pose` acepta índice y medio levantados aunque estén algo curvados al juntar las puntas, siempre que anular y meñique estén recogidos.
5. **Teclado y gestos.** `KeyboardEngine.process(observations, now, ...)` se evalúa primero: detecta los dos puños mantenidos 2 s (apertura/cierre), sigue las puntas de los 10 dedos solo si el teclado está abierto y emite textos/teclas por permanencia o pinza. Si el teclado está abierto o se está invocando, `suppress_gestures` hace que el worker no procese el motor normal (y suelte cualquier botón pulsado). En caso contrario, `GestureRouter.process(observations, now)` reparte las observaciones entre una o dos manos y devuelve el `EngineResult` del fotograma.
6. **Ejecución.** Cada comando se traduce en una llamada al puntero:
   - `MoveTo(x, y)` → `PointerMapper.map` → `PointerOutput.set_target`.
   - `ButtonDown/Up`, `Click`, `Scroll` → métodos equivalentes de `PointerOutput`.
   - Textos y teclas del teclado → `PointerOutput.type_text` / `press_key` → `MouseBackend` (`SendInput` Unicode en Windows; registro en simulación).
7. **Estado y vista previa.** El controlador arma un `RuntimeSnapshot` (gesto, progreso de sostenimiento, `pause_with_gestures`, estado del teclado —`keyboard`, `keyboard_open`, `keyboard_rect`, `keyboard_summon_progress`, `finger_points`, resaltado y capa/mayúsculas—, FPS, latencia, modo, acciones, `hand_mode`, `pointer_hand`, `pointer_present` y `action_present`) y lo publica como máximo a 20 Hz (o al momento si hay un error puntual). Cada fotograma se reduce a 640×360 y se anota con `render_preview`, que se envía a la UI. Si hay una zona provisional de vista previa (`set_preview_region`), la instantánea y la superposición usan esa zona sin modificar la configuración persistida ni el mapeo real. Cuando `SCISSOR` está asignado a un clic, el controlador construye un `ScissorGuide` con `engine.scissor_phase`, `is_scissor_pose` y `middle_raised` (en modo dos manos sobre la mano de acciones): la vista previa marca la punta del dedo medio igual que la del índice, une ambas puntas y muestra «Tijera lista», «Separa y junta», «Cierra» o «Clic». En modo dos manos se pasan a `render_preview` dos `PreviewHand` con su papel (`pointer`/`actions`) y su etiqueta «Puntero»/«Acciones».

## El motor de gestos

`GestureEngine` es una máquina de estados determinista que solo depende del tiempo y de las características de la mano. Los disparadores de clic están desacoplados de las acciones mediante `ActionBindings(left_click, right_click, drag)`:

- `Trigger` puede ser `PINCH`, `SCISSOR`, `VERTICAL_TAP`, `INDEX_TAP` o `TWO_FINGER_TAP`; `DragMode` puede ser `PINCH`, `INDEX_HOLD` o `NONE`.
- `sanitized()` garantiza que clic izquierdo y derecho no compartan disparador, que con clic izquierdo de pinza el arrastre sea siempre con pinza, y que con clic izquierdo que no sea pinza (toque o tijera) el arrastre solo pueda ser `INDEX_HOLD` o `NONE`.
- `rebind_actions()` aplica un cambio de la interfaz intercambiando los disparadores en conflicto antes de sanear.
- `set_actions()` cancela la actividad en curso, libera los botones lógicos que el motor tuviera pulsados (el controlador llama además a `PointerOutput.release_all()`) y suprime la pinza si la mano estaba cerrada para no disparar un clic accidental.

Su prioridad por fotograma es:

1. **Sin mano** → si había un botón pulsado se emite su `ButtonUp` y se olvida la actividad. Al readquirir la mano se activa una supresión temporal de pinza: si la mano aparece con la pinza cerrada, hay que abrirla una vez antes de poder hacer clic.
2. **En pausa** → si la pausa por gestos está activada (`pause_with_gestures`), solo se evalúa la palma mantenida (`resume_hold_ms`, 600 ms); si está desactivada (por defecto), se ignora cualquier gesto y la pausa solo se levanta desde los controles (`force_resume`). En ambos casos el resultado es `Gesture.PAUSED`.
3. **Pinza (pendiente / pulsada)** → si la pinza está asignada a un clic o hay un botón pulsado, tiene prioridad sobre el resto de gestos.
   - Se entra en `pending` cuando la relación de pinza baja de `pinch_enter` (0,28).
   - Si se mantiene al menos `pinch_debounce_ms` (45 ms), se emite `ButtonDown` del botón asignado. Si se abre antes, se descarta como ruido y se aplica `pinch_release_cooldown_ms` (70 ms).
   - Para salir hay que superar `pinch_exit` (0,42) (histéresis) y se emite `ButtonUp` del mismo botón.
   - Si el arrastre es `DragMode.PINCH`, los movimientos menores que `drag_threshold` se ignoran (permite hacer clic sin arrastrar); al superarlo se emite `MoveTo` y el gesto pasa a `Gesture.DRAG`.
   - El doble clic surge de forma natural: dos pinzas seguidas producen dos ciclos completos down/up, que Windows interpreta como doble clic.
4. **Toque de índice e índice plegado** → se evalúa si `INDEX_TAP` está asignado a un clic o si `drag` es `INDEX_HOLD`.
   - La pose de partida es «apuntar» (`is_point`). Al plegar el índice se guarda el punto de apuntado y se entra en fase `down`.
   - Si el índice se extiende entre `index_tap_down_min_ms` (28 ms) y `index_tap_down_max_ms` (320 ms), se emite `MoveTo(punto_guardado)` + `Click` del botón asignado a `INDEX_TAP` (si lo hay) y se aplica `index_tap_cooldown_ms` (140 ms).
   - Con `drag = INDEX_HOLD`, si el índice plegado se desplaza más de `drag_threshold`, se emite `MoveTo(ancla)` + `ButtonDown(LEFT)` y se arrastra con el desplazamiento relativo del índice plegado; al extenderlo se emite `ButtonUp(LEFT)` + `MoveTo` a la nueva punta. Perder la mano, pausar o cambiar acciones suelta el botón.
   - Mantener el índice plegado `pause_hold_ms` (600 ms) pausa solo si `pause_with_gestures` está activado; si no, se ignora. Con la pausa por gestos activada, durante la ventana de toque (`index_tap_down_max_ms`) no se muestra la barra de pausa para que no parpadee en cada clic.
   - Entrar en cuadro ya con el índice plegado o reanudar en esa pose no dispara clic porque la fase de plegado solo se arma desde `is_point`.
5. **Puño mantenido para pausar (opcional)** → solo si `pause_with_gestures` está activado (desactivado por defecto): si el puño se mantiene `pause_hold_ms` (600 ms), se emite `HoldAction.PAUSE` y se informa del progreso hasta pausar. La palma nunca pausa; si la opción está activa, la palma mantenida solo reanuda. Sin la opción, el puño y la palma se comportan como poses neutras y la pausa se controla desde la app.
6. **Toque con dos dedos** → si `TWO_FINGER_TAP` está asignado a un clic, exige la secuencia completa: índice y medio extendidos (`two`) durante al menos `right_tap_up_min_ms` (40 ms), cierre (ambos dedos recogidos durante al menos `right_tap_down_min_ms` 28 ms y como máximo `right_tap_down_max_ms` 400 ms) y apertura de nuevo, todo en menos de `right_tap_total_max_ms` (1000 ms). Los márgenes toleran cámaras de ~10 FPS. Si el cierre se prolonga no hace clic (y pausa solo si la pausa por gestos está activada). Tras el clic hay un enfriamiento (`right_tap_cooldown_ms`, 220 ms).
7. **Tijera** → si `SCISSOR` está asignado a un clic, actúa con la pose de tijera (`is_scissor_pose`: índice y medio levantados aunque estén ligeramente curvados; anular y meñique recogidos) y usa la distancia entre puntas normalizada por la palma (`scissor_ratio`).
   - La fase `idle` solo se arma a `open` cuando la separación alcanza `scissor_open_ratio` (0,24), de modo que entrar en cuadro con la tijera cerrada nunca hace clic.
   - En `open` se guarda la máxima apertura del gesto (`peak`). El umbral de cierre es `max(scissor_close_ratio (0,20), min(scissor_max_close_ratio (0,26), peak * scissor_relative_close (0,55)))`: se adapta a manos que abren mucho o poco y evita exigir una distancia imposible cuando las puntas no pueden tocarse del todo.
   - Un cierre decidido (caída desde el fotograma anterior ≥ `scissor_snap_drop`, 0,09) dispara `Click` en el mismo fotograma para funcionar también a ~10 FPS; un cruce justo en el umbral pasa por `closing` y exige `scissor_debounce_ms` (30 ms). Al disparar se pasa a `wait_open`: hay que volver a separar los dedos (≥ 0,24) para otro clic, así que mantenerlos juntos no repite clics y dos cierres seguidos producen doble clic.
   - El clic no emite `MoveTo`: cae donde esté el cursor. Como la tijera y el toque de dos dedos comparten la pose ✌️, al disparar la tijera se pone el toque de dos dedos en su enfriamiento para evitar un clic derecho accidental al relajar los dedos.
8. **Scroll con tres dedos** → el desplazamiento vertical de la mano se convierte en fracciones de muesca de rueda (`scroll_gain` muescas por altura de fotograma); las fracciones se acumulan y solo se emiten `Scroll` enteros. El gesto de dos dedos funciona como «embrague»: congela el puntero para no moverlo mientras se prepara el clic derecho.
9. **Toque vertical** → si `VERTICAL_TAP` está asignado a un clic, desde «apuntar» se sigue un ancla móvil. Cuando el índice baja más de `vertical_tap_distance` (0,04) se entra en fase `down` y se congela el puntero (se devuelve `Gesture.MOVE` sin comandos). Si el dedo vuelve a menos de `vertical_tap_return_margin` (0,026) del ancla antes de `vertical_tap_max_ms` (900 ms) y sin superar `vertical_tap_max_distance` (0,16), se emite `MoveTo(ancla)` + `Click` del botón asignado y se aplica `vertical_tap_cooldown_ms` (160 ms). Para no confundir una bajada normal con un toque, la fase `down` se cancela y devuelve el puntero en cuanto el dedo supera la distancia máxima, cuando pasa el tiempo máximo o cuando lleva `vertical_tap_decision_ms` (350 ms) sin iniciar el retorno (se detecta una subida de `vertical_tap_reversal`, 0,006, desde el punto más bajo). Una bajada detenida ~0,18 s antes de alcanzar el umbral también fija un ancla nueva para no confundir el reposo con un toque.
10. **Movimiento** → con el índice extendido se emite `MoveTo` con la punta del índice. Otras poses devuelven `Gesture.NEUTRAL` sin comandos.

`GestureSettings` es un `dataclass` congelado con todos los umbrales; `sanitized()` garantiza que la histéresis sea coherente, que los tiempos estén en rangos seguros y que `pause_with_gestures` sea booleano. `pause_with_gestures` (falso por defecto) habilita las señas de pausa/reanudación; el resto de la app no depende de ellas. El motor expone además `force_pause(now)` (devuelve los comandos necesarios para soltar botones) y `force_resume(now)`, que usan el botón de pausa, la bandeja, el atajo global y la calibración. Ambos son idempotentes y `force_resume` mantiene la supresión de pinza si la mano estaba cerrada.

### Modo de una y dos manos

- `HandSide` (`LEFT`/`RIGHT`, con `opposite`) y `HandMode` (`SINGLE`/`TWO_HANDS`) viven en `core/types.py`. `HandObservation.handedness` es opcional para no romper las pruebas sintéticas.
- `route_observations(observations, mode, pointer_hand)` devuelve `(mano_puntero, mano_acciones)`:
  - En `SINGLE` elige la observación de mayor `HandGeometry(obs).hand_span()` y deja la segunda en `None`.
  - En `TWO_HANDS` asigna cada observación según su `handedness`; si falta, usa la posición en la imagen espejada (`center_x > 0.5` → derecha, `< 0.5` → izquierda). La mano del puntero es `pointer_hand` y la contraria hace las acciones. Si hay varias observaciones del mismo lado gana la de mayor tamaño aparente.
- `GestureEngine` acepta un `HandRole` (`BOTH`, `POINTER`, `ACTIONS`). Con `POINTER` solo emite `MoveTo` cuando la pose es `is_point`; no hace clics, scroll ni pausa. `ACTIONS` conserva toda la lógica de acciones y la pausa opcional por gestos.
- `TwoHandGestureEngine` coordina dos `GestureEngine` (`POINTER` y `ACTIONS`):
  - Descarta los `MoveTo` del motor de acciones: el cursor solo lo gobierna la mano del puntero, así que el clic cae donde apunta esa mano.
  - Si el motor de acciones está en pausa, devuelve `Gesture.PAUSED` y no reenvía los `MoveTo` del puntero (cursor congelado), pero sí los `ButtonUp` de liberación.
  - Detecta arrastre cuando la mano de acciones mantiene pulsado el botón izquierdo y la mano del puntero se aleja más de `drag_threshold` desde el punto en que empezó la pulsación. Mover solo la mano de acciones no arrastra ni mueve el cursor.
  - Si desaparece la mano de acciones, su motor emite `ButtonUp` y libera el botón; la mano del puntero puede seguir moviendo. Si desaparece la mano del puntero, la de acciones puede seguir haciendo scroll, pero cualquier botón pulsado se libera (y se descarta un `ButtonDown` del mismo fotograma) para no dejar arrastres colgados.
- `GestureRouter` es la fachada que usa el controlador: mantiene un motor de una mano y otro de dos, enruta `process(observations, now)` y expone `set_mode(mode, pointer_hand, now)`, `force_pause`, `force_resume`, `release_holds` y los indicadores `pointer_present`, `action_present`, `paused`, `scissor_phase`, `actions`, etc. `set_mode()` pone en pausa el motor saliente para liberar botones, conserva el estado de pausa en el entrante y llama a `reset_presence()` para que la siguiente observación readquiera la mano (evitando clics de una pinza que ya venía cerrada).

## El teclado en pantalla

`core/keyboard.py` es puro y determinista (solo depende del tiempo y de las observaciones):

- **Layouts**: `build_layout(language, size, layer, shifted)` genera las filas de `KeySpec` (identidad estable, etiqueta, tipo, texto y peso). Idiomas `ES_ES`, `ES_LATAM`, `EN_US`, `EN_UK`; tamaños `COMPACT` (menos teclas), `STANDARD` y `EXTENDED` (F1–F12, flechas e inicio/fin); capas de letras y símbolos, con mayúsculas de un solo uso o bloqueo (`Caps`). `KeyboardLayout.hit_test(u, v)` reparte el espacio por pesos de fila.
- **Invocación**: `KeyboardEngine` elige la mejor observación por lateralidad (`observation_side`, con reserva por posición si falta `handedness`) y exige **un puño de cada mano** (`is_fist`) sostenido `SUMMON_SECONDS` (2 s); cualquier interrupción reinicia la cuenta. Al completarla alterna el estado abierto/cerrado. La apertura manual (botón/bandeja) usa la misma cola de operaciones que la pausa.
- **Puntos de dedos**: solo con el teclado abierto se publican `FingerPoint` para las puntas de los 10 dedos (`FINGERTIP_INDEX` de `landmarks.py`), con su posición de cámara y su fracción de pantalla (mapeada con la misma zona activa que el puntero) y la tecla bajo cada punta. Cerrado, la tupla va siempre vacía. Por defecto (`single_finger`) **solo el índice extendido de la mano del puntero** —que el controlador pasa como `active_side`— puede pulsar y resaltar teclas; el resto de dedos solo se dibujan, para que al mover las manos no se escriba cualquier cosa. Con `single_finger` desactivado vuelven a pulsar índice y medio extendidos de ambas manos. La pulsación es por permanencia (`dwell_ms`, con repetición en ⌫) o por pinza sobre la tecla, según `press_mode`.
- **Geometría compartida**: `keyboard_rect_norm(settings, screen_aspect, layout_aspect)` calcula el rectángulo normalizado del teclado desde el ancla/escala guardados; el controlador (con el aspecto del backend) y el overlay (con el aspecto de la pantalla) usan la misma función, así el hit-test y el dibujo coinciden. Arrastrar/redimensionar el overlay emite `geometry_changed(anchor_x, anchor_y, scale)` y la ventana principal persiste con `set_keyboard_anchor`.
- **Overlay**: `ui/keyboard_overlay.py` es una ventana `Tool` sin marco, translúcida, siempre encima y sin aceptar el foco (`WindowDoesNotAcceptFocus` + `WA_ShowWithoutActivating`), para que el texto vaya a la aplicación activa. Se pinta con `QPainter` (degradado del color de acento, teclas, resaltado/progreso, puntos y estelas por dedo) y se abre/cierra/redimensiona desde la instantánea. La vista previa de cámara también marca las puntas cuando el teclado está abierto (`render_preview(..., keyboard_points=...)`).
- **Barra superior y mini botón de voz**: la fracción superior `KEYBOARD_TITLE_FRACTION` (0,14) del rectángulo del teclado es la barra de título en ambos lados —el overlay dibuja las teclas justo debajo y el motor reparte el resto entre filas, sin desfase—. En esa barra hay un **mini botón de micrófono separado** (y el `×` de cierre): el motor lo trata como teclas especiales `voice_toggle`/`keyboard_close` pulsables por permanencia/pinza con el dedo activo, y el overlay también los acepta con clic del mouse real (`voice_toggle_requested`/`close_requested`, incluso con la posición bloqueada). El controlador intercepta `voice_toggle` para llamar a `toggle_voice()` sin pasar por el backend de teclas.
- **Seguridad**: abrir el teclado libera los botones del mouse; pausar (botón/atajo) o calibrar lo cierra; mientras está invocándose/abierto no se ejecutan clics, arrastre ni scroll del motor normal. En simulación, `VirtualMouseBackend.type_text/press_key` solo acumulan `typed_text`/historial.
- **Dictado por voz**: `runtime/voice.py` usa **Vosk** en local con `sounddevice` (micrófono predeterminado, PCM 16 kHz). `ensure_voice_model` descarga una vez el modelo pequeño del idioma (ES/EN, ~40 MB) en `%LOCALAPPDATA%\AeroPointer\models\voice\<código>\`, verifica su SHA-256 y lo extrae de forma segura, igual que el modelo de manos. `VoiceListener` corre en su propio hilo: entrega parciales para la UI y frases finales por callback; el controlador las escribe con `PointerOutput.type_text` (con espacio final salvo tras puntuación), serializado con el mouse. El audio nunca se guarda ni se envía. Pausar, calibrar o apagar detienen la escucha sin vaciar la frase pendiente; apagarla desde su botón sí la vacía. El idioma del modelo sigue al idioma elegido para el teclado.

## Del gesto al cursor

### PointerMapper

- Recorta la posición del índice a la **zona activa** `(x0, y0, x1, y1)` expresada en coordenadas normalizadas de la imagen y la reescala a `[0, 1]`. La zona admite cualquier valor en `[0, 1]` por eje y un mínimo de `MIN_REGION_SPAN = 0.05` por lado; `sanitize_region()` recorta al rango y restablece el eje afectado a la zona por defecto si queda por debajo del mínimo.
- Suaviza cada eje con un **One Euro Filter**: con `smoothing = 0` el filtro es reactivo (`min_cutoff=2.0`, `beta=7.5`); con `smoothing = 100` prima la estabilidad (`min_cutoff=0.55`, `beta=2.0`), con `d_cutoff=1.0`.
- Aplica una segunda etapa de **estabilización** (`stabilization`, 0–100, 35 por defecto): una banda muerta radial de `MAX_DEADBAND * (stabilization / 100)` con `MAX_DEADBAND = 0.012` que ignora micro-temblores en reposo. Si el movimiento filtrado supera la banda, el cursor sigue la señal filtrada sin retraso añadido. Cuando la señal cruda es idéntica durante al menos dos fotogramas seguidos, se sigue la señal filtrada para converger al píxel exacto en lugar de quedarse en el borde de la banda.
- El controlador pasa `config.pointer.stabilization` al crear el `PointerMapper` y lo actualiza en caliente con `set_settings(region, smoothing, stabilization)`. El valor por defecto del constructor de `PointerMapper` es `0` para mantener las pruebas de mapeo exactas.
- `reset()` hace que la siguiente muestra sea inmediata (útil tras pausar o calibrar).

### PointerOutput

- Corre un hilo propio a 120 Hz que interpola la posición actual hacia el objetivo con una constante de tiempo `smooth_ms` (14 ms por defecto): `alpha = 1 - exp(-dt / tau)`.
- Los botones, el clic y la rueda se ejecutan de inmediato; antes de pulsar o hacer clic, el cursor se «ajusta» al objetivo para que el clic caiga exactamente donde apunta la mano. Al soltar un botón (`button_up`) no se ajusta ni se añade inercia: el cursor continúa suavemente desde donde estaba.
- Todo el acceso al backend está serializado con un `RLock`: el movimiento interpolado y los botones nunca se pisan.
- `release_all()` libera todos los botones del backend; el controlador lo invoca al pausar, al cambiar las acciones en caliente, durante la calibración/edición de zona y al cerrar.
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
- `set_calibration_mode(True)` hace que el worker pause el motor (guardando si ya estaba en pausa) y descarte órdenes de pausa pendientes. Al salir, solo reanuda si antes no estaba pausado. La UI obtiene la posición del índice mediante `get_probe()`. El asistente de calibración y el editor de zona usan este modo; el editor muestra una zona provisional con `set_preview_region()` que afecta a la instantánea y a la superposición, pero no al `PointerMapper` ni a la configuración guardada.
- Los cambios de configuración en caliente (`set_smoothing`, `set_stabilization`, `set_active_region`, `set_actions`, `set_hand_mode`, `set_pointer_hand`, `set_pause_with_gestures`, `set_keyboard_settings`/`set_keyboard_anchor`, etc.) se acumulan en `_settings_dirty` y el worker toma una copia bajo lock. La instantánea publica `pause_with_gestures` para que la interfaz y el HUD elijan la ayuda correcta (palma mantenida si está activada, botón/bandeja/atajo si no), y los ajustes/estado del teclado (`keyboard`, `keyboard_open`, `keyboard_rect`, `finger_points`, capa/mayúsculas) para el overlay. Las operaciones manuales del teclado (`toggle_keyboard`/`set_keyboard_open`) se encolan en `_keyboard_ops` y las aplica el worker en su siguiente fotograma; pausar o calibrar cierra el teclado. Al aplicar acciones nuevas, si cambian, llama a `engine.set_actions()` y a `output.release_all()` para no dejar ningún botón pulsado. Si cambian el modo de manos o la mano del puntero, llama a `engine.set_mode(nueva_modo, nueva_mano, now)`, ejecuta los comandos de liberación, reinicia `PointerMapper` y actualiza el snapshot.
- Al pausar, liberar o cerrar se llama a `release_all()` en el backend, que envía los eventos de subida de todos los botones aunque no consten pulsados.
- `stop()` es idempotente y `shutdown()` se invoca tanto desde `aboutToQuit` como al cerrar la ventana principal.

## Seguridad en detalle

- **Arranque simulado.** `AppConfig.sanitized()` y `_config_to_dict()` fuerzan `start_in_simulation = True`; `load_config` ignora cualquier otro valor guardado. El toggle «Control real» solo vive en memoria y en la UI.
- **Confirmación explícita.** Activar el control real abre un `QMessageBox` que explica las consecuencias y recuerda el atajo de emergencia. Si el backend real falla, el controlador revierte a simulación y muestra el error.
- **Pinza suprimida al readquirir.** Evita clics al entrar en cuadro o al reanudar con la mano cerrada.
- **Pérdida de mano.** `GestureEngine._handle_no_hand` emite el `ButtonUp` correspondiente si había una pinza o un arrastre con índice plegado pulsados; el clic derecho y el scroll no dejan estado pulsado. En modo dos manos la pérdida de la mano de acciones libera su botón, y la pérdida de la mano del puntero libera cualquier botón que mantuviera la mano de acciones (descartando incluso un `ButtonDown` del mismo fotograma); un cambio de modo o de mano del puntero libera los botones antes de cambiar.
- **Calibración y edición aisladas.** Durante el asistente y el editor, el motor está forzado a pausa, los botones liberados, la pausa por gestos no reanuda aunque esté activada y el teclado en pantalla se cierra y no puede invocarse. El asistente solo acepta la punta del índice con el índice extendido (`is_point`), exige estabilidad (dispersión máxima 7 % de la vista) y una zona mínima del 5 % de ancho y alto; la distancia mínima para pasar de una esquina a otra (`MOVE_AWAY_DISTANCE = 0.03`) es menor que ese mínimo para poder calibrar zonas del 5 %. El editor valida el mínimo de 5 % en sus 8 tiradores y en los campos X1/X2/Y1/Y2, permite colocar la zona en 0–100 % y solo persiste al pulsar «Aplicar zona»; «Cancelar» restaura la zona anterior.
- **Configuración a prueba de errores.** Carga tolerante a JSON corrupto, tipos incorrectos o valores fuera de rango, y escritura atómica mediante archivo temporal + `os.replace`. `SCHEMA_VERSION` (6) migra las configuraciones anteriores: al cargar un esquema antiguo se conservan las preferencias de la interfaz (zona, suavizado, estabilización, acciones, HUD, cámara y `scroll_gain`), los umbrales internos de gestos pasan a los valores por defecto actuales, las manos arrancan en modo de una mano con la derecha como puntero, la pausa por gestos queda desactivada, el teclado estrena sus valores por defecto y «un solo dedo»/dictado quedan activados. Así las mejoras de reconocimiento, el modo dos manos, la pausa desde los controles y el teclado llegan también a instalaciones existentes sin activar nada por sorpresa. El esquema actual valida los booleanos de `GestureSettings`/`KeyboardSettings` de forma estricta (un valor que no sea booleano vuelve al valor por defecto) y sanea idioma, tamaño, posición, escala, opacidad, permanencia y color del teclado.
- **Modelo verificado.** `ensure_model()` descarga a un archivo temporal, comprueba el SHA-256 y solo entonces lo mueve a su destino. Si el archivo existente no coincide, se reemplaza.

## Interfaz

- **Tema** (`theme.py`): paleta oscura con acento turquesa, hoja de estilos Qt y un icono de aplicación dibujado con `QPainter` (sin binarios externos).
- **MainWindow**: cabecera con estado, vista de cámara con esquinas redondeadas, tira de gesto actual con barra de sostenimiento, tres métricas (FPS, inferencia, salida), aviso discreto si la cámara baja de 15 FPS, y columna derecha con control del mouse (interruptor «Control real», botones **Pausar / Reanudar** y **Reiniciar cámara**, botón **Cerrar app** a ancho completo (variante `danger`, siempre habilitado; invoca `_quit_app()` para apagar el controlador, cerrar el HUD, ocultar la bandeja y salir de Qt, a diferencia de la «X», que solo oculta el panel en la bandeja), interruptor opcional «Pausar con gestos» —desactivado por defecto— e interruptor del HUD), tarjeta **Manos** (interruptor «Modo dos manos» y selector «Mano del puntero», que se deshabilita en modo de una mano y se sincroniza con el controlador), tarjeta **Acciones** (tres `QComboBox`: clic izquierdo, clic derecho y arrastre, con intercambio automático de disparadores en conflicto y arrastre dinámico según el clic izquierdo), tarjeta **Teclado en pantalla** (interruptor «Abrir con dos puños», botón manual mostrar/ocultar, combos de idioma/tamaño/posición/modo de pulsación, deslizadores de escala/opacidad/permanencia, colores predefinidos y personalizado, bloqueo de posición, estelas y restablecer), ajustes (**Estabilización**, **Suavizado**, **Velocidad de scroll**), botones **Calibrar zona**, **Editar zona** y **Restablecer**, y guía de gestos dinámica que se reconstruye según las acciones, el modo de manos, la pausa por gestos y el teclado: por defecto la fila de pausa indica el botón, la bandeja y `Ctrl + Alt + Espacio`; si se activa «Pausar con gestos», muestra el puño y la palma mantenidos, y la fila del teclado anuncia los dos puños durante 2 s. El menú de la bandeja también muestra/oculta el teclado. El cierre se minimiza a la bandeja si está disponible; «Cerrar app» cierra también el overlay del teclado.
- **HUD**: ventana `Tool | FramelessWindowHint | WindowStaysOnTopHint` con translucidez, vista previa, gesto actual y barra de sostenimiento; los textos salen de `presentation.gesture_display()` y se adaptan a las acciones configuradas. Se arrastra con `startSystemMove()`. Se reposiciona en la esquina superior derecha del área útil.
- **CalibrationDialog**: máquina de pasos con periodo de gracia de 1,2 s, captura la mediana de las muestras estables durante 0,65 s por esquina y calcula la zona activa a partir de las cuatro esquinas (arriba-izquierda, arriba-derecha, abajo-derecha, abajo-izquierda). Rechaza zonas menores del 5 % y muestra qué hacer en cada momento.
- **ZoneEditorDialog / ZoneCanvas** (`zone_editor.py`): diálogo modal con vista grande. Muestra la última imagen de la cámara con `KeepAspectRatio`, exterior oscurecido, rectángulo de zona y 8 tiradores (4 esquinas y 4 lados). Permite arrastrar tiradores, mover toda la zona desde dentro y editar X1/X2/Y1/Y2 en % con `QDoubleSpinBox`; mantiene el mínimo del 5 % y los límites 0–100 %. Cada cambio actualiza etiquetas, aviso de zona pequeña y la vista previa provisional del controlador; «Restablecer» vuelve a la zona por defecto, «Aplicar zona» acepta y «Cancelar» restaura la anterior. En `done()` limpia la vista previa provisional.
- **Presentación** (`presentation.py`): funciones puras que traducen `RuntimeSnapshot` a títulos, ayudas y tonos según el gesto, las acciones configuradas y el modo de manos (nombra la mano del puntero y la de acciones, avisa si falta una y antepone «Con la mano …» a las acciones en modo dos manos). En pausa, si `pause_with_gestures` está activado indica la palma mantenida (con la mano de acciones en modo dos manos); si no, indica que se reanude con **Reanudar**, la bandeja o `Ctrl + Alt + Espacio`, sin barra de sostenimiento. Con el teclado abierto o invocándose tiene prioridad: anuncia los dos puños durante 2 s y usa la barra de sostenimiento para la cuenta. `region_text()` incluye el tamaño de la zona y avisa si es pequeña. Se prueban sin Qt.
- **Accesibilidad de uso**: el atajo de emergencia aparece en el pie de la ventana, en el HUD y en el aviso de confirmación.

## Instalador oficial y releases

- La primera versión instalable sin Python se construye con **PyInstaller** en modo *onedir* + *windowed* (sin ventana de consola):
  `uv run --with pyinstaller python packaging/build_installer.py` genera `dist/AeroPointer/AeroPointer.exe` con el icono de `packaging/aeropointer.ico` y la información de versión de `pyproject.toml`, y lo comprueba ejecutando `--version` (sin abrir la interfaz ni la cámara). `packaging/generate_icon.py` regenera el `.ico` desde `make_app_pixmap()` si cambia el dibujo del icono.
- El instalador lo compila **Inno Setup 6** desde `packaging/AeroPointer.iss`: por usuario (`{localappdata}\Programs\AeroPointer`, sin administrador), en español o inglés según el sistema, con acceso en el menú Inicio y acceso opcional en el escritorio. Produce `dist/AeroPointer-Setup-<versión>.exe` y `dist/SHA256SUMS.txt`. La configuración y el modelo del usuario viven en `%LOCALAPPDATA%\AeroPointer` y **no se borran** al actualizar ni al desinstalar.
- El workflow **`.github/workflows/release.yml`** construye y publica ese artefacto en la release de GitHub cuando se crea una etiqueta `vX.Y.Z` (exige que coincida con `version` de `pyproject.toml` y de `src/aeropointer/__init__.py`). También se puede lanzar a mano con `workflow_dispatch` indicando una etiqueta existente.
- El instalador no lleva firma digital comercial: la primera ejecución puede mostrar el aviso de SmartScreen («Más información → Ejecutar de todas formas»).

## Pruebas

| Archivo | Qué cubre |
| :--- | :--- |
| `tests/test_gesture_engine.py` | Movimiento, pinza (antirrebote, histéresis, ruido), arrastre, doble pinza, clic derecho, scroll, pausa/reanudación por gestos (desactivada por defecto y activable con `pause_with_gestures`), pérdida de mano, supresión, ajustes, `ActionBindings`/`rebind_actions`/`set_actions`, tijera (cierre inmediato, umbral relativo, antirrebote, doble clic, entrada segura, dedos ligeramente curvados, convivencia con dos dedos, pausa/cambio de acciones), toque vertical (margen, pausa abajo, cancelación rápida en bajada normal), toque de índice, arrastre con índice plegado, reparto de observaciones por lateralidad, papel `POINTER`, `TwoHandGestureEngine` (clic/arrastre con dos manos, pausa opcional con mano de acciones, pérdida de mano de acciones) y `GestureRouter` (cambio de modo/mano, liberación de botones y conservación de pausa). |
| `tests/test_keyboard.py` | Layouts por idioma (ES/EN, `ñ`, símbolos) y tamaño (compacto/estándar/extendido), hit-test, geometría/posiciones del teclado, gesto de dos puños durante 2 s (apertura, cierre e interrupción), puntos de los 10 dedos solo con el teclado abierto, escritura por permanencia sin repetición, mayúsculas de un uso, capa de símbolos, repetición de ⌫, modo pinza y modo de un solo dedo (solo el índice del puntero pulsa). |
| `tests/test_voice.py` | Dictado por voz: mapeo de idioma a modelo, parciales/frases finales del `VoiceListener` con recognizer/stream falsos, vaciado al parar y extracción verificada (SHA-256) del modelo Vosk. |
| `tests/test_detector.py` | Conversión de resultados de MediaPipe a `HandObservation` con dos manos y lateralidad, descarte de manos inválidas, `detect_hands()` con marcas de tiempo crecientes y compatibilidad de `detect()`. |
| `tests/test_landmarks.py` | Características de la geometría de la mano con poses sintéticas, incluida la apertura de tijera (`scissor_ratio`) y la pose tolerante `is_scissor_pose` con dedos curvados. |
| `tests/test_filters.py` | One Euro Filter: estabilidad, seguimiento y reinicio. |
| `tests/test_pointer.py` | Mapeo de zona, suavizado, estabilización (menos temblor, seguimiento y convergencia), interpolación, botones sin saltos al soltar, scroll, cambio de backend. |
| `tests/test_config.py` | Valores seguros, saneado (zona 0–1 con mínimo 5 %, acciones, estabilización, modo de manos, booleanos de gestos y ajustes del teclado), guardado atómico, nunca persistir el control real, ida y vuelta de tijera, de `hand_mode`/`pointer_hand`, de `pause_with_gestures` y de `KeyboardSettings`, y migración de configuraciones antiguas (v1–v5) a los nuevos umbrales, al modo de una mano, con la pausa por gestos desactivada y el teclado (incluidos un solo dedo y dictado) en sus valores por defecto. |
| `tests/test_model.py` | Descarga, verificación de hash, archivos corruptos, errores. |
| `tests/test_platform.py` | Backend virtual (incluida la escritura de texto/teclas simulada), sondeo de atajo, conversión absoluta de Windows. |
| `tests/test_controller.py` | Orquestación completa con cámara/detector/backend falsos: simulación, cambio a real, atajo, calibración, errores, ajustes en vivo, estabilización y acciones persistentes, región provisional de vista previa, cambio de acciones con liberación de botones, flujo de dos manos (puntero y acciones, arrastre, mano intercambiada, cambio en caliente a una mano con liberación de botones y persistencia), pausa por gestos opcional aplicada en caliente y teclado en pantalla (apertura manual, escritura por permanencia, puntos de dedos solo abierto y gesto de dos puños). |
| `tests/test_ui.py` | Tema, HUD, MainWindow, flujo del interruptor real, combos de acciones y guía dinámica, interruptor «Pausar con gestos» y textos de pausa sin señas, botón «Cerrar app» de apagado completo, tarjeta del teclado (idioma/tamaño/posición/escala/opacidad/permanencia/color, overlay visible y puntos) y controles del modo dos manos y selector de mano del puntero, aviso de FPS, asistente de calibración (con reloj simulado), editor de zona con tiradores/campos/vista previa/restablecer/cancelar, en modo `offscreen`. |
| `tests/test_presentation.py` | Textos y tonos de estado, ayudas según acciones, modo de manos, pausa por gestos (palma frente a controles) y teclado (invocación/apertura/cierre con dos puños), tamaño y aviso de zona pequeña, superposición de la vista previa con una y dos manos y guía visual de la tijera. |
| `tests/test_cli.py` | Enrutado de comandos, `--version`, descarga y diagnóstico. |

La cobertura se ejecuta con `uv run pytest --cov=aeropointer --cov-report=term-missing`.

## Cómo extender AeroPointer

- **Nuevo backend de mouse**: implementa `MouseBackend` (`name`, `simulated`, `screen_rect`, `cursor_position`, `move_to`, `button_down`, `button_up`, `click`, `scroll`, `type_text`, `press_key`, `release_all`, `close`) y elige la implementación en `platform/factory.py`. `type_text`/`press_key` tienen implementación por defecto vacía para no romper backends existentes.
- **Nuevo layout de teclado**: añade los datos de idioma/tamaño en `core/keyboard.py` (`build_layout`) y pruébalo en `tests/test_keyboard.py`; la geometría del overlay y el hit-test usan los mismos pesos de fila.
- **Nuevo atajo global**: implementa `HotkeyPoller` (`start`, `stop`) y devuélvelo desde `create_emergency_hotkey`.
- **Nuevo gesto o umbral**: añade la lógica en `GestureEngine` con su ajuste en `GestureSettings` (se sanea y se guarda automáticamente) y pruébalo con `SyntheticHand` en `tests/conftest.py`.
- **Nuevo panel o control en la UI**: consume `RuntimeSnapshot` en `MainWindow` o `HUD`; si necesitas un dato nuevo, añádelo al snapshot en `RuntimeController._run`.
- **Perfiles por aplicación** (roadmap): el punto natural es un `ActiveWindowProbe` en `platform/` que consulte la ventana en primer plano y seleccione un `PointerSettings`/`GestureSettings` efectivo antes de llamar a `mapper.set_settings` y `engine.set_settings`.
- **Portar a otro sistema operativo**: añade el backend y el hotkey para esa plataforma en `platform/factory.py`; el resto del código no necesita cambios salvo detalles de bandeja/HUD.
