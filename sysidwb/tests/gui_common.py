"""Shared helpers for the offscreen GUI tests (windows, cursors, identify)."""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication

from sysidwb.core.importer import ImportResult
from sysidwb.core.series import Role, TimeSeries

__all__ = ["_make_window", "_mini_import", "_send_mouse", "_drag", "_to_x"]


def _make_window(qt_app):
    from sysidwb.gui.main_window import MainWindow

    return MainWindow()


def _mini_import():
    """Synthetic 3-series import: 1 output, 1 input, 1 disturbance."""
    t = 1.7e9 + 300.0 * np.arange(30)
    series = [
        TimeSeries("temp", t, 18 + 0.1 * np.arange(30), "°C", Role.OUTPUT),
        TimeSeries("power", t, np.where(t % 3600 < 1800, 500.0, 0.0), "W", Role.INPUT),
        TimeSeries("outdoor", t, 6 + 0.01 * np.arange(30), "°C", Role.DISTURBANCE),
    ]
    return ImportResult(series, None, "synthetic")


# --------------------------------------------------------------- real mouse IO
def _send_mouse(viewport, x, y, event_type):
    """Synthesize a QMouseEvent on a plot viewport (offscreen-safe)."""
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QMouseEvent

    buttons = {
        QEvent.Type.MouseMove: Qt.MouseButton.LeftButton,
        QEvent.Type.MouseButtonPress: Qt.MouseButton.LeftButton,
        QEvent.Type.MouseButtonRelease: Qt.MouseButton.NoButton,
    }[event_type]
    QApplication.instance().sendEvent(viewport, QMouseEvent(
        event_type, QPointF(x, y), QPointF(x, y), QPointF(x + 5000, y + 5000),
        Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier))


def _drag(win, panel, x_from, x_to, steps=5, delay=0.03):
    """Realistic left-drag: press, paced moves, release."""
    import time

    viewport = panel.widget.viewport()
    y = viewport.height() * 0.5
    _send_mouse(viewport, x_from, y, QEvent.Type.MouseButtonPress)
    time.sleep(delay)
    for i in range(1, steps + 1):
        _send_mouse(viewport, x_from + (x_to - x_from) * i / steps, y, QEvent.Type.MouseMove)
        time.sleep(delay)
    _send_mouse(viewport, x_to, y, QEvent.Type.MouseButtonRelease)
    time.sleep(delay)
    QApplication.processEvents()


def _to_x(panel, x_data):
    from PyQt6.QtCore import QPointF

    vb = panel.item.getViewBox()
    return panel.widget.mapFromScene(vb.mapViewToScene(QPointF(x_data, 0))).x()
