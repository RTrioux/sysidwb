"""Window overlay controller: keeps WindowRegion copies in sync on all panels."""

from __future__ import annotations

import pyqtgraph as pg
from PyQt6.QtCore import QObject

from sysidwb.gui.plot_stack import PlotStack
from sysidwb.gui.window_manager import GWindow, WindowsModel
from sysidwb.gui.window_region import BRUSH, BRUSH_TEST, HOVER, WindowRegion

__all__ = ["WindowOverlay"]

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
                self._trim_regions(wid)
                self._ensure_regions(wid)
                for region in self._regions[wid]:
                    region.blockSignals(True)
                    region.setRegion((w.start, w.end))
                    region.set_kind(w.kind)
                    region.blockSignals(False)
            selected = self._model.selected()
            self._on_selection(selected)
        finally:
            self._updating = False

    def _trim_regions(self, wid: int) -> None:
        """Drop region copies when panels were removed."""
        copies = self._regions.get(wid, [])
        while len(copies) > len(self._stack.panels):
            region = copies.pop()
            for panel in self._stack.panels:
                if region in panel.item.items:
                    panel.item.removeItem(region)

    def _ensure_regions(self, wid: int) -> None:
        """Make sure window ``wid`` has one region copy per panel."""
        w = next(x for x in self._model.windows() if x.id == wid)
        copies = self._regions.setdefault(wid, [])
        while len(copies) < len(self._stack.panels):
            panel = self._stack.panels[len(copies)]
            region = WindowRegion(wid, w.start, w.end, w.kind)
            region.sig_edge_changed.connect(self._on_region_moved)
            region.sig_edge_live.connect(self._on_region_live)
            region.sig_clicked.connect(self._model.select)
            panel.item.addItem(region)
            copies.append(region)

    def _on_region_live(self, wid: int, start: float, end: float) -> None:
        """During an edge drag: move every other panel's copy live (no commit)."""
        for region in self._regions.get(wid, []):
            if region.getRegion() != (start, end):
                region.blockSignals(True)
                region.setRegion((start, end))
                region.blockSignals(False)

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
        testing = getattr(self._stack, "_draw_kind", "identification") == "testing"
        brush = BRUSH_TEST if testing else BRUSH
        for panel in self._stack.panels:
            item = pg.LinearRegionItem(values=(x0, x0), orientation="vertical", movable=False)
            item.setBrush(pg.mkBrush(*brush))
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
        kind = getattr(self._stack, "_draw_kind", "identification")
        self._model.add(min(x0, x1), max(x0, x1), kind)

    def key_delete(self) -> bool:
        """Delete the selected window (called from the main window shortcut)."""
        if self._model.selected():
            self._model.remove(self._model.selected().id)
            return True
        return False
