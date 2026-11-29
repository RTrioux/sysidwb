"""One stacked plot panel: a pyqtgraph widget hosting zero or more series."""

from __future__ import annotations

import pyqtgraph as pg
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QWidget

from sysidwb.core.series import TimeSeries
from sysidwb.gui.interactions import DrawViewBox, TimeAxisItem, WheelToScrollFilter
from sysidwb.gui.theme import badge_html

PANEL_MIN_HEIGHT = 150

__all__ = ["Panel"]


class Panel:
    """One pyqtgraph plot hosting one or more series.

    Owns its :class:`DrawViewBox` (interaction modes) and its wheel filter;
    the shared-X linking and zoom orchestration live in :class:`PlotStack`.
    """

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
        """Set the panel cursor (tool feedback) or restore the default."""
        self.viewbox.cursor_mode = cursor
        view: QWidget = self.widget.viewport()
        view.unsetCursor()
        if cursor is not None:
            view.setCursor(cursor)
