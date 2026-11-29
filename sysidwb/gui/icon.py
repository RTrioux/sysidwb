"""Application icon: the project ``logo.svg``.

Looked up package-local first (``sysidwb/logo.svg`` — works when installed),
then at the repo root.  A null icon (missing file or no SVG support) is
returned quietly — the icon is cosmetic and must never break startup.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtGui import QIcon

__all__ = ["app_icon"]

_CANDIDATES = (
    Path(__file__).resolve().parent.parent / "logo.svg",  # sysidwb/logo.svg
    Path(__file__).resolve().parents[2] / "logo.svg",     # repo root
)


def app_icon() -> QIcon:
    """The application logo as a QIcon (null icon when unavailable)."""
    for candidate in _CANDIDATES:
        if candidate.exists():
            icon = QIcon(str(candidate))
            if not icon.isNull():
                return icon
    return QIcon()
