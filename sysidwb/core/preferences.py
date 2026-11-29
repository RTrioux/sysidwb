"""User preferences: theme, line thickness, colors — persisted as JSON.

Stored in the platform config dir (``~/.config/sysidwb/preferences.json`` on
Linux, ``%APPDATA%/sysidwb`` on Windows), so they survive restarts.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

__all__ = ["Preferences", "current", "set_current", "load", "save", "reset", "config_path"]

DEFAULT_CURVE_COLORS = [
    "#4e79a7", "#f28e2b", "#59a14f", "#e15759",
    "#b07aa1", "#76b7b2", "#edc948", "#9c755f",
]


@dataclass
class Preferences:
    """User-tunable appearance settings (validated on load)."""

    theme: str = "dark"  # "dark" | "light"
    line_width: float = 1.5  # data curve pen width
    region_edge_width: float = 2.0  # window edge line width
    curve_colors: list[str] = field(default_factory=lambda: list(DEFAULT_CURVE_COLORS))
    model_color: str = "#f59f00"  # identified-model overlay
    region_color: str = "#4c6ef5"  # time-window fill/edges


def config_path() -> Path:
    """Platform config file path for sysidwb."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif os.environ.get("XDG_CONFIG_HOME"):
        base = Path(os.environ["XDG_CONFIG_HOME"])
    else:
        base = Path.home() / ".config"
    directory = base / "sysidwb"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "preferences.json"


def _validated(data: dict | None) -> Preferences:
    """Merge stored values into defaults, ignoring invalid entries."""
    prefs = Preferences()
    if not data:
        return prefs
    if data.get("theme") in ("dark", "light"):
        prefs.theme = data["theme"]
    for key in ("line_width", "region_edge_width"):
        try:
            if isinstance(data.get(key), (int, float)) and 0.5 <= float(data[key]) <= 10:
                setattr(prefs, key, float(data[key]))
        except (TypeError, ValueError):
            pass
    colors = data.get("curve_colors")
    if isinstance(colors, list) and colors and all(isinstance(c, str) for c in colors[:12]):
        prefs.curve_colors = [c for c in colors[:12] if c] or list(DEFAULT_CURVE_COLORS)
    for key in ("model_color", "region_color"):
        if isinstance(data.get(key), str) and data[key].startswith("#"):
            setattr(prefs, key, data[key])
    return prefs


def load() -> Preferences:
    """Load preferences from the config file (defaults if absent/corrupt)."""
    path = config_path()
    if not path.exists():
        return Preferences()
    try:
        return _validated(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError):
        return Preferences()


def save(prefs: Preferences) -> Path:
    """Write preferences to the config file; returns its path."""
    path = config_path()
    path.write_text(json.dumps(asdict(prefs), indent=2), encoding="utf-8")
    return path


def reset() -> Preferences:
    """Restore factory defaults and persist them."""
    prefs = Preferences()
    save(prefs)
    return prefs


# ---------------------------------------------------------------- current app
_CURRENT: Preferences | None = None


def current() -> Preferences:
    """Preferences of the running app (lazy-loaded once)."""
    global _CURRENT
    if _CURRENT is None:
        _CURRENT = load()
    return _CURRENT


def set_current(prefs: Preferences) -> None:
    """Make ``prefs`` the running preferences (callers persist separately)."""
    global _CURRENT
    _CURRENT = prefs


def defaults() -> Preferences:
    """A fresh copy of the factory defaults."""
    return replace(Preferences())
