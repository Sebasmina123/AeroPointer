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

- **Puntero fluido y estable**: el cursor se interpola a 120 Hz aunque la cámara vaya a 30 FPS, con suavizado One Euro y un control de **Estabilización** que reduce el temblor en reposo sin volver lento el movimiento.
- **Zona activa a tu medida y muy pequeña**: elige un área cómoda de hasta un **5 %** por lado y colócala en cualquier parte de la vista (0–100 %). Puedes usar el asistente de cuatro esquinas o el **editor manual** con 8 tiradores, campos X1/X2/Y1/Y2 y vista previa en vivo.
- **Acciones configurables**: decide qué gesto hace clic izquierdo, clic derecho y cuánto arrastra. La **pinza** sigue siendo la opción por defecto; si te resulta incómoda, la **tijera (✌️)** y el **toque vertical** son alternativas para hacer clic sin pinzar.
- **Gestos completos**: mover, clic izquierdo, doble clic, arrastrar, clic derecho y scroll; pausa y reanudación desde los controles, con pausa por gestos opcional.
- **Teclado en pantalla**: ábrelo con los dos puños durante 2 s, escribe con un solo dedo (cada punta aparece como un punto de color sobre el teclado) y ciérralo con el mismo gesto. Idioma, tamaño, posición, color y opacidad configurables, con **dictado por voz** en local.
- **Modo dos manos opcional**: una mano mueve el puntero y la otra hace clic, arrastra y scroll. Tú eliges qué mano es cuál en la tarjeta **Manos**; el modo de una mano sigue siendo el de por defecto.
- **Modo simulación por defecto**: al abrir la app tu mouse **no** se mueve hasta que lo actives expresamente.
- **HUD flotante**: vista previa y gesto actual siempre encima, incluso con otra aplicación a pantalla completa.
- **Bandeja del sistema**: el panel se puede ocultar y AeroPointer sigue trabajando en segundo plano; el botón **Cerrar app** del panel lo apaga por completo.
- **Aviso de cámara lenta**: si la cámara baja de ~15 FPS, el panel avisa para que el puntero no parezca ir a tirones.
- **100 % local**: el modelo se descarga una vez y todo el procesamiento ocurre en tu equipo.

## Gestos

La tabla muestra la configuración **por defecto**. En la tarjeta **Acciones** del panel puedes cambiar qué gesto hace cada clic y cómo se arrastra; los cambios se aplican al instante y se guardan.

| Gesto | Cómo hacerlo | Resultado por defecto |
| :--- | :--- | :--- |
| ☝️ **Índice** | Levanta solo el índice y muévelo dentro de la zona activa. | Mueve el puntero. |
| 🤏 **Pinza** | Junta la punta del pulgar y del índice y mantenla ~0,05 s. | Clic izquierdo. |
| 🤏🤏 **Doble pinza** | Haz dos pinzas seguidas. | Doble clic. |
| 🤏➡️ **Pinza + mover** | Mantén la pinza y desplaza la mano más de lo que permite un temblor. | Arrastrar y soltar. |
| ✂️ **Tijera** | Levanta índice y medio como ✌️, sepáralos y junta las puntas como unas tijeras; para otro clic vuelve a separarlos. | Alternativa recomendada: clic izquierdo sin mover el cursor. |
| 👆 **Toque vertical** | Desde apuntar, baja el índice y súbelo (~4 % de la altura de la vista) sin cambiar de sitio. | Alternativa: clic en el punto anterior sin desplazar el cursor. |
| ☝️ **Toque de índice** | Desde apuntar, pliega el índice y vuelve a extenderlo rápido. | Alternativa: clic en el punto anterior. |
| ✌️ **Toque con dos dedos** | Levanta índice y medio (✌️), ciérralos un instante como un puño suave y vuelve a abrirlos. | Clic derecho. |
| 🖐️ **Tres dedos** | Levanta índice, medio y anillo y sube o baja la mano. | Scroll arriba / abajo. |
| ⌨️ **Dos puños** | Cierra las dos manos en puño y mantenlas 2 s. | Abre o cierra el teclado en pantalla (si «Abrir con dos puños» está activado). |

### Pausa y reanudación

Por defecto **ningún gesto pausa la app**: así el puño o la palma no interrumpen el movimiento ni los clics sin querer. Para pausar o reanudar usa el botón **Pausar / Reanudar** de la tarjeta **Control del mouse**, la opción del mismo nombre en el menú de la **bandeja** o el atajo global `Ctrl + Alt + Espacio` (pausa o reanuda al instante y libera cualquier botón pulsado).

Si aun así quieres pausar con señas, activa **Pausar con gestos** en la tarjeta **Control del mouse**. Con esa opción activada:

- **✊ Puño mantenido** (~0,6 s): pausa los gestos.
- **🖐️ Palma mantenida** (~0,6 s): reanuda los gestos.
- En **modo dos manos**, estas señas las hace la mano de acciones.

### Teclado en pantalla

Con la opción **Abrir con dos puños** activada (por defecto), mantén **las dos manos en puño ✊✊ durante 2 segundos** y aparecerá el teclado; repite el gesto para cerrarlo. El panel y el HUD muestran el progreso de la cuenta. Mientras aparece, se está invocando o está abierto, los gestos normales del mouse quedan suspendidos para que no interfieran, y se liberan los botones que estuvieran pulsados.

- **Puntos por dedo**: solo con el teclado abierto, cada punta de dedo se dibuja sobre el teclado con su color y etiqueta (izquierda/derecha y dedo). Con el teclado cerrado no aparece ningún punto.
- **Escribir con un solo dedo**: por defecto (**Un solo dedo** activado) solo el **índice de la mano del puntero** escribe; el resto de puntas se dibujan pero no pulsan teclas, para que no se escriba cualquier cosa al pasar la mano. Coloca ese índice sobre una tecla y mantenlo un instante (tiempo de permanencia ajustable, 450 ms por defecto); una barra bajo la tecla muestra el progreso. También puedes elegir el modo **pinza sobre la tecla**. Si desactivas **Un solo dedo**, vuelven a pulsar índice y medio de ambas manos. El texto se escribe en la aplicación que tenga el foco, sin que el teclado lo robe. En simulación no se escribe nada fuera de la app.
- **Dictado por voz**: pulsa **🎙 Escuchar** en la tarjeta **Teclado en pantalla** (o activa **Dictado por voz** en la bandeja) y habla: lo reconocido aparece en directo y cada frase se escribe en la aplicación activa. La primera vez se descarga el modelo de voz del idioma elegido (~40 MB, verificado); después todo es **local** —el audio no se guarda ni se envía— y usa el micrófono predeterminado de Windows. Habla cerca del micrófono y en un entorno silencioso para mayor precisión.
- **Mini botón en el teclado**: cuando el teclado está abierto, su barra superior muestra un **mini botón de micrófono 🎙 separado** (y el de cerrar `×`): púlsalo con el **mouse real** o mantén sobre él el dedo que escribe (permanencia/pinza, igual que una tecla) y el dictado se activa o se detiene al instante, sin abrir el panel.
- **Idioma y tamaño**: Español (España), Español (Latinoamérica), English (US) y English (UK), con mayúsculas, bloqueo de mayúsculas y capa de símbolos (`123`/`ABC`). Tamaños **Compacto** (menos teclas), **Estándar** y **Extendida** (F1–F12, flechas e inicio/fin).
- **Personalizarlo**: en la tarjeta **Teclado en pantalla** puedes ajustar escala, posición predefinida, opacidad, color de acento (predefinidos o personalizado), permanencia, modo de pulsación, bloqueo de posición y estelas de los dedos. También puedes **arrastrarlo** desde su barra superior y **redimensionarlo** desde la esquina inferior derecha. Todo se guarda automáticamente.
- Si el gesto se interrumpe porque una mano se abre o sale del encuadre, la cuenta de 2 s empieza de nuevo.

### Modo dos manos (opcional)

En la tarjeta **Manos** activa **Modo dos manos** y elige la **Mano del puntero** (la derecha por defecto). La otra mano se convierte en la **mano de acciones**:

- La mano del puntero **solo mueve** el cursor cuando levanta el índice; no hace clics, scroll ni pausa.
- La mano de acciones hace los clics, el scroll y el arrastre según la tarjeta **Acciones** (y la pausa por gestos solo si activas **Pausar con gestos**).
- Para **arrastrar**, mantén pulsado el botón con la mano de acciones (por ejemplo, con la pinza) y mueve la mano del puntero; al soltar el botón termina el arrastre.
- Si la mano de acciones desaparece, se suelta cualquier botón pulsado y la mano del puntero puede seguir moviendo. Si desaparece la mano del puntero con un botón pulsado, también se suelta. Durante la pausa el puntero queda congelado.
- En la vista previa cada mano se dibuja con su color y su etiqueta («Puntero» en turquesa, «Acciones» en ámbar), y la guía de tijera se muestra sobre la mano de acciones.
- Puedes cambiar de modo o de mano en caliente: se sueltan los botones antes del cambio y la pausa se conserva.

MediaPipe deduce la lateralidad de cada mano en la imagen espejada; si no la da, se usa la mitad izquierda o derecha del encuadre. Si la detección confunde las manos, mantén ambas completas y con la palma hacia la cámara.

### Acciones configurables

En la tarjeta **Acciones** puedes elegir:

- **Clic izquierdo**: Pinza (por defecto), Tijera (✌️), Toque vertical, Toque de índice o Toque de dos dedos.
- **Clic derecho**: Toque de dos dedos (por defecto), Pinza, Tijera (✌️), Toque vertical o Toque de índice.
- **Arrastrar**: Pinza (por defecto), Índice plegado (pliega el índice, mueve la mano y extiéndelo para soltar) o Ninguno.

Reglas que aplica la app automáticamente:

- El clic izquierdo y el derecho **no pueden compartir disparador**. Si eliges uno que ya estaba asignado al otro, se intercambian.
- Si el clic izquierdo es **Pinza**, arrastrar usa la pinza automáticamente.
- Si el clic izquierdo **no es Pinza** (un toque o la tijera), puedes elegir arrastrar con **Índice plegado** o **Ninguno** (no con pinza).
- La guía de gestos, la tira de estado y el HUD se adaptan al esquema que elijas.

Detalles que conviene conocer:

- **Histéresis y antirrebote** en la pinza: hace falta acercar los dedos por debajo de un umbral y separarlos por encima de otro más alto, durante un tiempo mínimo. Un roce no dispara clics.
- **Pinza al aparecer la mano**: si la mano entra en cuadro con la pinza ya cerrada, AeroPointer espera a que la abras para evitar clics accidentales.
- **Tijera (✌️)**: levanta índice y medio, sepáralos y junta solo las puntas, como si cerraras unas tijeras; no hace falta doblar los dedos ni cerrar el puño, y puedes curvarlos ligeramente al juntarlos. El umbral se adapta a la apertura de cada gesto: con un ✌️ muy abierto basta con cerrarlo bastante y con uno moderado al juntar las puntas. Un cierre claro dispara el clic al instante (también con cámaras lentas); mantener las puntas juntas no repite clics y dos cierres seguidos hacen doble clic. Tienes que mostrar los dedos separados antes de juntarlos, así que entrar en cuadro con la tijera ya cerrada no dispara nada. El clic se hace donde esté el cursor en ese momento. Si la tijera coincide con el toque de dos dedos, tras un clic de tijera se ignora un posible toque accidental durante un instante.
- **Guía visual de la tijera**: mientras Tijera está asignada a un clic, la vista previa marca la punta del dedo medio con una bolita igual que la del índice, une ambas puntas y muestra una etiqueta: «Tijera lista» cuando están separados y el gesto está armado, «Separa y junta» si detecta ✌️ pero aún no se ha abierto lo suficiente, «Cierra» mientras se cierran y «Clic» cuando el clic se ha disparado (se mantiene hasta que vuelves a separar los dedos).
- **Toque vertical**: al bajar el índice (~4 % de la altura) se congela el cursor para que el amago no lo desplace; si el dedo vuelve cerca del punto de partida (hasta ~2,6 % de margen) en menos de ~0,9 s, se hace clic exactamente ahí. Si el dedo sigue bajando demasiado o se queda abajo sin empezar a volver durante ~0,35 s, se interpreta como movimiento normal y el cursor se reanuda pronto. Dos toques seguidos equivalen a doble clic.
- **Toque de dos dedos**: levanta índice y medio (✌️), ciérralos un instante y vuelve a abrirlos. El cierre puede durar entre ~0,03 y 0,4 s, con hasta ~1 s en total, para que funcione también con cámaras lentas (~10 FPS). Si mantienes el puño ~0,6 s no hace clic (y pausa solo si activaste **Pausar con gestos**).
- **Toque de índice**: al plegar el índice se guarda el punto al que apuntabas; al extenderlo rápido se hace clic en ese punto. Mantenerlo plegado ~0,6 s no hace clic; si activaste **Pausar con gestos**, pausa (la barra de progreso aparece tras la ventana de toque para evitar parpadeos). No dispara clic al entrar en cuadro ni al reanudar.
- **Arrastrar con índice plegado**: con el índice recogido, mover la mano más de lo que permite un temblor pulsa y arrastra; al extender el índice se suelta. Si se pierde la mano, se pausa o se cambia de acciones, el botón se libera.
- **Scroll proporcional**: la velocidad depende de cuánto muevas la mano con tres dedos.
- **Pausa sin señas por defecto**: ningún gesto pausa la app; la palma nunca pausa. Si activas **Pausar con gestos**, el puño mantenido pausa y la palma mantenida solo reanuda.
- **Temblor**: el deslizador **Estabilización** (35 por defecto) añade una banda muerta que ignora micro-temblores sin apenas retraso; **Suavizado** ajusta el filtro One Euro y la inercia del cursor. Si la zona activa es muy pequeña, el panel te avisa de que el puntero puede volverse más sensible.

## Seguridad y privacidad

AeroPointer está pensado para usarse sin miedo en un equipo real:

- **Siempre arranca en simulación.** El estado del interruptor «Control real del mouse» nunca se guarda en la configuración: cada vez que abres la app, el mouse está a salvo hasta que pulses el interruptor y confirmes el aviso.
- **Atajo de emergencia global: `Ctrl + Alt + Espacio`.** Pausa o reanuda al instante desde cualquier aplicación y libera de inmediato cualquier botón que estuviera pulsado. No instala hooks de teclado ni pide permisos de administrador.
- **Liberación automática de botones** si se pierde la mano (en modo dos manos, cualquiera de las dos), si se pausa, si se cambia de modo o de mano del puntero, si se cierra la app, si falla la salida del puntero o si cambias las acciones mientras hay un botón pulsado.
- **Calibración y edición sin efectos colaterales**: mientras el asistente o el editor de zona están abiertos, los gestos se suspenden y la pausa por gestos no puede reanudar la sesión aunque esté activada. El editor solo muestra una zona provisional en la vista previa hasta que pulsas «Aplicar zona»; «Cancelar» conserva la zona anterior.
- **Sin imágenes guardadas ni enviadas.** Los fotogramas viven solo en memoria: no se escriben en disco, no se suben a ningún servidor y no hay telemetría. La única descarga de red es el modelo público de manos (~8 MB), verificado con SHA-256.
- **Sin dependencias nativas opacas**: el movimiento y los clics se inyectan con `SendInput` mediante `ctypes`, y MediaPipe/OpenCV se ejecutan en local.

## Instalación

### Requisitos

- Windows 10 u 11 (64 bits). La arquitectura está separada por plataformas para portarla en el futuro.
- Una webcam.
- Para compilar desde el código fuente: [Python 3.12](https://www.python.org/downloads/) y [uv](https://docs.astral.sh/uv/) (recomendado).

### Instalador oficial (recomendado)

Descarga **AeroPointer-Setup-<versión>.exe** desde la [página de releases](https://github.com/Sebasmina123/AeroPointer/releases/latest) y ejecútalo: **no necesitas Python ni la terminal**. El instalador es por usuario (no pide administrador), crea el acceso en el menú Inicio (y en el Escritorio si marcas esa casilla) y se desinstala desde «Aplicaciones instaladas» de Windows. Tu configuración, el modelo ya descargado y los registros se conservan al actualizar o desinstalar.

> El instalador no lleva firma digital comercial, así que Windows SmartScreen puede mostrar un aviso la primera vez: pulsa **Más información → Ejecutar de todas formas** si confías en la descarga. En la misma página de la release tienes `SHA256SUMS.txt` para verificar la integridad del archivo.

### Desde el código fuente, con uv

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

1. **Abre la app**: desde el menú Inicio o el acceso directo del escritorio si instalaste el instalador oficial; en desarrollo, con `uv run aeropointer`.
2. **Colócate frente a la cámara**: con buena luz frontal y la mano a unos 40–80 cm. Verás tu mano en la vista previa con el esqueleto dibujado.
3. **Prueba en simulación**: el indicador superior dirá «Simulación». La vista previa muestra el puntero virtual y la zona activa; el mouse real no se mueve.
4. **Ajusta tu zona** (opcional pero muy recomendado): pulsa **Calibrar zona** y sigue las cuatro esquinas que propone el asistente, o pulsa **Editar zona** para colocar y redimensionar la zona manualmente con 8 tiradores, arrastrando toda la zona o escribiendo X1/X2/Y1/Y2 en %. Puedes hacerla tan pequeña como un 5 % por lado y situarla en cualquier parte de la vista (0–100 %). Cuanto más cómoda sea, menos tendrás que estirar el brazo.
5. **Elige tus acciones y manos** (opcional): en la tarjeta **Acciones** decide qué gesto hace clic izquierdo, clic derecho y cómo se arrastra. Por defecto todo funciona con pinza; si prefieres no pinzar, prueba **Tijera (✌️)** o **Toque vertical** como clic izquierdo. En la tarjeta **Manos** puedes activar el **Modo dos manos** y elegir qué mano mueve el puntero; la otra hará los clics.
6. **Activa el control real**: pulsa el interruptor **Control real del mouse** y confirma el aviso. El indicador pasará a «En vivo».
7. **Para pausar**: pulsa **Pausar**, elige **Pausar** en la bandeja o usa `Ctrl + Alt + Espacio`. Para volver, pulsa **Reanudar** o repite el atajo. Si activaste **Pausar con gestos**, también funcionan el puño y la palma mantenidos ~0,6 s.
8. **Para escribir**: mantén los dos puños 2 s para abrir el teclado y escribe con el índice de la mano del puntero; repite el gesto para cerrarlo. O pulsa **🎙 Escuchar** y habla para escribir por voz. Personaliza todo en la tarjeta **Teclado en pantalla**.
9. **Ajusta la sensación**: **Estabilización** reduce el temblor en reposo, **Suavizado** regula la reacción del filtro y **Velocidad de scroll** la rueda. Se aplican al instante y se guardan solos.
10. **HUD flotante**: puedes activarlo o desactivarlo desde el panel o desde la bandeja. Arrástralo por cualquier zona libre para colocarlo donde quieras.
11. **Cerrar**: la «X» oculta el panel en la bandeja del sistema y AeroPointer sigue activo en segundo plano. Para apagarlo del todo, pulsa **Cerrar app** en la tarjeta **Control del mouse** (o **Salir** en el menú de la bandeja).

### Consejos para que los gestos respondan bien

- Mantén la mano **dentro de la zona activa** y con la palma orientada hacia la cámara.
- Para hacer pinza, junta las yemas del pulgar y del índice; no hace falta apretar.
- Para la **tijera**, levanta índice y medio, sepáralos y junta solo las puntas; sepáralos de nuevo antes del siguiente clic. No hace falta cerrar el puño ni mantener los dedos totalmente rectos. Fíjate en la vista previa: deben salir dos bolitas (índice y medio) y la etiqueta «Tijera lista» al separarlos.
- Para el **toque vertical**, haz un amago corto hacia abajo y vuelve al punto de partida; no hace falta bajar mucho ni mover toda la mano.
- Haz los movimientos de scroll con tres dedos claramente separados del pulgar y del meñique.
- Si el cursor tiembla, sube **Estabilización** y luego **Suavizado**; si lo notas lento, bájalos. Si la zona activa es muy pequeña, el temblor se amplifica: compensa con más estabilización.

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
| `config.json` | Ajustes de cámara, zona activa, estabilización, suavizado, acciones, modo de manos, scroll, pausa por gestos opcional, teclado en pantalla y preferencia del HUD. |
| `models\hand_landmarker.task` | Modelo de detección de manos (regenerable con `download-model`). |
| `logs\aeropointer.log` | Registro rotativo de la última ejecución (máximo ~3 MB). |

- La configuración se escribe de forma **atómica** y se sanea al cargar: valores fuera de rango o tipos incorrectos vuelven a sus valores por defecto. Las configuraciones anteriores se migran conservando tus preferencias; las que no tenían modo de manos arrancan en modo de una mano con la derecha como puntero, todas arrancan con **Pausar con gestos** desactivado, las anteriores al esquema v5 estrenan el teclado con sus valores por defecto, y las anteriores a v6 estrenan **Un solo dedo** y el dictado activados.
- Puedes forzar otra ubicación del modelo con la variable de entorno `AEROPOINTER_MODEL`.
- El botón **Restablecer** devuelve la zona activa, la estabilización, el suavizado y la velocidad de scroll a sus valores iniciales; las acciones configurables y la pausa por gestos se conservan.
- La zona activa puede colocarse en cualquier parte de la vista (0–100 % en ambos ejes) y debe medir al menos un **5 %** de ancho y de alto; si se intenta hacer más pequeña, se restablece el eje afectado a la zona por defecto.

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
┌────────────────────┐    zona activa + One Euro + estabilización                    │
│ MouseBackend       │ ◀──────────── PointerMapper ◀────────────────────────────────┘
│ SendInput / virtual│
└────────────────────┘
```

- **`core/`** es código puro sin cámara ni Qt: tipos de comandos, geometría de la mano, filtros One Euro y el `GestureEngine` con `ActionBindings`, que se prueba con manos sintéticas.
- **`vision/`** encapsula la captura OpenCV, la descarga/verificación del modelo, el detector MediaPipe y el dibujo de la vista previa.
- **`platform/`** aísla el sistema operativo: `WindowsMouseBackend` (`SendInput` + DPI awareness), el backend virtual de simulación y el sondeo del atajo global.
- **`runtime/`** orquesta todo en un hilo de trabajo: `RuntimeController` (cámara → detector → motor → puntero) y `PointerOutput`, que interpola el cursor a 120 Hz y serializa movimiento y botones con un lock. `PointerMapper` aplica zona activa, One Euro y estabilización.
- **`ui/`** es la capa PySide6: panel, HUD, asistente de calibración, editor manual de zona, tema oscuro y bandeja. Solo se comunica con el controlador mediante callbacks convertidos en señales Qt.

En [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) tienes el detalle de cada módulo, la prioridad de gestos, el modelo de hilos y cómo extender AeroPointer.

## Solución de problemas

| Síntoma | Qué probar |
| :--- | :--- |
| «No se pudo abrir la cámara» | Cierra otras apps que usen la webcam (Teams, Zoom, OBS…), reconecta la cámara y pulsa **Reiniciar cámara**. Ejecuta `aeropointer doctor`. |
| La app no descarga el modelo | Comprueba la conexión y ejecuta `aeropointer download-model`. Si tienes el archivo en otro sitio, define `AEROPOINTER_MODEL` con su ruta. |
| El mouse no se mueve | Revisa que el indicador diga «En vivo» y no «Simulación» ni «En pausa». Si perdiste la mano de vista, vuelve a colocarla en cuadro. |
| El cursor tiembla o va lento | Sube **Estabilización** y luego **Suavizado** si tiembla; bájalos si lo notas lento. Si la zona activa es muy pequeña, agrándala o sube la estabilización. |
| La cámara va lenta y aparece un aviso de FPS | Cierra otras apps que usen la webcam o el procesador, mejora la iluminación o reinicia la cámara. Con menos de ~15 FPS el puntero puede ir a tirones. |
| El toque vertical no hace clic | Baja y sube el índice de forma breve sin bajar más de ~16 % de la altura ni tardar más de ~0,9 s; si el gesto se alarga o el dedo se queda abajo se interpreta como movimiento. |
| La tijera no hace clic | Comprueba en la vista previa que aparecen dos bolitas (índice y medio) y la etiqueta «Tijera lista» al separarlos. Si solo sale la del índice, el dedo medio no se está detectando como levantado: extiéndelo más y mantén anular y meñique recogidos. Si sale «Separa y junta», separa más índice y medio antes de juntarlos. También puedes curvar ligeramente los dedos al cerrar; no hace falta cerrar el puño. |
| Los gestos no se detectan bien | Busca luz frontal, evita fondos con mucho movimiento y mantén la mano completa dentro del encuadre. |
| El modo dos manos no hace clic o mueve con la mano equivocada | Mira en la vista previa qué mano lleva la etiqueta «Puntero» y cuál «Acciones»; si están cambiadas, invierte **Mano del puntero** en la tarjeta **Manos**. Recuerda que en modo dos manos una mano solo mueve y la otra solo hace clics, scroll y arrastre (y la pausa por gestos si la activas). |
| El puño o la palma ya no pausan | Es lo esperado: por defecto la pausa está solo en el botón **Pausar**, la bandeja y `Ctrl + Alt + Espacio`. Si quieres recuperar las señas, activa **Pausar con gestos** en la tarjeta **Control del mouse**. |
| El teclado no aparece con los dos puños | Asegúrate de que ambas manos estén completas y reconocidas como puño (izquierda y derecha) durante 2 s seguidos, sin abrir los dedos, y de que **Abrir con dos puños** esté activado en la tarjeta **Teclado en pantalla**. También puedes abrirlo con el botón **Mostrar teclado**. |
| El teclado aparece pero no escribe | Con **Un solo dedo** activado, solo el índice de la mano del puntero escribe: manténlo sobre una tecla hasta completar la barra de permanencia (o haz pinza si elegiste ese modo). Los demás dedos solo muestran su punto. En simulación el texto no sale de la app: activa el control real para escribir en otras aplicaciones. |
| El dictado por voz no escucha o no escribe | Pulsa **🎙 Escuchar** y concede el micrófono si Windows lo pide; la primera vez se descarga el modelo de voz (~40 MB). Revisa que el micrófono predeterminado de Windows sea el correcto y habla cerca de él. En simulación el texto dictado no sale de la app: activa el control real para escribir en otras aplicaciones. |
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
- [x] Editor manual de zona activa (mínimo 5 %, colocable en cualquier parte) y estabilización ajustable.
- [x] Acciones configurables con tijera, toque vertical y toque de índice como alternativas a la pinza.
- [x] Modo dos manos opcional con mano del puntero y mano de acciones configurables.
- [x] HUD flotante, bandeja del sistema y atajo global de emergencia.
- [ ] Instalador de Windows (MSI/Inno Setup) con acceso directo y arranque automático opcional.
- [ ] Selector de cámara y resolución desde la interfaz.
- [ ] Soporte para macOS y Linux (el backend de puntero ya está aislado tras `MouseBackend`).
- [ ] Más gestos configurables (gesto de deshacer, cambiar de escritorio, etc.).

## Contribuir y licencia

Las contribuciones son bienvenidas: abre un *issue* con tu idea o error (incluye la salida de `aeropointer doctor` si es un problema técnico) o envía un *pull request* siguiendo [`CONTRIBUTING.md`](CONTRIBUTING.md).

Publicado bajo la licencia [MIT](LICENSE). AeroPointer usa [MediaPipe](https://ai.google.dev/edge/mediapipe), [OpenCV](https://opencv.org/), [PySide6](https://doc.qt.io/qtforpython-6/) y [platformdirs](https://github.com/platformdirs/platformdirs), cada uno con sus propias licencias.
