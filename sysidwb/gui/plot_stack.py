"""Stacked pyqtgraph panels with synchronized horizontal (time) axis.

- one panel = one plot; a series can be added to any panel (own color),
- X zoom/pan is shared across panels (``setXLink``), Y is free per panel,
- raw series are drawn as **ZOH stairs** (no interpolation on screen),
- ``DrawViewBox`` lets the user drag new time windows when draw mode is on.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from sysidwb.core.series import TimeSeries
from sysidwb.gui.format import safe_zone
from sysidwb.gui.theme import badge_html

PANEL_MIN_HEIGHT = 150


class TimeAxisItem(pg.AxisItem):
    """Time axis formatting (tz-aware, adapts precision to zoom)."""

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
        import datetime as dt

        return [dt.datetime.fromtimestamp(v, zone).strftime(fmt) for v in values]


class DrawViewBox(pg.ViewBox):
    """ViewBox that emits drag events so the user can draw time windows."""

    draw_mode = False
    sig_draw_started = pyqtSignal(float)
    sig_draw_moved = pyqtSignal(float)
    sig_draw_finished = pyqtSignal(float, float)

    def mouseDragEvent(self, ev, axis=None):  # noqa: N802 (pyqtgraph API)
        if self.draw_mode and axis is None and ev.button() == Qt.MouseButton.LeftButton:
            ev.accept()
            if ev.isStart():
                self._x0 = self.mapToView(ev.buttonDownPos()).x()
                self.sig_draw_started.emit(self._x0)
            x = self.mapToView(ev.pos()).x()
            self.sig_draw_moved.emit(x)
            if ev.isFinish():
                self.sig_draw_finished.emit(self._x0, x)
            return
        super().mouseDragEvent(ev, axis)


class Panel:
    """One pyqtgraph plot hosting one or more series."""

    def __init__(self, tz: str) -> None:
        self.viewbox = DrawViewBox()
        self.widget = pg.PlotWidget(
            viewBox=self.viewbox, axisItems={"bottom": TimeAxisItem(tz, orientation="bottom")}
        )
        self.widget.setMinimumHeight(PANEL_MIN_HEIGHT)
        self.item = self.widget.getPlotItem()
        self.item.showGrid(x=True, y=True, alpha=0.2)
        self.item.addLegend(offset=(4, 4))
        self.curves: dict[str, pg.PlotDataItem] = {}
        self._colors: dict[str, str] = {}

    def add_series(self, series: TimeSeries) -> None:
        """Draw the series as ZOH stairs with downsampling for fluid zoom."""
        if series.name in self.curves:
            self.remove_series(series.name)
        color = pg.intColor(len(self.curves), hues=9, values=6)
        hexcolor = color.name()
        x, y = series.stairs()
        curve = self.item.plot(
            x,
            y,
            pen=pg.mkPen(hexcolor, width=1),
            name=badge_html(series.name, series.role),
            connect="finite",
        )
        curve.setDownsampling(auto=True, method="peak")
        curve.setClipToView(True)
        self.curves[series.name] = curve
        self._colors[series.name] = hexcolor

    def remove_series(self, name: str) -> None:
        if name in self.curves:
            self.item.removeItem(self.curves.pop(name))
            self._colors.pop(name, None)

    def color_of(self, name: str) -> str | None:
        """Pen color of the curve for ``name`` (None if not plotted here)."""
        return self._colors.get(name)

    def clear(self) -> None:
        for name in list(self.curves):
            self.remove_series(name)


class PlotStack(QWidget):
    """Scrollable vertical stack of panels sharing the X (time) axis."""

    panels_changed = pyqtSignal()
    sig_draw_started = pyqtSignal(float)
    sig_draw_moved = pyqtSignal(float)
    sig_draw_finished = pyqtSignal(float, float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.panels: list[Panel] = []
        self._container = QWidget()
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(2)
        scroll = QScrollArea()
        scroll.setWidget(self._container)
        scroll.setWidgetResizable(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    # ------------------------------------------------------------------ panels
    def add_panel(self, tz: str = "UTC") -> Panel:
        """Append a new panel linked to the shared X axis."""
        panel = Panel(tz)
        if self.panels:
            panel.item.setXLink(self.panels[0].item)
        self.panels.append(panel)
        self._layout.addWidget(panel.widget)
        panel.viewbox.sig_draw_started.connect(self.sig_draw_started)
        panel.viewbox.sig_draw_moved.connect(self.sig_draw_moved)
        panel.viewbox.sig_draw_finished.connect(self.sig_draw_finished)
        self.panels_changed.emit()
        return panel

    def remove_all_panels(self) -> None:
        for panel in self.panels:
            panel.widget.setParent(None)
        self.panels.clear()

    def panel_index(self, name: str) -> int | None:
        """Index of the panel where ``name`` is plotted, else None."""
        for i, panel in enumerate(self.panels):
            if name in panel.curves:
                return i
        return None

    def add_series(self, panel_index: int | None, series: TimeSeries) -> None:
        """Plot ``series`` inside panel ``panel_index`` (appends a panel if needed)."""
        if panel_index is None or not (0 <= panel_index < len(self.panels)):
            panel_index = len(self.panels)
            self.add_panel()
        self.panels[panel_index].add_series(series)

    def move_series(self, name: str, panel_index: int | None, series: TimeSeries) -> None:
        """Move a series to another panel (None = first available/new panel)."""
        current = self.panel_index(name)
        if current is not None:
            self.panels[current].remove_series(name)
        if panel_index is None or not (0 <= panel_index < len(self.panels)):
            panel_index = len(self.panels) - 1
        self.panels[panel_index].add_series(series)

    def remove_series(self, name: str) -> None:
        for panel in self.panels:
            panel.remove_series(name)

    def rename_series(self, series: TimeSeries) -> None:
        """Redraw a series in place (e.g. after a role badge change)."""
        idx = self.panel_index(series.name)
        if idx is not None:
            self.panels[idx].add_series(series)

    # ------------------------------------------------------------------- view
    def reset_zoom(self, x_range: tuple[float, float]) -> None:
        """Fit X to ``x_range`` on every panel, re-fit Y."""
        if not self.panels:
            return
        self.panels[0].item.setXRange(*x_range, padding=0.01)
        for panel in self.panels:
            panel.item.enableAutoRange(axis="x", enable=False)
            panel.item.enableAutoRange(axis="y", enable=True)

    def set_x_range(self, start: float, end: float) -> None:
        """Zoom all panels to [start, end] (used by the window list)."""
        if self.panels:
            self.panels[0].item.setXRange(start, end, padding=0.02)

    def set_timezone(self, tz: str) -> None:
        """Update axis formatting on all panels."""
        for panel in self.panels:
            axis = panel.item.getAxis("bottom")
            if isinstance(axis, TimeAxisItem):
                axis.tz = tz

    def set_draw_mode(self, active: bool) -> None:
        """Enable/disable drag-to-draw on every panel."""
        for panel in self.panels:
            panel.viewbox.draw_mode = active

    # --------------------------------------------------------------- overlays
    def overlay(self, name: str, t: np.ndarray, y: np.ndarray) -> bool:
        """Overlay the model simulation (dashed) on the panel of ``name``."""
        idx = self.panel_index(name)
        if idx is None:
            return False
        panel = self.panels[idx]
        color = panel.color_of(name) or "#e8590c"
        pen = pg.mkPen(color, width=2, style=Qt.PenStyle.DashLine)
        self.clear_overlay(name)
        label = f"<span style='color:{color}'>&#9881; {name} (model)</span>"
        curve = panel.item.plot(
            np.asarray(t), np.asarray(y), pen=pen, name=label, connect="finite"
        )
        curve.setZValue(5)
        panel.curves[f"__overlay__{name}"] = curve
        return True

    def clear_overlay(self, name: str) -> None:
        idx = self.panel_index(name)
        if idx is not None:
            self.panels[idx].remove_series(f"__overlay__{name}")

    def clear_overlays(self) -> None:
        for panel in self.panels:
            for key in [k for k in panel.curves if k.startswith("__overlay__")]:
                panel.remove_series(key)
