"""Interactive window regions drawn on every plot panel.

- one :class:`WindowRegion` (LinearRegionItem) per window per panel,
  draggable with edge handles (merge-on-overlap handled by the model),
- click a region to select the window, ``Del`` removes the selection,
- draw mode: drag on an empty plot area to create a window (rubber region).
"""

from __future__ import annotations

import pyqtgraph as pg
from PyQt6.QtCore import QObject, Qt, pyqtSignal

from sysidwb.gui.plot_stack import PlotStack
from sysidwb.gui.theme import highlight_pen_color, is_dark
from sysidwb.gui.window_manager import GWindow, WindowsModel

PEN = "#4c6ef5"
HOVER = "#91a7ff"
BRUSH = (76, 114, 176, 60)
BRUSH_SEL = (255, 212, 59, 45)


class WindowRegion(pg.LinearRegionItem):
    """A window rectangle on one panel; emits clicks with its window id."""

    sig_clicked = pyqtSignal(int)

    def __init__(self, wid: int, start: float, end: float) -> None:
        super().__init__(values=(start, end), orientation="vertical", movable=True)
        self.wid = wid
        self.setZValue(-5)
        self.set_selected(False)

    def set_selected(self, selected: bool) -> None:
        """Highlight styling for selection (border lines + fill)."""
        color = highlight_pen_color() if selected else PEN
        self.setBrush(pg.mkBrush(*BRUSH_SEL) if selected else pg.mkBrush(*BRUSH))
        self.setHoverBrush(pg.mkBrush(*BRUSH))
        for line in self.lines:
            line.setPen(pg.mkPen(color, width=2 if selected else 1))
            line.setHoverPen(pg.mkPen(HOVER, width=2))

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
            region.sigRegionChangeFinished.connect(lambda r=region: self._on_region_moved(r))
            region.sig_clicked.connect(self._model.select)
            panel.item.addItem(region)
            copies.append(region)

    def _remove_regions(self, wid: int) -> None:
        for region in self._regions.pop(wid, []):
            for panel in self._stack.panels:
                if region in panel.item.items:
                    panel.item.removeItem(region)

    def _on_region_moved(self, region: WindowRegion) -> None:
        if self._updating:
            return
        start, end = region.getRegion()
        self._model.edit(region.wid, start, end)

    def _on_selection(self, window: GWindow | None) -> None:
        selected_id = window.id if window else None
        for wid, copies in self._regions.items():
            for region in copies:
                region.set_selected(wid == selected_id)

    # --------------------------------------------------------------- draw mode
    def _draw_started(self, x0: float) -> None:
        for panel in self._stack.panels:
            item = pg.LinearRegionItem(values=(x0, x0), orientation="vertical", movable=False)
            item.setBrush(pg.mkBrush(*BRUSH))
            item.setPen(pg.mkPen(HOVER, width=1))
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


def region_color_hint() -> str:  # pragma: no cover - cosmetic helper
    """Window region color, adjusted for theme."""
    return PEN if is_dark() else "#3b5bdb"
