"""Dark/light theme for Qt widgets and pyqtgraph, plus role badge colors."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication

from sysidwb.core.series import Role

__all__ = ["ROLE_COLORS", "apply_theme", "is_dark"]

ROLE_COLORS: dict[Role, str] = {
    Role.OUTPUT: "#e8590c",
    Role.INPUT: "#1971c2",
    Role.DISTURBANCE: "#0ca678",
    Role.UNUSED: "#868e96",
}

#: Fixed color of identified-model overlays (always distinct from data).
MODEL_COLOR = "#f59f00"

_DARK_FG = "#c9c9c9"
_DARK_BG = "#1b1b1b"
_LIGHT_FG = "#1f1f1f"
_LIGHT_BG = "#ffffff"

_state = {"dark": True}


def is_dark() -> bool:
    """True when the dark theme is active."""
    return _state["dark"]


def apply_theme(app: QApplication, dark: bool) -> None:
    """Apply a Fusion palette (Qt) and matching pyqtgraph colors."""
    _state["dark"] = dark
    app.setStyle("Fusion")
    palette = QPalette()
    if dark:
        window, text, base, button, highlight = (
            QColor("#1e1e1e"), QColor(_DARK_FG), QColor(_DARK_BG),
            QColor("#2a2a2a"), QColor("#3b5bdb"),
        )
    else:
        window, text, base, button, highlight = (
            QColor("#f4f4f4"), QColor(_LIGHT_FG), QColor(_LIGHT_BG),
            QColor("#e6e6e6"), QColor("#3b5bdb"),
        )
    palette.setColor(QPalette.ColorRole.Window, window)
    palette.setColor(QPalette.ColorRole.WindowText, text)
    palette.setColor(QPalette.ColorRole.Text, text)
    palette.setColor(QPalette.ColorRole.Base, base)
    palette.setColor(QPalette.ColorRole.AlternateBase, button)
    palette.setColor(QPalette.ColorRole.Button, button)
    palette.setColor(QPalette.ColorRole.ButtonText, text)
    palette.setColor(QPalette.ColorRole.ToolTipBase, base)
    palette.setColor(QPalette.ColorRole.ToolTipText, text)
    palette.setColor(QPalette.ColorRole.Highlight, highlight)
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#7a7a7a"))
    app.setPalette(palette)

    import pyqtgraph as pg

    pg.setConfigOptions(
        background=_DARK_BG if dark else _LIGHT_BG,
        foreground=_DARK_FG if dark else _LIGHT_FG,
        antialias=False,
    )


def role_color(role: Role) -> str:
    """Badge color for a signal role."""
    return ROLE_COLORS.get(role, "#868e96")


def badge_html(name: str, role: Role) -> str:
    """Legend label: colored role badge + series name."""
    badge = role.badge
    if not badge:
        return name
    return (
        f'<span style="color:{role_color(role)};font-weight:600">[{badge}]</span> {name}'
    )


def highlight_pen_color() -> str:
    """Accent color for selected window regions."""
    return "#ffd43b" if is_dark() else "#e67700"


def mono_font_family() -> str:  # pragma: no cover - cosmetic
    """Font family used in tables."""
    return "monospace"


def alignment_flags() -> Qt.AlignmentFlag:
    """Left|top alignment for table cells."""
    return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
