"""Tema visual de AeroPointer (paleta oscura con acentos turquesa)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication

BG = "#090E15"
SURFACE = "#111923"
SURFACE_2 = "#16212D"
SURFACE_3 = "#1B2938"
BORDER = "#223041"
BORDER_SOFT = "#1B2836"
TEXT = "#EAF1FA"
MUTED = "#93A7BE"
DIM = "#6C7F95"
ACCENT = "#38D6BE"
ACCENT_STRONG = "#4FE3CC"
ACCENT_DARK = "#0B2A27"
BLUE = "#6AAEFF"
DANGER = "#FF6B7A"
WARNING = "#FFB454"
SUCCESS = "#5DDE9A"


def build_stylesheet() -> str:
    return f"""
    * {{
        font-family: "Segoe UI", "Segoe UI Variable Text", "Segoe UI Emoji", sans-serif;
        color: {TEXT};
        font-size: 13px;
    }}
    QMainWindow, QDialog {{ background: {BG}; }}
    QWidget#root {{ background: {BG}; }}
    QFrame#card {{
        background: {SURFACE};
        border: 1px solid {BORDER};
        border-radius: 16px;
    }}
    QFrame#metricTile {{
        background: {SURFACE_2};
        border: 1px solid {BORDER_SOFT};
        border-radius: 12px;
    }}
    QFrame#gestureStrip {{
        background: {SURFACE_2};
        border: 1px solid {BORDER_SOFT};
        border-radius: 14px;
    }}
    QFrame#hudCard {{
        background: #0D1520;
        border: 1px solid #2A3C52;
        border-radius: 18px;
    }}
    QLabel {{ background: transparent; }}
    QLabel[role="appTitle"] {{ font-size: 22px; font-weight: 700; color: {TEXT}; }}
    QLabel[role="appSubtitle"] {{ font-size: 12px; color: {DIM}; }}
    QLabel[role="cardTitle"] {{ font-size: 15px; font-weight: 700; color: {TEXT}; }}
    QLabel[role="eyebrow"] {{
        font-size: 10px; font-weight: 700; color: {DIM}; letter-spacing: 1.2px;
    }}
    QLabel[role="subtitle"] {{ font-size: 12px; color: {MUTED}; }}
    QLabel[role="small"] {{ font-size: 11px; color: {DIM}; }}
    QLabel[role="muted"] {{ font-size: 12px; color: {MUTED}; }}
    QLabel[role="metricLabel"] {{
        font-size: 10px; font-weight: 700; color: {DIM}; letter-spacing: 0.9px;
    }}
    QLabel[role="metricValue"] {{ font-size: 18px; font-weight: 700; color: {TEXT}; }}
    QLabel[role="gestureTitle"] {{ font-size: 22px; font-weight: 700; color: {TEXT}; }}
    QLabel[role="gestureHint"] {{ font-size: 12px; color: {MUTED}; }}
    QLabel[role="controlLabel"] {{ font-size: 13px; font-weight: 600; color: {TEXT}; }}
    QLabel[role="controlHint"] {{ font-size: 11px; color: {DIM}; }}
    QLabel[role="sliderValue"] {{
        font-size: 12px; font-weight: 700; color: {ACCENT}; min-width: 30px;
    }}
    QLabel[role="guideTitle"] {{ font-size: 12px; font-weight: 600; color: {TEXT}; }}
    QLabel[role="guideHint"] {{ font-size: 11px; color: {DIM}; }}
    QLabel[role="guideIcon"] {{
        font-family: "Segoe UI Emoji", "Segoe UI", sans-serif; font-size: 18px;
    }}
    QLabel[role="key"] {{
        background: {SURFACE_2}; border: 1px solid {BORDER}; border-bottom: 2px solid {BORDER};
        border-radius: 6px; padding: 2px 7px; font-size: 11px; font-weight: 600; color: #C9D8E8;
    }}
    QLabel[role="errorText"] {{ font-size: 12px; color: #FF98A3; }}
    QLabel[role="warning"] {{ font-size: 11px; color: #FFC570; }}
    QLabel[role="hudTitle"] {{ font-size: 12px; font-weight: 700; color: #DCE8F5; }}
    QLabel[role="hudGesture"] {{ font-size: 18px; font-weight: 700; color: {TEXT}; }}
    QLabel[role="hudHint"] {{ font-size: 11px; color: {MUTED}; }}

    QLabel#statusPill {{
        border-radius: 12px; padding: 4px 11px; font-size: 11px; font-weight: 700;
        letter-spacing: 0.4px;
    }}
    QLabel#statusPill[tone="live"] {{
        background: #113327; color: #7BEBB0; border: 1px solid #1E5A43;
    }}
    QLabel#statusPill[tone="sim"] {{
        background: #122B48; color: #8CC4FF; border: 1px solid #244D7A;
    }}
    QLabel#statusPill[tone="warning"] {{
        background: #3A2B15; color: #FFC570; border: 1px solid #604A24;
    }}
    QLabel#statusPill[tone="error"] {{
        background: #3A1C23; color: #FF98A3; border: 1px solid #65303B;
    }}
    QLabel#statusPill[tone="neutral"] {{
        background: #1A2735; color: #A8B9CC; border: 1px solid #2B3E54;
    }}
    QLabel#statusPill[tone="light"] {{
        background: #183A36; color: #8BF0DD; border: 1px solid #28645D;
    }}

    QPushButton {{
        background: #1A2635; border: 1px solid #2B3D52; border-radius: 10px;
        padding: 9px 15px; font-weight: 600; color: {TEXT};
    }}
    QPushButton:hover {{ background: #223247; border-color: #3A506B; }}
    QPushButton:pressed {{ background: #16212D; }}
    QPushButton:disabled {{
        background: #131C27; border-color: #1C2836; color: #5D6D81;
    }}
    QPushButton[variant="primary"] {{
        background: {ACCENT}; border: 1px solid {ACCENT}; color: #05201C; font-weight: 700;
    }}
    QPushButton[variant="primary"]:hover {{ background: {ACCENT_STRONG}; border-color: {ACCENT_STRONG}; }}
    QPushButton[variant="primary"]:pressed {{ background: #2BBFA9; }}
    QPushButton[variant="primary"]:disabled {{
        background: #163B36; border-color: #163B36; color: #4D7A73;
    }}
    QPushButton[variant="outline"] {{
        background: #102622; border: 1px solid #2A655E; color: #8DEEDD;
    }}
    QPushButton[variant="outline"]:hover {{ background: #15342F; border-color: #3B857B; }}
    QPushButton[variant="outline"]:disabled {{
        background: #111C22; border-color: #1E3038; color: #4F6C72;
    }}
    QPushButton[variant="ghost"] {{
        background: transparent; border: 1px solid transparent; color: {MUTED};
        padding: 9px 10px;
    }}
    QPushButton[variant="ghost"]:hover {{ background: #172331; color: {TEXT}; }}
    QPushButton[variant="danger"] {{
        background: #2A1620; border: 1px solid #6E2B3A; color: #FFA3AF;
    }}
    QPushButton[variant="danger"]:hover {{ background: #3A1B29; border-color: {DANGER}; color: #FFC0C8; }}
    QPushButton[variant="danger"]:pressed {{ background: #4A2234; }}
    QPushButton[variant="danger"]:disabled {{
        background: #1D141B; border-color: #3A2430; color: #6E5260;
    }}
    QPushButton#hudClose {{
        background: transparent; border: none; border-radius: 11px; padding: 0;
        font-size: 17px; font-weight: 600; color: #8EA3BA; min-width: 22px; max-width: 22px;
        min-height: 22px; max-height: 22px;
    }}
    QPushButton#hudClose:hover {{ background: #223247; color: #FFFFFF; }}

    QComboBox, QDoubleSpinBox {{
        background: #131E2A; border: 1px solid #2B3D52; border-radius: 8px;
        padding: 6px 10px; color: {TEXT}; min-height: 20px;
        selection-background-color: #1E4B46; selection-color: {TEXT};
    }}
    QComboBox:hover, QDoubleSpinBox:hover {{ border-color: #3A506B; }}
    QComboBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
    QComboBox:disabled, QDoubleSpinBox:disabled {{
        background: #111A24; border-color: #1C2836; color: #6C7F95;
    }}
    QComboBox::drop-down {{ border: none; width: 24px; }}
    QComboBox QAbstractItemView {{
        background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: 8px;
        color: {TEXT}; outline: 0; padding: 4px;
        selection-background-color: #1E4B46; selection-color: {TEXT};
    }}
    QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
        background: #1A2635; border: none; width: 18px;
    }}
    QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{
        background: #223247;
    }}

    QSlider {{ min-height: 22px; }}
    QSlider::groove:horizontal {{
        height: 4px; background: #223142; border-radius: 2px;
    }}
    QSlider::sub-page:horizontal {{
        height: 4px; background: {ACCENT}; border-radius: 2px;
    }}
    QSlider::add-page:horizontal {{
        height: 4px; background: #223142; border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
        background: {ACCENT}; border: 2px solid #0C1B1A;
    }}
    QSlider::handle:horizontal:hover {{ background: {ACCENT_STRONG}; }}
    QSlider::handle:horizontal:disabled {{ background: #4A5D70; }}

    QProgressBar {{
        background: #0D1621; border: none; border-radius: 4px; min-height: 8px; max-height: 8px;
        text-align: center; color: transparent;
    }}
    QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
    QProgressBar#holdBar[tone="warning"]::chunk {{ background: {WARNING}; }}
    QProgressBar#holdBar[tone="resume"]::chunk {{ background: {ACCENT}; }}

    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px 0 2px 2px; }}
    QScrollBar::handle:vertical {{ background: #24354A; border-radius: 4px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: #35506E; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}

    QFrame#stepRow {{
        background: #131E2A; border: 1px solid #1E2C3C; border-radius: 10px;
    }}
    QFrame#stepRow[state="active"] {{
        background: #0F2A27; border: 1px solid #2C6B62;
    }}
    QFrame#stepRow[state="done"] {{
        background: #11241F; border: 1px solid #1F4639;
    }}
    QLabel[role="stepIndex"] {{
        font-size: 15px; font-weight: 700; color: {DIM};
    }}
    QLabel[role="stepTitle"] {{ font-size: 13px; font-weight: 600; color: {TEXT}; }}
    QLabel[role="stepHint"] {{ font-size: 11px; color: {DIM}; }}
    QLabel[role="dialogTitle"] {{ font-size: 24px; font-weight: 700; color: {TEXT}; }}
    QLabel[role="dialogSubtitle"] {{ font-size: 13px; color: {MUTED}; }}

    QToolTip {{
        background: {SURFACE_2}; color: {TEXT}; border: 1px solid {BORDER};
        padding: 6px 8px; font-size: 12px;
    }}
    QMessageBox {{ background: {SURFACE}; }}
    QMessageBox QLabel {{ color: {TEXT}; font-size: 13px; }}
    """


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(build_stylesheet())


def make_app_pixmap(size: int = 256) -> QPixmap:
    """Icono de la app dibujado por código: cursor sobre un fondo turquesa→azul."""
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    pad = int(size * 0.06)
    rect = pixmap.rect().adjusted(pad, pad, -pad, -pad)
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0.0, QColor("#42E0C8"))
    gradient.setColorAt(1.0, QColor("#3E8BFF"))
    painter.setPen(QPen(QColor(255, 255, 255, 55), max(1.0, size * 0.012)))
    painter.setBrush(gradient)
    painter.drawRoundedRect(rect, size * 0.24, size * 0.24)

    # Cursor clásico en blanco.
    s = float(size)
    cursor = [
        (0.31 * s, 0.22 * s),
        (0.31 * s, 0.73 * s),
        (0.44 * s, 0.61 * s),
        (0.53 * s, 0.82 * s),
        (0.63 * s, 0.77 * s),
        (0.54 * s, 0.57 * s),
        (0.71 * s, 0.56 * s),
    ]
    path = QPainterPath()
    path.moveTo(*cursor[0])
    for point in cursor[1:]:
        path.lineTo(*point)
    path.closeSubpath()
    pen = QPen(
        QColor(8, 35, 49, 130),
        max(1.5, size * 0.025),
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    painter.setPen(pen)
    painter.setBrush(QColor("#FFFFFF"))
    painter.drawPath(path)

    # Pequeño destello que evoca la cámara detectando la mano.
    dot_r = size * 0.055
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(255, 255, 255, 210))
    painter.drawEllipse(
        int(0.70 * s - dot_r), int(0.27 * s - dot_r), int(dot_r * 2), int(dot_r * 2)
    )
    painter.end()
    return pixmap


def make_app_icon() -> QIcon:
    icon = QIcon()
    base = make_app_pixmap(256)
    for size in (256, 128, 64, 48, 32, 16):
        icon.addPixmap(
            base.scaled(
                size,
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
    return icon
