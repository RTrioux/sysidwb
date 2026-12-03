"""Plot interaction primitives: time axis, draw/zoom viewbox, wheel scrolling.

These are the low-level pieces used by :mod:`sysidwb.gui.plot_stack`:

- :class:`TimeAxisItem` — timezone-aware tick labels;
- :class:`DrawViewBox` — pan is the default (left/middle drag); the
  ``select_mode`` tool drags new time windows and the ``zoom_mode`` tool
  rubber-bands a zoom-in range (MATLAB-style; a click zooms 2x around the
  click);
- :class:`WheelToScrollFilter` — the mouse wheel scrolls the plot stack
  vertically instead of zooming.
"""

from __future__ import annotations

import datetime as dt

import pyqtgraph as pg
from PyQt6.QtCore import QEvent, QObject, Qt, pyqtSignal
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtWidgets import QScrollBar

from sysidwb.gui.format import safe_zone

__all__ = ["TimeAxisItem", "DrawViewBox", "WheelToScrollFilter", "CLICK_PX", "EDGE_PX"]

CLICK_PX = 5.0  # screen px below which a "drag" counts as a click
EDGE_PX = 24.0  # screen px grab zone around a window edge (both sides)


class TimeAxisItem(pg.AxisItem):
    """Time axis formatting (tz-aware, precision adapts to zoom)."""

    def __init__(self, tz: str = "UTC", **kwargs) -> None:
        super().__init__(**kwargs)
        self.tz = tz

    def tickStrings(self, values, scale, spacing):  # noqa: N802 (pyqtgraph API)
        zone = safe_zone(self.tz)
        if spacing >= 180 * 86400:
            fmt = "%Y-%m"
        elif spacing >= 3 * 86400:
            fmt = "%d %b"
        elif spacing >= 600:
            fmt = "%d %b %H:%M"
        else:
            fmt = "%H:%M"
        return [dt.datetime.fromtimestamp(v, zone).strftime(fmt) for v in values]


class DrawViewBox(pg.ViewBox):
    """ViewBox with explicit tools on top of the default pan behavior.

    Default (nothing toggled) — **pan mode**:
    - left-drag pans (pyqtgraph native), middle-drag pans too,
    - the wheel scrolls the stack (see :class:`WheelToScrollFilter`),
    - window regions stay interactive (edge resize / interior pan).

    Tools (toggled from the toolbar, Esc always returns to pan):
    - ``select_mode``: left-drag draws a new time window (rubber band);
    - ``zoom_mode``: left-drag rubber-bands a zoom-in range (MATLAB-style),
      a single left click zooms 2x around the click.

    Signals are emitted in *view* (data) coordinates.
    """

    select_mode = False
    zoom_mode = False
    sig_draw_started = pyqtSignal(float)
    sig_draw_moved = pyqtSignal(float)
    sig_draw_finished = pyqtSignal(float, float)
    sig_zoom_started = pyqtSignal(float)
    sig_zoom_moved = pyqtSignal(float)
    sig_zoom_selected = pyqtSignal(float, float)
    sig_zoom_click = pyqtSignal(float)
    sig_deselect = pyqtSignal()  # left click on an empty area

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._band: pg.LinearRegionItem | None = None
        self._zoom_x0 = 0.0
        self.cursor_mode: Qt.CursorShape | None = None  # restored by hover exits
        self.context_menu = None  # project-specific menu (replaces pyqtgraph's)
        self.menu_x: float | None = None  # data x of the last right-click

    def raiseContextMenu(self, ev):  # noqa: N802 (pyqtgraph API)
        """Pop the project menu instead of pyqtgraph's default viewbox menu."""
        if self.context_menu is not None:
            try:
                self.menu_x = float(self.mapSceneToView(ev.scenePos()).x())
            except (TypeError, ValueError):
                self.menu_x = None
            self.context_menu.popup(ev.screenPos().toPoint())

    # ------------------------------------------------------------------ wheel
    def wheelEvent(self, ev, axis=None):  # noqa: N802 (pyqtgraph API)
        """Never zoom on the wheel — the stack scrolls instead (see filter)."""
        ev.ignore()

    # ------------------------------------------------------------------ clicks
    def mouseClickEvent(self, ev):  # noqa: N802 (pyqtgraph API)
        """Left-click on an empty area deselects the selected window."""
        if ev.button() == Qt.MouseButton.LeftButton and not self._click_in_region(ev):
            self.sig_deselect.emit()
        super().mouseClickEvent(ev)

    def _click_in_region(self, ev) -> bool:
        """True when the click position lies inside a time-window region."""
        x = ev.pos().x()
        for item in self.addedItems:
            if isinstance(item, pg.LinearRegionItem):
                left, right = item.getRegion()
                if left <= x <= right:
                    return True
        return False

    # ------------------------------------------------------------------ drags
    def _band_remove(self) -> None:
        if self._band is not None:
            self.removeItem(self._band)
            self._band = None

    def _band_update(self, x0: float, x1: float) -> None:
        if self._band is None:
            self._band = pg.LinearRegionItem(
                values=(x0, x1), orientation="vertical", movable=False, brush=(76, 114, 176, 70)
            )
            self._band.setZValue(-3)
            self.addItem(self._band)
        self._band.setRegion((x0, x1))

    def mouseDragEvent(self, ev, axis=None):  # noqa: N802 (pyqtgraph API)
        if axis is not None:
            return super().mouseDragEvent(ev, axis)
        if ev.button() == Qt.MouseButton.MiddleButton:
            return super().mouseDragEvent(ev, axis)  # pan anywhere, always
        if ev.button() != Qt.MouseButton.LeftButton:
            return super().mouseDragEvent(ev, axis)
        if self.zoom_mode:
            return self._handle_zoom(ev)
        if self.select_mode:
            return self._handle_draw(ev)
        return super().mouseDragEvent(ev, axis)  # default: pan

    def _handle_draw(self, ev) -> None:
        ev.accept()
        if ev.isStart():
            x0 = self.mapToView(ev.buttonDownPos()).x()
            self.sig_draw_started.emit(x0)
        x = self.mapToView(ev.pos()).x()
        self.sig_draw_moved.emit(x)
        if ev.isFinish():
            x0 = self.mapToView(ev.buttonDownPos()).x()
            self.sig_draw_finished.emit(x0, x)

    def _handle_zoom(self, ev) -> None:
        ev.accept()
        if ev.isStart():
            self._zoom_x0 = self.mapToView(ev.buttonDownPos()).x()
            self.sig_zoom_started.emit(self._zoom_x0)
        x = self.mapToView(ev.pos()).x()
        self.sig_zoom_moved.emit(x)
        self._band_update(self._zoom_x0, x)
        if ev.isFinish():
            self._band_remove()
            if (ev.screenPos() - ev.buttonDownScreenPos()).manhattanLength() < CLICK_PX:
                self.sig_zoom_click.emit(x)
            else:
                lo, hi = sorted((self._zoom_x0, x))
                if hi > lo:
                    self.sig_zoom_selected.emit(lo, hi)


class WheelToScrollFilter(QObject):
    """Intercepts wheel events over a panel and scrolls the plot stack.

    Installed on each panel widget; converts the wheel angle into vertical
    scrolling of the stack's :class:`QScrollArea` (~0.7 px per degree).
    """

    def __init__(self, scrollbar: QScrollBar, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._bar = scrollbar

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if isinstance(event, QWheelEvent):
            delta = event.angleDelta().y()
            if delta:
                self._bar.setValue(self._bar.value() - int(delta * 0.7))
            return True  # never let pyqtgraph see the wheel
        return False
