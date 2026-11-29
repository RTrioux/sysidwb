"""Interactive window regions drawn on every plot panel.

Interaction model (pan is the default, tools are explicit):

- default mode: left-drag pans (empty area *and* inside windows);
  near an edge (cursor becomes <->) the drag resizes that boundary live,
  committed on release (overlaps merge then); click selects the window;
- when a tool is active ("Select window" or "Zoom in X"), the tool wins
  everywhere and regions stay passive;
- middle-drag always pans.
"""

from __future__ import annotations

import pyqtgraph as pg
from PyQt6.QtCore import QObject, Qt, pyqtSignal

from sysidwb.gui.interactions import EDGE_PX
from sysidwb.gui.plot_stack import PlotStack
from sysidwb.gui.theme import highlight_pen_color
from sysidwb.gui.window_manager import GWindow, WindowsModel

PEN = "#4c6ef5"
HOVER = "#91a7ff"
BRUSH = (76, 114, 176, 60)
BRUSH_SEL = (255, 212, 59, 45)


class WindowRegion(pg.LinearRegionItem):
    """A time window on one panel: edge-resizable, interior pans, click selects."""

    sig_clicked = pyqtSignal(int)
    sig_edge_changed = pyqtSignal(int, float, float)  # wid, start, end (on release)

    def __init__(self, wid: int, start: float, end: float) -> None:
        super().__init__(
            values=(start, end), orientation="vertical", movable=False, brush=pg.mkBrush(*BRUSH)
        )
        self.wid = wid
        # NOTE: do NOT use a negative z here. pyqtgraph dispatches drag events
        # by absolute z-value; a region below the ViewBox's z would never
        # receive them (the ViewBox accepts all buttons and would grab first).
        self.setZValue(0)
        self._edge: int | None = None
        self.set_selected(False)

    # ------------------------------------------------------------- styling
    def set_selected(self, selected: bool) -> None:
        """Highlight styling for selection (edge lines + fill)."""
        color = highlight_pen_color() if selected else PEN
        self.setBrush(pg.mkBrush(*BRUSH_SEL) if selected else pg.mkBrush(*BRUSH))
        self.setHoverBrush(pg.mkBrush(*BRUSH))
        for line in self.lines:
            line.setPen(pg.mkPen(color, width=2 if selected else 1))
            line.setHoverPen(pg.mkPen(HOVER, width=2))

    # ------------------------------------------------------ edge management
    def _pad_data(self) -> float:
        """EDGE_PX converted to data units (0 when no view is attached)."""
        vb = self.getViewBox()
        if vb is None:
            return 0.0
        rect = vb.viewRect()
        if rect.width() <= 0 or vb.width() <= 0:
            return 0.0
        return EDGE_PX * rect.width() / vb.width()

    def edge_at(self, x: float) -> int | None:
        """Index of the edge within grab distance of ``x`` (None = interior).

        Note: Qt hit-testing only offers the region for points *inside* its
        bounding rect, so edges are grabbed from the inside (the hover cursor
        shows <-> exactly there); pressing outside pans.
        """
        start, end = self.getRegion()
        pad = self._pad_data()
        if abs(x - start) <= pad:
            return 0
        if abs(x - end) <= pad:
            return 1
        return None

    # ------------------------------------------------------------ interaction
    def _tool_active(self) -> bool:
        """True while the select-window or zoom tool is toggled on."""
        vb = self.getViewBox()
        return bool(getattr(vb, "select_mode", False) or getattr(vb, "zoom_mode", False))

    def mouseDragEvent(self, ev):  # noqa: N802 (pyqtgraph API)
        if ev.button() != Qt.MouseButton.LeftButton:
            return super().mouseDragEvent(ev)
        if self._tool_active():
            return super().mouseDragEvent(ev)  # tools have priority over regions
        if ev.isStart():
            self._edge = self.edge_at(ev.buttonDownPos().x())
        if self._edge is not None:
            return self._drag_edge(ev)
        return self._pan(ev)  # interior: pan the signals, never draw/move

    def _drag_edge(self, ev) -> None:
        """Live-resize the grabbed edge (committed on release)."""
        ev.accept()
        x = ev.pos().x()
        start, end = self.getRegion()
        bounds = (min(x, end), end) if self._edge == 0 else (start, max(x, start))
        self.blockSignals(True)
        self.setRegion(bounds)
        self.blockSignals(False)
        if ev.isFinish():
            self.sig_edge_changed.emit(self.wid, *self.getRegion())
            self._edge = None

    def _pan(self, ev) -> None:
        """Accept the drag and pan the view (same math as ViewBox pan)."""
        ev.accept()
        vb = self.getViewBox()
        if vb is None:
            return
        dif = ev.pos() - ev.lastPos()
        vb.translateBy(x=-dif.x(), y=-dif.y())

    def hoverEvent(self, ev):  # noqa: N802 (pyqtgraph API)
        """Show the <-> cursor only near the edges; nothing inside otherwise."""
        if ev.isExit():
            self._apply_cursor(None)
            return
        if self._tool_active():
            self._apply_cursor(None)  # the active tool keeps its own cursor
            return
        edge = self.edge_at(ev.pos().x())
        self._apply_cursor(Qt.CursorShape.SizeHorCursor if edge is not None else None)
        super().hoverEvent(ev)

    def _apply_cursor(self, cursor) -> None:
        """Set the viewport cursor, restoring the active mode cursor when None."""
        vb = self.getViewBox()
        widget = vb.getViewWidget() if vb is not None else None
        if widget is None:
            return
        view = widget.viewport()
        effective = cursor or (vb.cursor_mode if vb is not None else None)
        view.unsetCursor()
        if effective is not None:
            view.setCursor(effective)

    def mouseClickEvent(self, ev):  # noqa: N802 (pyqtgraph API)
        if ev.button() == Qt.MouseButton.LeftButton:
            ev.accept()
            self.sig_clicked.emit(self.wid)
        else:
            super().mouseClickEvent(ev)


class WindowOverlay(QObject):
    """Kept in sync between the :class:`WindowsModel` and every panel."""

    def __init__(self, stack: PlotStack, model: WindowsModel, parent: QObject | None = None):
        super().__init__(parent)
        self._stack = stack
        self._model = model
        self._regions: dict[int, list[WindowRegion]] = {}
        self._temp: list[pg.LinearRegionItem] = []
        model.sig_windows_changed.connect(self.sync_windows)
        model.sig_selection_changed.connect(self._on_selection)
        stack.panels_changed.connect(lambda: self.sync_windows(model.windows()))
        stack.sig_draw_started.connect(self._draw_started)
        stack.sig_draw_moved.connect(self._draw_moved)
        stack.sig_draw_finished.connect(self._draw_finished)
        self._updating = False

    # ------------------------------------------------------------------- sync
    def sync_windows(self, windows: list[GWindow]) -> None:
        """Create/remove/update region copies on all panels."""
        if self._updating:
            return
        self._updating = True
        try:
            wanted = {w.id: w for w in windows}
            for wid in list(self._regions):
                if wid not in wanted:
                    self._remove_regions(wid)
            for wid, w in wanted.items():
                self._ensure_regions(wid)
                for region in self._regions[wid]:
                    region.blockSignals(True)
                    region.setRegion((w.start, w.end))
                    region.blockSignals(False)
            selected = self._model.selected()
            self._on_selection(selected)
        finally:
            self._updating = False

    def _ensure_regions(self, wid: int) -> None:
        """Make sure window ``wid`` has one region copy per panel."""
        w = next(x for x in self._model.windows() if x.id == wid)
        copies = self._regions.setdefault(wid, [])
        while len(copies) < len(self._stack.panels):
            panel = self._stack.panels[len(copies)]
            region = WindowRegion(wid, w.start, w.end)
            region.sig_edge_changed.connect(self._on_region_moved)
            region.sig_clicked.connect(self._model.select)
            panel.item.addItem(region)
            copies.append(region)

    def _remove_regions(self, wid: int) -> None:
        for region in self._regions.pop(wid, []):
            for panel in self._stack.panels:
                if region in panel.item.items:
                    panel.item.removeItem(region)

    def _on_region_moved(self, wid: int, start: float, end: float) -> None:
        if self._updating:
            return
        self._model.edit(wid, start, end)

    def _on_selection(self, window: GWindow | None) -> None:
        selected_id = window.id if window else None
        for wid, copies in self._regions.items():
            for region in copies:
                region.set_selected(wid == selected_id)

    # --------------------------------------------------------------- draw tool
    def _draw_started(self, x0: float) -> None:
        for panel in self._stack.panels:
            item = pg.LinearRegionItem(values=(x0, x0), orientation="vertical", movable=False)
            item.setBrush(pg.mkBrush(*BRUSH))
            for line in item.lines:  # LinearRegionItem has no setPen: style the lines
                line.setPen(pg.mkPen(HOVER, width=1))
            item.setZValue(-5)
            panel.item.addItem(item)
            self._temp.append(item)

    def _draw_moved(self, x: float) -> None:
        for item in self._temp:
            x0, _ = item.getRegion()
            item.setRegion((x0, x))

    def _draw_finished(self, x0: float, x1: float) -> None:
        for item in self._temp:
            for panel in self._stack.panels:
                if item in panel.item.items:
                    panel.item.removeItem(item)
        self._temp.clear()
        self._model.add(min(x0, x1), max(x0, x1))

    def key_delete(self) -> bool:
        """Delete the selected window (called from the main window shortcut)."""
        if self._model.selected():
            self._model.remove(self._model.selected().id)
            return True
        return False
