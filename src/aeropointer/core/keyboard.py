"""Teclado en pantalla: layouts, ajustes y motor puro de interacción.

El motor no conoce Qt ni el sistema operativo: recibe las observaciones de
las manos, detecta el gesto de invocación (dos puños mantenidos 2 s), sigue
las puntas de todos los dedos y decide qué teclas se pulsan. La salida de
este módulo son textos y teclas especiales que el controlador entrega al
backend de puntero/teclado.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from aeropointer.core.gesture_engine import observation_side
from aeropointer.core.landmarks import FINGER_NAMES, FINGERTIP_INDEX, HandGeometry
from aeropointer.core.mathutil import clamp
from aeropointer.core.types import HandObservation, HandSide

SUMMON_SECONDS = 2.0
DEFAULT_ACCENT = "#38D6BE"
# Fracción superior del teclado reservada a la barra de título (micrófono y
# cierre). El overlay dibuja las teclas justo debajo de esta fracción y el
# motor hace el hit-test sobre el resto, así ambos coinciden siempre.
KEYBOARD_TITLE_FRACTION = 0.14
VOICE_KEY_ID = "special:voice"
CLOSE_KEY_ID = "special:keyboard_close"
_PRESSABLE_FINGERS = ("index", "middle")
_PINCH_PRESS_RATIO = 0.30

# Color de cada dedo (RGB para la interfaz y BGR para la vista previa OpenCV).
FINGER_COLORS: dict[str, str] = {
    "thumb": "#FFB454",
    "index": "#38D6BE",
    "middle": "#6AAEFF",
    "ring": "#C792FF",
    "pinky": "#FF7AB6",
}
FINGER_COLORS_BGR: dict[str, tuple[int, int, int]] = {
    "thumb": (84, 180, 255),
    "index": (190, 214, 56),
    "middle": (255, 170, 106),
    "ring": (255, 146, 199),
    "pinky": (182, 122, 255),
}


class KeyboardLanguage(StrEnum):
    ES_ES = "es_es"
    ES_LATAM = "es_latam"
    EN_US = "en_us"
    EN_UK = "en_uk"


class KeyboardSize(StrEnum):
    COMPACT = "compact"
    STANDARD = "standard"
    EXTENDED = "extended"


class KeyboardPosition(StrEnum):
    BOTTOM = "bottom"
    CENTER = "center"
    TOP = "top"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_RIGHT = "bottom_right"
    TOP_LEFT = "top_left"
    TOP_RIGHT = "top_right"
    CUSTOM = "custom"


class KeyboardLayer(StrEnum):
    LETTERS = "letters"
    SYMBOLS = "symbols"


class KeyboardPressMode(StrEnum):
    DWELL = "dwell"  # mantener la punta sobre la tecla
    PINCH = "pinch"  # pinza pulgar-índice sobre la tecla


class KeyKind(StrEnum):
    CHAR = "char"
    SPACE = "space"
    ENTER = "enter"
    BACKSPACE = "backspace"
    SHIFT = "shift"
    LAYER = "layer"
    TAB = "tab"
    SPECIAL = "special"


@dataclass(frozen=True, slots=True)
class KeySpec:
    """Una tecla del layout: identidad estable, etiqueta y acción."""

    id: str
    label: str
    kind: KeyKind
    text: str | None = None
    special: str | None = None
    weight: float = 1.0


VOICE_KEY = KeySpec(
    id=VOICE_KEY_ID,
    label="🎙",
    kind=KeyKind.SPECIAL,
    special="voice_toggle",
)
CLOSE_KEY = KeySpec(
    id=CLOSE_KEY_ID,
    label="×",
    kind=KeyKind.SPECIAL,
    special="keyboard_close",
)


@dataclass(frozen=True, slots=True)
class KeyboardLayout:
    """Filas de teclas ya resueltas para un idioma/tamaño/capa/mayúsculas."""

    language: KeyboardLanguage
    size: KeyboardSize
    layer: KeyboardLayer
    shifted: bool
    rows: tuple[tuple[KeySpec, ...], ...]

    def all_keys(self) -> tuple[KeySpec, ...]:
        return tuple(key for row in self.rows for key in row)

    def aspect(self) -> float:
        """Relación ancho/alto aproximada (unidades de tecla por fila)."""
        if not self.rows:
            return 3.0
        width_units = max(sum(key.weight for key in row) for row in self.rows)
        return max(width_units / len(self.rows), 0.1)

    def hit_test(self, u: float, v: float) -> KeySpec | None:
        """Tecla en la posición normalizada ``(u, v)`` dentro del teclado."""
        if not (0.0 <= u < 1.0 and 0.0 <= v < 1.0) or not self.rows:
            return None
        row = self.rows[min(int(v * len(self.rows)), len(self.rows) - 1)]
        total = sum(key.weight for key in row)
        cursor = 0.0
        for key in row:
            cursor += key.weight / total
            if u < cursor:
                return key
        return row[-1]


# --------------------------------------------------------------------- ajustes
@dataclass(frozen=True, slots=True)
class KeyboardSettings:
    """Preferencias persistentes del teclado en pantalla."""

    gesture_enabled: bool = True
    language: KeyboardLanguage = KeyboardLanguage.ES_ES
    size: KeyboardSize = KeyboardSize.STANDARD
    position: KeyboardPosition = KeyboardPosition.BOTTOM
    anchor_x: float = 0.19
    anchor_y: float = 0.60
    scale: float = 1.0
    opacity: int = 82
    accent: str = DEFAULT_ACCENT
    dwell_ms: int = 450
    press_mode: KeyboardPressMode = KeyboardPressMode.DWELL
    lock_position: bool = False
    show_trails: bool = True
    single_finger: bool = True
    voice_enabled: bool = True

    def sanitized(self) -> KeyboardSettings:
        language = (
            self.language
            if isinstance(self.language, KeyboardLanguage)
            else KeyboardLanguage.ES_ES
        )
        size = self.size if isinstance(self.size, KeyboardSize) else KeyboardSize.STANDARD
        position = (
            self.position
            if isinstance(self.position, KeyboardPosition)
            else KeyboardPosition.BOTTOM
        )
        press_mode = (
            self.press_mode
            if isinstance(self.press_mode, KeyboardPressMode)
            else KeyboardPressMode.DWELL
        )
        accent = self.accent.strip().upper() if isinstance(self.accent, str) else ""
        if re.fullmatch(r"#[0-9A-F]{6}", accent) is None:
            accent = DEFAULT_ACCENT

        def finite(value: object, default: float) -> float:
            try:
                number = float(value)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                return default
            return number if math.isfinite(number) else default

        return replace(
            self,
            gesture_enabled=bool(self.gesture_enabled),
            language=language,
            size=size,
            position=position,
            anchor_x=clamp(finite(self.anchor_x, 0.19), 0.0, 1.0),
            anchor_y=clamp(finite(self.anchor_y, 0.60), 0.0, 1.0),
            scale=clamp(finite(self.scale, 1.0), 0.6, 1.6),
            opacity=int(clamp(int(self.opacity), 35, 98)),
            accent=accent,
            dwell_ms=int(clamp(int(self.dwell_ms), 200, 1200)),
            press_mode=press_mode,
            lock_position=bool(self.lock_position),
            show_trails=bool(self.show_trails),
            single_finger=bool(self.single_finger),
            voice_enabled=bool(self.voice_enabled),
        )


# ------------------------------------------------------------------ geometría
def base_width_fraction(size: KeyboardSize) -> float:
    """Fracción de ancho de pantalla del teclado con escala 1,0."""
    return {
        KeyboardSize.COMPACT: 0.46,
        KeyboardSize.STANDARD: 0.62,
        KeyboardSize.EXTENDED: 0.80,
    }[size]


def keyboard_rect_norm(
    settings: KeyboardSettings,
    screen_aspect: float,
    layout_aspect: float,
) -> tuple[float, float, float, float]:
    """Rectángulo normalizado (x, y, ancho, alto) del teclado en pantalla."""
    clean = settings.sanitized()
    aspect = screen_aspect if screen_aspect > 0 else 16 / 9
    lay_aspect = max(layout_aspect, 0.1)
    width = clamp(base_width_fraction(clean.size) * clean.scale, 0.25, 0.96)
    # La altura total incluye la barra de título; las teclas ocupan el resto.
    keys_height = width * aspect / lay_aspect
    height = keys_height / (1.0 - KEYBOARD_TITLE_FRACTION)
    if height > 0.92:
        height = 0.92
        keys_height = height * (1.0 - KEYBOARD_TITLE_FRACTION)
        width = keys_height * lay_aspect / aspect
    x = clamp(clean.anchor_x, 0.0, max(1.0 - width, 0.0))
    y = clamp(clean.anchor_y, 0.0, max(1.0 - height, 0.0))
    return x, y, width, height


def preset_anchor(
    preset: KeyboardPosition, width: float, height: float
) -> tuple[float, float]:
    """Ancla (esquina superior izquierda normalizada) para una posición preset."""
    margin_x = 0.03
    margin_y = 0.04
    positions = {
        KeyboardPosition.BOTTOM: ((1.0 - width) / 2, 1.0 - height - margin_y),
        KeyboardPosition.CENTER: ((1.0 - width) / 2, (1.0 - height) / 2),
        KeyboardPosition.TOP: ((1.0 - width) / 2, margin_y),
        KeyboardPosition.BOTTOM_LEFT: (margin_x, 1.0 - height - margin_y),
        KeyboardPosition.BOTTOM_RIGHT: (1.0 - width - margin_x, 1.0 - height - margin_y),
        KeyboardPosition.TOP_LEFT: (margin_x, margin_y),
        KeyboardPosition.TOP_RIGHT: (1.0 - width - margin_x, margin_y),
        KeyboardPosition.CUSTOM: (0.0, 0.0),
    }
    x, y = positions[preset]
    return (
        clamp(x, 0.0, max(1.0 - width, 0.0)),
        clamp(y, 0.0, max(1.0 - height, 0.0)),
    )


def with_position_preset(
    settings: KeyboardSettings,
    preset: KeyboardPosition,
    screen_aspect: float,
    layout_aspect: float,
) -> KeyboardSettings:
    """Copia de los ajustes con el ancla calculada para ``preset``."""
    clean = settings.sanitized()
    if preset is KeyboardPosition.CUSTOM:
        return replace(clean, position=KeyboardPosition.CUSTOM)
    _, _, width, height = keyboard_rect_norm(clean, screen_aspect, layout_aspect)
    x, y = preset_anchor(preset, width, height)
    return replace(clean, position=preset, anchor_x=x, anchor_y=y)


# --------------------------------------------------------------------- layouts
_LETTER_ROWS: dict[KeyboardLanguage, tuple[str, str, str]] = {
    KeyboardLanguage.ES_ES: ("qwertyuiop", "asdfghjklñ", "zxcvbnm,."),
    KeyboardLanguage.ES_LATAM: ("qwertyuiop", "asdfghjklñ", "zxcvbnm,."),
    KeyboardLanguage.EN_US: ("qwertyuiop", "asdfghjkl;'", "zxcvbnm,."),
    KeyboardLanguage.EN_UK: ("qwertyuiop", "asdfghjkl;'", "zxcvbnm,."),
}
_NUMBER_SHIFTED: dict[KeyboardLanguage, str] = {
    KeyboardLanguage.ES_ES: "!@#$%^&*()",
    KeyboardLanguage.ES_LATAM: "!@#$%^&*()",
    KeyboardLanguage.EN_US: "!@#$%^&*()",
    KeyboardLanguage.EN_UK: "!@#$%^&*()",
}
_SYMBOL_ROWS: dict[KeyboardLanguage, tuple[str, str, str]] = {
    KeyboardLanguage.ES_ES: ("1234567890", "¡!¿?@#$%^&*()", "[]{};:<>|/~`"),
    KeyboardLanguage.ES_LATAM: ("1234567890", "¡!¿?@#$%^&*()", "[]{};:<>|/~`"),
    KeyboardLanguage.EN_US: ("1234567890", "!@#$%^&*()_+", "-=[]{};:'\",."),
    KeyboardLanguage.EN_UK: ("1234567890", "!@#$%^&*()_+", "-=[]{};:'\",."),
}


def _char_key(char: str, *, shifted: bool = False) -> KeySpec:
    text = char.upper() if shifted and char.isalpha() else char
    return KeySpec(id=f"char:{char}", label=text, kind=KeyKind.CHAR, text=text)


def _number_key(base: str, shifted_char: str, *, shifted: bool) -> KeySpec:
    text = shifted_char if shifted else base
    return KeySpec(id=f"char:{base}", label=text, kind=KeyKind.CHAR, text=text)


def _special(
    key_id: str,
    label: str,
    kind: KeyKind,
    *,
    special: str | None = None,
    weight: float = 1.0,
) -> KeySpec:
    return KeySpec(id=key_id, label=label, kind=kind, special=special, weight=weight)


def _layer_key(layer: KeyboardLayer) -> KeySpec:
    if layer is KeyboardLayer.LETTERS:
        return _special("layer:symbols", "123", KeyKind.LAYER, special="symbols", weight=1.5)
    return _special("layer:letters", "ABC", KeyKind.LAYER, special="letters", weight=1.5)


def build_layout(
    language: KeyboardLanguage,
    size: KeyboardSize,
    layer: KeyboardLayer,
    shifted: bool,
) -> KeyboardLayout:
    rows: list[tuple[KeySpec, ...]] = []
    if size is KeyboardSize.EXTENDED:
        function_row = [_special("special:escape", "Esc", KeyKind.SPECIAL, special="escape", weight=1.4)]
        function_row += [
            _special(f"special:f{i}", f"F{i}", KeyKind.SPECIAL, special=f"f{i}")
            for i in range(1, 13)
        ]
        rows.append(tuple(function_row))

    if layer is KeyboardLayer.SYMBOLS:
        symbol_rows = _SYMBOL_ROWS[language]
        if size is KeyboardSize.COMPACT:
            rows.append(tuple(_char_key(c) for c in symbol_rows[0]))
            rows.append(tuple(_char_key(c) for c in symbol_rows[1]))
            rows.append(
                (
                    _layer_key(layer),
                    _special("special:space", "Espacio", KeyKind.SPACE, weight=5.0),
                    _special("special:backspace", "⌫", KeyKind.BACKSPACE, special="backspace", weight=1.5),
                    _special("special:enter", "⏎", KeyKind.ENTER, special="enter", weight=1.5),
                )
            )
        else:
            number_row = [_char_key(c) for c in symbol_rows[0]]
            number_row.append(
                _special("special:backspace", "⌫", KeyKind.BACKSPACE, special="backspace", weight=1.5)
            )
            rows.append(tuple(number_row))
            rows.append(tuple(_char_key(c) for c in symbol_rows[1]))
            rows.append(tuple(_char_key(c) for c in symbol_rows[2]))
            bottom: list[KeySpec] = [
                _layer_key(layer),
                _special("special:space", "Espacio", KeyKind.SPACE, weight=6.0),
                _special("special:enter", "⏎", KeyKind.ENTER, special="enter", weight=1.8),
            ]
            if size is KeyboardSize.EXTENDED:
                bottom += [
                    _special("special:left", "←", KeyKind.SPECIAL, special="left"),
                    _special("special:up", "↑", KeyKind.SPECIAL, special="up"),
                    _special("special:down", "↓", KeyKind.SPECIAL, special="down"),
                    _special("special:right", "→", KeyKind.SPECIAL, special="right"),
                ]
            rows.append(tuple(bottom))
        return KeyboardLayout(language, size, layer, shifted, tuple(rows))

    # Capa de letras.
    q_row, a_row, z_row = _LETTER_ROWS[language]
    if size is not KeyboardSize.COMPACT:
        shifted_numbers = _NUMBER_SHIFTED[language]
        number_row = [
            _number_key(base, shifted_numbers[i], shifted=shifted)
            for i, base in enumerate("1234567890")
        ]
        number_row.append(
            _special("special:backspace", "⌫", KeyKind.BACKSPACE, special="backspace", weight=1.4)
        )
        rows.append(tuple(number_row))
    rows.append(tuple(_char_key(c, shifted=shifted) for c in q_row))
    a_keys = [_char_key(c, shifted=shifted) for c in a_row]
    if size is KeyboardSize.COMPACT:
        a_keys.append(
            _special("special:backspace", "⌫", KeyKind.BACKSPACE, special="backspace", weight=1.4)
        )
    rows.append(tuple(a_keys))
    z_keys: list[KeySpec] = [
        _special("special:shift", "⇧", KeyKind.SHIFT, weight=1.6)
    ]
    z_keys += [_char_key(c, shifted=shifted) for c in z_row]
    if size is KeyboardSize.COMPACT:
        z_keys.append(
            _special("special:enter", "⏎", KeyKind.ENTER, special="enter", weight=1.6)
        )
    rows.append(tuple(z_keys))
    bottom_keys: list[KeySpec] = [
        _layer_key(layer),
        _special("special:space", "Espacio", KeyKind.SPACE, weight=6.0),
    ]
    if size is not KeyboardSize.COMPACT:
        bottom_keys.append(
            _special("special:enter", "⏎", KeyKind.ENTER, special="enter", weight=1.8)
        )
    if size is KeyboardSize.EXTENDED:
        bottom_keys += [
            _special("special:left", "←", KeyKind.SPECIAL, special="left"),
            _special("special:up", "↑", KeyKind.SPECIAL, special="up"),
            _special("special:down", "↓", KeyKind.SPECIAL, special="down"),
            _special("special:right", "→", KeyKind.SPECIAL, special="right"),
            _special("special:home", "Inicio", KeyKind.SPECIAL, special="home", weight=1.2),
            _special("special:end", "Fin", KeyKind.SPECIAL, special="end", weight=1.2),
        ]
    rows.append(tuple(bottom_keys))
    return KeyboardLayout(language, size, layer, shifted, tuple(rows))


# ----------------------------------------------------------------------- motor
@dataclass(frozen=True, slots=True)
class FingerPoint:
    """Punta de un dedo: posición en cámara y en pantalla, y su tecla actual."""

    side: HandSide
    finger: str
    camera_x: float
    camera_y: float
    screen_x: float
    screen_y: float
    key_id: str | None = None
    dwell_progress: float = 0.0


@dataclass(frozen=True, slots=True)
class KeyboardResult:
    """Resultado de procesar un fotograma en el teclado."""

    open: bool = False
    toggled: bool = False
    suppress_gestures: bool = False
    summon_progress: float = 0.0
    texts: tuple[str, ...] = ()
    specials: tuple[str, ...] = ()
    finger_points: tuple[FingerPoint, ...] = ()
    highlighted_key_id: str | None = None
    highlight_progress: float = 0.0
    layer: KeyboardLayer = KeyboardLayer.LETTERS
    shifted: bool = False
    caps: bool = False


@dataclass
class _DwellState:
    key_id: str
    since: float
    fired: bool = False
    last_fire: float = 0.0


def _map_to_screen(
    x: float, y: float, region: tuple[float, float, float, float]
) -> tuple[float, float]:
    x0, y0, x1, y1 = region
    span_x = (x1 - x0) or 1e-3
    span_y = (y1 - y0) or 1e-3
    return clamp((x - x0) / span_x, 0.0, 1.0), clamp((y - y0) / span_y, 0.0, 1.0)


class KeyboardEngine:
    """Gesto de invocación, seguimiento de dedos y pulsación de teclas."""

    def __init__(self, settings: KeyboardSettings | None = None) -> None:
        self._settings = (settings or KeyboardSettings()).sanitized()
        self._open = False
        self._summon_since: float | None = None
        self._layer = KeyboardLayer.LETTERS
        self._shift = False
        self._caps = False
        self._dwell: dict[tuple[HandSide, str], _DwellState] = {}

    # ------------------------------------------------------------------ estado
    @property
    def settings(self) -> KeyboardSettings:
        return self._settings

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def layer(self) -> KeyboardLayer:
        return self._layer

    @property
    def shifted(self) -> bool:
        return self._shift or self._caps

    @property
    def caps(self) -> bool:
        return self._caps

    def layout(self) -> KeyboardLayout:
        return build_layout(
            self._settings.language, self._settings.size, self._layer, self.shifted
        )

    def set_settings(self, settings: KeyboardSettings) -> None:
        clean = settings.sanitized()
        if (clean.language, clean.size) != (self._settings.language, self._settings.size):
            self._dwell.clear()
        self._settings = clean
        if not clean.gesture_enabled:
            self._summon_since = None

    def set_open(self, is_open: bool) -> None:
        self._open = bool(is_open)
        self._summon_since = None
        self._dwell.clear()

    def toggle(self) -> None:
        self.set_open(not self._open)

    def close(self) -> None:
        self.set_open(False)

    # ----------------------------------------------------------------- proceso
    def _by_side(
        self, observations: Sequence[HandObservation]
    ) -> dict[HandSide, HandObservation]:
        chosen: dict[HandSide, HandObservation] = {}
        for obs in observations:
            side = observation_side(obs)
            if side is None:
                continue
            current = chosen.get(side)
            if current is None or HandGeometry(obs).hand_span() > HandGeometry(current).hand_span():
                chosen[side] = obs
        return chosen

    def _emit(
        self,
        key: KeySpec,
        texts: list[str],
        specials: list[str],
    ) -> bool:
        """Aplica la acción de una tecla; devuelve si cambió el estado."""
        if key.kind is KeyKind.CHAR and key.text:
            texts.append(key.text)
            if self._shift and not self._caps:
                self._shift = False
                return True
            return False
        if key.kind is KeyKind.SPACE:
            texts.append(" ")
            return False
        if key.kind is KeyKind.SHIFT:
            if self._caps:
                self._caps = False
                self._shift = False
            elif self._shift:
                self._caps = True
            else:
                self._shift = True
            return True
        if key.kind is KeyKind.LAYER:
            self._layer = (
                KeyboardLayer.SYMBOLS
                if self._layer is KeyboardLayer.LETTERS
                else KeyboardLayer.LETTERS
            )
            return True
        if key.special:
            specials.append(key.special)
        return False

    def process(
        self,
        observations: Sequence[HandObservation],
        now: float,
        *,
        active_region: tuple[float, float, float, float],
        keyboard_rect: tuple[float, float, float, float],
        active_side: HandSide | None = None,
    ) -> KeyboardResult:
        by_side = self._by_side(observations)
        left = by_side.get(HandSide.LEFT)
        right = by_side.get(HandSide.RIGHT)
        both_fists = bool(
            self._settings.gesture_enabled
            and left is not None
            and right is not None
            and HandGeometry(left).features().is_fist
            and HandGeometry(right).features().is_fist
        )

        toggled = False
        summon_progress = 0.0
        if both_fists:
            if self._summon_since is None:
                self._summon_since = now
            elapsed = now - self._summon_since
            summon_progress = clamp(elapsed / SUMMON_SECONDS, 0.0, 1.0)
            if elapsed >= SUMMON_SECONDS - 1e-9:
                self.toggle()
                toggled = True
                summon_progress = 0.0
        else:
            self._summon_since = None

        texts: list[str] = []
        specials: list[str] = []
        points: list[FingerPoint] = []
        highlighted: str | None = None
        highlight_progress = 0.0

        if self._open:
            layout = self.layout()
            rect_x, rect_y, rect_w, rect_h = keyboard_rect
            dwell_s = self._settings.dwell_ms / 1000.0
            for side in (HandSide.LEFT, HandSide.RIGHT):
                obs = by_side.get(side)
                if obs is None:
                    continue
                geom = HandGeometry(obs)
                features = geom.features()
                pinched = features.pinch_ratio <= _PINCH_PRESS_RATIO
                for finger in FINGER_NAMES:
                    landmark = obs.landmarks[FINGERTIP_INDEX[finger]]
                    screen_x, screen_y = _map_to_screen(
                        landmark.x, landmark.y, active_region
                    )
                    key: KeySpec | None = None
                    if rect_w > 0 and rect_h > 0:
                        u = (screen_x - rect_x) / rect_w
                        v = (screen_y - rect_y) / rect_h
                        if 0.0 <= u < 1.0 and 0.0 <= v < KEYBOARD_TITLE_FRACTION:
                            # Barra superior: microfono (voz) y cierre (x) a la derecha.
                            if u >= 0.94:
                                key = CLOSE_KEY
                            elif u >= 0.76:
                                key = VOICE_KEY
                        elif 0.0 <= u < 1.0 and v < 1.0:
                            keys_v = (v - KEYBOARD_TITLE_FRACTION) / (
                                1.0 - KEYBOARD_TITLE_FRACTION
                            )
                            key = layout.hit_test(u, keys_v)
                    finger_id = (side, finger)
                    progress = 0.0
                    if self._settings.single_finger:
                        # Un solo dedo escribe: el índice de la mano del puntero.
                        # El resto de puntas se dibujan, pero no pulsan teclas.
                        can_press = (
                            finger == "index"
                            and active_side is not None
                            and side is active_side
                            and not both_fists
                            and geom.finger_extended(finger)
                        )
                    else:
                        can_press = (
                            finger in _PRESSABLE_FINGERS
                            and not both_fists
                            and geom.finger_extended(finger)
                        )
                    if key is not None and can_press:
                        if self._settings.press_mode is KeyboardPressMode.PINCH:
                            progress = self._update_pinch_press(
                                finger_id, finger, key, pinched, now, texts, specials
                            )
                        else:
                            progress = self._update_dwell(
                                finger_id, key, now, dwell_s, texts, specials
                            )
                    else:
                        self._dwell.pop(finger_id, None)
                    if can_press and key is not None and (
                        highlighted is None or progress > highlight_progress
                    ):
                        highlighted = key.id
                        highlight_progress = progress
                    points.append(
                        FingerPoint(
                            side=side,
                            finger=finger,
                            camera_x=landmark.x,
                            camera_y=landmark.y,
                            screen_x=screen_x,
                            screen_y=screen_y,
                            key_id=key.id if key is not None else None,
                            dwell_progress=progress,
                        )
                    )

        return KeyboardResult(
            open=self._open,
            toggled=toggled,
            suppress_gestures=both_fists or self._open,
            summon_progress=summon_progress,
            texts=tuple(texts),
            specials=tuple(specials),
            finger_points=tuple(points) if self._open else (),
            highlighted_key_id=highlighted,
            highlight_progress=highlight_progress,
            layer=self._layer,
            shifted=self.shifted,
            caps=self._caps,
        )

    def _update_dwell(
        self,
        finger_id: tuple[HandSide, str],
        key: KeySpec,
        now: float,
        dwell_s: float,
        texts: list[str],
        specials: list[str],
    ) -> float:
        state = self._dwell.get(finger_id)
        if state is None or state.key_id != key.id:
            self._dwell[finger_id] = _DwellState(key_id=key.id, since=now)
            return 0.0
        progress = clamp((now - state.since) / max(dwell_s, 1e-3), 0.0, 1.0)
        if progress < 1.0 - 1e-9:
            return progress
        if key.kind is KeyKind.BACKSPACE:
            if not state.fired or now - state.last_fire >= 0.18:
                changed = self._emit(key, texts, specials)
                state.fired = True
                state.last_fire = now
                if changed:
                    self._after_state_change(finger_id, key)
            return 1.0
        if not state.fired:
            changed = self._emit(key, texts, specials)
            state.fired = True
            state.last_fire = now
            if changed:
                self._after_state_change(finger_id, key)
        return 1.0

    def _update_pinch_press(
        self,
        finger_id: tuple[HandSide, str],
        finger: str,
        key: KeySpec,
        pinched: bool,
        now: float,
        texts: list[str],
        specials: list[str],
    ) -> float:
        if finger != "index" or not pinched:
            if not pinched:
                self._dwell.pop(finger_id, None)
            return 0.0
        state = self._dwell.get(finger_id)
        if state is not None and state.key_id == key.id and state.fired:
            return 1.0
        changed = self._emit(key, texts, specials)
        self._dwell[finger_id] = _DwellState(key_id=key.id, since=now, fired=True, last_fire=now)
        if changed:
            self._after_state_change(finger_id, key)
        return 1.0

    def _after_state_change(
        self, emitting_finger: tuple[HandSide, str], key: KeySpec
    ) -> None:
        """Evita repeticiones al cambiar mayúsculas/capa bajo el mismo dedo."""
        keep = self._dwell.get(emitting_finger)
        self._dwell.clear()
        if keep is not None and key.kind is KeyKind.CHAR:
            keep.since = keep.last_fire
            self._dwell[emitting_finger] = keep
