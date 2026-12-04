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

from sysidwb.core.preferences import current as current_prefs
from sysidwb.core.series import TimeSeries
from sysidwb.gui.cursors import CursorManager
from sysidwb.gui.interactions import TimeAxisItem, WheelToScrollFilter
from sysidwb.gui.panel import Panel

__all__ = ["Panel", "PlotStack"]

class PlotStack(QWidget):
    """Scrollable vertical stack of panels sharing the X (time) axis."""

    panels_changed = pyqtSignal()
    sig_draw_started = pyqtSignal(float)
    sig_draw_moved = pyqtSignal(float)
    sig_draw_finished = pyqtSignal(float, float)
    sig_zoom_selected = pyqtSignal(float, float)
    sig_zoom_click = pyqtSignal(float)
    sig_deselect = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.panels: list[Panel] = []
        self._select_mode = False
        self._draw_kind = "identification"
        self._zoom_mode = False
        self._context_menu = None
        self._overlays: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {}
        self.cursors = CursorManager(self)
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
        panel.viewbox.context_menu = self._context_menu
        self.panels.append(panel)
        self._layout.addWidget(panel.widget)
        vb = panel.viewbox
        vb.sig_draw_started.connect(self.sig_draw_started)
        vb.sig_draw_moved.connect(self.sig_draw_moved)
        vb.sig_draw_finished.connect(self.sig_draw_finished)
        vb.sig_zoom_selected.connect(self.sig_zoom_selected)
        vb.sig_zoom_click.connect(self.sig_zoom_click)
        vb.sig_deselect.connect(self.sig_deselect)
        self._apply_modes(panel)
        self.cursors.attach_panel(panel)
        panel.viewbox.sigYRangeChanged.connect(lambda *a: self.cursors.refresh())
        self.panels_changed.emit()
        return panel

    def remove_last_panel(self) -> list[str]:
        """Remove the bottom panel; return the series names it displayed."""
        if not self.panels:
            return []
        panel = self.panels.pop()
        names = [n for n in panel.curves if not n.startswith("__overlay__")]
        self.cursors.detach_panel(panel)
        panel.widget.setParent(None)
        panel.widget.deleteLater()
        self.panels_changed.emit()
        return names

    def _apply_modes(self, panel: Panel) -> None:
        """Propagate the active tools to one panel (new panels inherit)."""
        panel.viewbox.select_mode = self._select_mode
        panel.viewbox.zoom_mode = self._zoom_mode
        if self._select_mode:
            panel.set_cursor(Qt.CursorShape.CrossCursor)
        elif self._zoom_mode:
            panel.set_cursor(Qt.CursorShape.SizeHorCursor)
        else:
            panel.set_cursor(None)

    def remove_all_panels(self) -> None:
        """Destroy every panel (the Qt scenes die with their widgets).

        Emits :attr:`panels_changed` so the window overlay prunes its
        region copies *before* the deferred deletions make their C++
        objects unreachable behind stale Python wrappers.
        """
        self.cursors.clear()
        for panel in self.panels:
            panel.widget.setParent(None)
        self.panels.clear()
        self.panels_changed.emit()

    def menu_x(self) -> float | None:
        """Time coordinate of the last right-click (None if never raised)."""
        for panel in self.panels:
            if panel.viewbox.menu_x is not None:
                return panel.viewbox.menu_x
        return None

    def view_center_x(self) -> float | None:
        """Center of the current X range (None when no panel)."""
        if not self.panels:
            return None
        start, end = self.panels[0].viewbox.viewRange()[0]
        return (start + end) / 2.0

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
        self.cursors.refresh()

    def rename_series(self, series: TimeSeries) -> None:
        idx = self.panel_index(series.name)
        if idx is not None:
            self.panels[idx].add_series(series)
        self.cursors.refresh()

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

    def zoom_y(self, factor: float) -> None:
        """Zoom Y in (factor < 1) / out (factor > 1) around each panel's center."""
        for panel in self.panels:
            vb = panel.item.getViewBox()
            (y0, y1) = vb.viewRange()[1]
            center = (y0 + y1) / 2
            span = max((y1 - y0) * factor, 1e-12)
            vb.setYRange(center - span / 2, center + span / 2, padding=0)

    def fit_y(self) -> None:
        """Auto-fit the Y range of every panel."""
        for panel in self.panels:
            panel.item.enableAutoRange(axis="y", enable=True)

    def refresh_style(self) -> None:
        """Re-draw every curve/overlay with the current preferences."""
        prefs = current_prefs()
        for panel in self.panels:
            panel.refresh_style()
            for key, curve in panel.curves.items():
                if key.startswith("__overlay__"):
                    curve.setPen(
                        pg.mkPen(prefs.model_color, width=2, style=Qt.PenStyle.DashLine)
                    )

    def set_context_menu(self, menu) -> None:
        """Install the project-specific right-click menu on every panel."""
        self._context_menu = menu
        for panel in self.panels:
            panel.viewbox.context_menu = menu

    def set_timezone(self, tz: str) -> None:
        for panel in self.panels:
            axis = panel.item.getAxis("bottom")
            if isinstance(axis, TimeAxisItem):
                axis.tz = tz

    # ------------------------------------------------------------------- modes
    def set_select_mode(self, active: bool, kind: str = "identification") -> None:
        """Select-window tool: left-drag draws a time window. Off = pan.

        ``kind``: "identification" or "testing" — the kind drawn windows
        get (the temporary rubber band shows the matching color).
        """
        self._select_mode = active
        self._draw_kind = kind
        for panel in self.panels:
            panel.viewbox.select_mode = active
            panel.set_cursor(Qt.CursorShape.CrossCursor if active else None)

    def set_zoom_mode(self, active: bool) -> None:
        """Zoom-in tool: drag = rubber band, click = 2x in.  Off = pan."""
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
        pen = pg.mkPen(current_prefs().model_color, width=2, style=Qt.PenStyle.DashLine)
        label = f"<span style='color:{current_prefs().model_color}'>&#9881; {name} (model)</span>"
        curve = panel.item.plot(x, y, pen=pen, name=label, connect="finite")
        curve.setZValue(5)
        panel.curves[key] = curve

    def clear_overlays(self) -> None:
        """Remove every model overlay segment (all windows)."""
        self._overlays.clear()
        for panel in self.panels:
            for key in [k for k in panel.curves if k.startswith("__overlay__")]:
                panel.remove_series(key)
