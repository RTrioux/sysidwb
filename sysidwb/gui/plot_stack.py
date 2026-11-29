"""Stacked pyqtgraph panels with synchronized horizontal (time) axis.

- one panel = one plot; a series can be added to any panel (own color),
- X zoom/pan is shared across panels (``setXLink``), Y is free per panel,
- raw series are drawn as **ZOH stairs** (no interpolation on screen),
- the wheel scrolls the stack vertically; X zoom happens via the toolbar
  buttons (MATLAB-style rubber band / factor zoom), never via the wheel,
- overlays (identified model output) use a fixed, distinct color.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from sysidwb.core.series import TimeSeries
from sysidwb.gui.interactions import DrawViewBox, TimeAxisItem, WheelToScrollFilter
from sysidwb.gui.theme import MODEL_COLOR, badge_html

PANEL_MIN_HEIGHT = 150

class Panel:
    """One pyqtgraph plot hosting one or more series."""

    def __init__(self, tz: str, wheel_filter: WheelToScrollFilter) -> None:
        self.viewbox = DrawViewBox()
        self.widget = pg.PlotWidget(
            viewBox=self.viewbox, axisItems={"bottom": TimeAxisItem(tz, orientation="bottom")}
        )
        self.widget.setMinimumHeight(PANEL_MIN_HEIGHT)
        # wheel events reach the viewport child first: intercept there
        self.widget.viewport().installEventFilter(wheel_filter)  # wheel = scroll the stack
        self.item = self.widget.getPlotItem()
        self.item.showGrid(x=True, y=True, alpha=0.2)
        self.item.addLegend(offset=(4, 4))
        self.curves: dict[str, pg.PlotDataItem] = {}
        self._colors: dict[str, str] = {}

    def add_series(self, series: TimeSeries) -> None:
        """Draw the series as ZOH stairs with downsampling for fluid zoom."""
        if series.name in self.curves:
            self.remove_series(series.name)
        hexcolor = pg.intColor(len(self.curves), hues=9, values=6).name()
        x, y = series.stairs()
        curve = self.item.plot(
            x, y, pen=pg.mkPen(hexcolor, width=1),
            name=badge_html(series.name, series.role), connect="finite",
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

    def set_cursor(self, cursor: Qt.CursorShape | None) -> None:
        """Set the panel cursor (zoom/draw mode feedback) or restore default."""
        self.viewbox.cursor_mode = cursor
        view = self.widget.viewport()
        view.unsetCursor()
        if cursor is not None:
            view.setCursor(cursor)

class PlotStack(QWidget):
    """Scrollable vertical stack of panels sharing the X (time) axis."""

    panels_changed = pyqtSignal()
    sig_draw_started = pyqtSignal(float)
    sig_draw_moved = pyqtSignal(float)
    sig_draw_finished = pyqtSignal(float, float)
    sig_zoom_selected = pyqtSignal(float, float)
    sig_zoom_click = pyqtSignal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.panels: list[Panel] = []
        self._zoom_mode = False
        self._overlays: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {}
        self._container = QWidget()
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(2)
        self._scroll = QScrollArea()
        self._scroll.setWidget(self._container)
        self._scroll.setWidgetResizable(True)
        self._wheel_filter = WheelToScrollFilter(self._scroll.verticalScrollBar(), self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._scroll)
        # toolbar interactions: zoom-in drag/click handled inside the stack
        self.sig_zoom_selected.connect(self.set_x_range)
        self.sig_zoom_click.connect(lambda x: self.zoom_around(x, 0.5))

    # ------------------------------------------------------------------ panels
    def add_panel(self, tz: str = "UTC") -> Panel:
        """Append a new panel linked to the shared X axis."""
        panel = Panel(tz, self._wheel_filter)
        if self.panels:
            panel.item.setXLink(self.panels[0].item)
        self.panels.append(panel)
        self._layout.addWidget(panel.widget)
        vb = panel.viewbox
        vb.sig_draw_started.connect(self.sig_draw_started)
        vb.sig_draw_moved.connect(self.sig_draw_moved)
        vb.sig_draw_finished.connect(self.sig_draw_finished)
        vb.sig_zoom_selected.connect(self.sig_zoom_selected)
        vb.sig_zoom_click.connect(self.sig_zoom_click)
        self._apply_modes(panel)
        self.panels_changed.emit()
        return panel

    def _apply_modes(self, panel: Panel) -> None:
        """Propagate the active zoom mode to one panel."""
        panel.viewbox.zoom_mode = self._zoom_mode
        panel.set_cursor(Qt.CursorShape.SizeHorCursor if self._zoom_mode else None)

    def remove_all_panels(self) -> None:
        for panel in self.panels:
            panel.widget.setParent(None)
        self.panels.clear()

    def panel_index(self, name: str) -> int | None:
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
        """Zoom all panels to [start, end] (used by rubber-band zoom, dock)."""
        if self.panels and end > start:
            self.panels[0].item.setXRange(start, end, padding=0.02)

    def zoom_around(self, x: float, factor: float) -> None:
        """Zoom in (factor < 1) or out (factor > 1) keeping abscissa ``x`` fixed.

        ``x`` keeps its relative position in the view; the visible span is
        multiplied by ``factor`` (0.5 = zoom in 2x, 2.0 = zoom out 2x).
        """
        if not self.panels or not 0 < factor:
            return
        (start, end) = self.panels[0].item.getViewBox().viewRange()[0]
        span = max(end - start, 1e-9)
        p = min(max((x - start) / span, 0.0), 1.0)
        new_span = span * factor
        left = x - p * new_span
        self.set_x_range(left, left + new_span)

    def zoom_out(self, factor: float = 2.0) -> None:
        """Zoom out around the middle of the current view."""
        if self.panels:
            (start, end) = self.panels[0].item.getViewBox().viewRange()[0]
            self.zoom_around((start + end) / 2, factor)

    def set_timezone(self, tz: str) -> None:
        for panel in self.panels:
            axis = panel.item.getAxis("bottom")
            if isinstance(axis, TimeAxisItem):
                axis.tz = tz

    # ------------------------------------------------------------------- modes
    def set_zoom_mode(self, active: bool) -> None:
        """Zoom-in tool: drag = rubber band, click = 2x in.  Off = draw windows."""
        self._zoom_mode = active
        for panel in self.panels:
            panel.viewbox.zoom_mode = active
            panel.set_cursor(Qt.CursorShape.SizeHorCursor if active else None)

    # --------------------------------------------------------------- overlays
    def overlay_segment(self, name: str, t: np.ndarray, y: np.ndarray) -> bool:
        """Add one window's simulated segment for output ``name``.

        Segments accumulate: every window gets its own dashed piece,
        separated by a NaN break (no line drawn between windows).
        Returns False if ``name`` is not plotted.
        """
        idx = self.panel_index(name)
        if idx is None:
            return False
        self._overlays.setdefault(name, []).append(
            (np.asarray(t, dtype=np.float64), np.asarray(y, dtype=np.float64))
        )
        self._rebuild_overlay(name)
        return True

    def _rebuild_overlay(self, name: str) -> None:
        """Redraw the overlay curve of ``name`` from its segments."""
        idx = self.panel_index(name)
        if idx is None:
            return
        panel = self.panels[idx]
        key = f"__overlay__{name}"
        segments = self._overlays.get(name, [])
        if not segments:
            panel.remove_series(key)
            return
        # NaN row between segments so the dashed line breaks across windows
        x = np.concatenate([np.append(t, np.nan) for t, _ in segments])
        y = np.concatenate([np.append(v, np.nan) for _, v in segments])
        if key in panel.curves:
            panel.curves[key].setData(x=x, y=y)
            return
        pen = pg.mkPen(MODEL_COLOR, width=2, style=Qt.PenStyle.DashLine)
        label = f"<span style='color:{MODEL_COLOR}'>&#9881; {name} (model)</span>"
        curve = panel.item.plot(x, y, pen=pen, name=label, connect="finite")
        curve.setZValue(5)
        panel.curves[key] = curve

    def clear_overlays(self) -> None:
        """Remove every model overlay segment (all windows)."""
        self._overlays.clear()
        for panel in self.panels:
            for key in [k for k in panel.curves if k.startswith("__overlay__")]:
                panel.remove_series(key)
