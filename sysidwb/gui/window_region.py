"""A draggable time-window region item for one panel (see WindowOverlay).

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
from PyQt6.QtCore import Qt, pyqtSignal

from sysidwb.core.preferences import current
from sysidwb.gui.interactions import EDGE_PX
from sysidwb.gui.theme import highlight_pen_color

HOVER = "#91a7ff"
HOVER_TEST = "#fa5252"
BRUSH = (76, 114, 176, 60)
BRUSH_HOVER = (76, 114, 176, 90)
BRUSH_SEL = (255, 212, 59, 45)
BRUSH_TEST = (224, 49, 49, 45)  # red fill for *testing* windows
BRUSH_TEST_HOVER = (224, 49, 49, 90)
TESTING_PEN = "#e03131"


class WindowRegion(pg.LinearRegionItem):
    """A time window on one panel: edge-resizable, interior pans, click selects.

    The interactive zone extends EDGE_PX on **both sides** of each edge
    (the <-> cursor shows exactly there): pressing anywhere in that band
    grabs the edge — inside *or* outside the window.
    """

    sig_clicked = pyqtSignal(int)
    sig_edge_changed = pyqtSignal(int, float, float)  # wid, start, end (on release)
    sig_edge_live = pyqtSignal(int, float, float)  # wid, start, end (while dragging)

    def __init__(self, wid: int, start: float, end: float, kind: str = "identification") -> None:
        super().__init__(
            values=(start, end), orientation="vertical", movable=False, brush=pg.mkBrush(*BRUSH)
        )
        self.wid = wid
        self.kind = kind
        # NOTE: do NOT use a negative z here. pyqtgraph dispatches drag events
        # by absolute z-value; a region below the ViewBox's z would never
        # receive them (the ViewBox accepts all buttons and would grab first).
        self.setZValue(0)
        self._edge: int | None = None
        self._hit_cache: tuple | None = None
        self.set_selected(False)

    # ------------------------------------------------------------- styling
    def set_kind(self, kind: str) -> None:
        """'identification' (default blue) or 'testing' (red + dashed edges)."""
        self.kind = kind
        self.set_selected(self._selected)

    def set_selected(self, selected: bool) -> None:
        """Highlight styling for selection (edge lines + fill).

        The hover styling is kind-aware too: the region the cursor is
        sitting on (e.g. while right-clicking "mark as testing") must show
        its own kind's colors immediately, not the default blue hover fill.
        """
        self._selected = selected
        self.setZValue(10 if selected else 0)  # selected region above overlaps
        prefs = current()
        testing = self.kind == "testing"
        color = highlight_pen_color() if selected else (
            TESTING_PEN if testing else prefs.region_color
        )
        fill = BRUSH_SEL if selected else (BRUSH_TEST if testing else BRUSH)
        hover_fill = fill if selected else (
            BRUSH_TEST_HOVER if testing else BRUSH_HOVER
        )
        self.setBrush(pg.mkBrush(*fill))
        self.setHoverBrush(pg.mkBrush(*hover_fill))
        style = Qt.PenStyle.DashLine if testing and not selected else Qt.PenStyle.SolidLine
        for line in self.lines:
            line.setPen(
                pg.mkPen(
                    color, width=prefs.region_edge_width + (1.0 if selected else 0.0),
                    style=style,
                )
            )
            hover = HOVER_TEST if testing and not selected else HOVER
            line.setHoverPen(
                pg.mkPen(hover, width=prefs.region_edge_width + 1.0, style=style)
            )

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
        """Index of the edge within grab distance of ``x`` (None = interior)."""
        start, end = self.getRegion()
        pad = self._pad_data()
        if abs(x - start) <= pad:
            return 0
        if abs(x - end) <= pad:
            return 1
        return None

    # --------------------------------------------------- extended hit-testing
    def _exact_rect(self):
        """The visually drawn region rect (stock boundingRect logic)."""
        br = self.viewRect()
        rng = self.getRegion()
        br.setLeft(rng[0])
        br.setRight(rng[1])
        length = br.height()
        br.setBottom(br.top() + length * self.span[1])
        br.setTop(br.top() + length * self.span[0])
        return br.normalized()

    def boundingRect(self):  # noqa: N802 (Qt API)
        """Interactive zone = region rect extended by EDGE_PX on each side.

        Qt only offers items whose bounding rect contains the press, so the
        extended rect is what makes edges grabbable from *outside* too. The
        fill stays the exact region rect (see :meth:`paint`).
        """
        rect = self._exact_rect()
        pad = self._pad_data()
        if pad > 0:
            rect = rect.adjusted(-pad, 0.0, pad, 0.0)
        if self._hit_cache != rect:
            self._hit_cache = rect
            self.prepareGeometryChange()  # re-index the scene's hit cache
        return rect

    def paint(self, p, *args):  # noqa: N802 (Qt API)
        """Fill the exact region rect (not the padded interactive zone)."""
        p.setBrush(self.currentBrush)
        p.setPen(pg.mkPen(None))
        p.drawRect(self._exact_rect())

    # ------------------------------------------------------------ interaction
    def _tool_active(self) -> bool:
        """True while the select-window or zoom tool is toggled on."""
        vb = self.getViewBox()
        return bool(getattr(vb, "select_mode", False) or getattr(vb, "zoom_mode", False))

    def _select_tool_active(self) -> bool:
        vb = self.getViewBox()
        return bool(getattr(vb, "select_mode", False))

    def mouseDragEvent(self, ev):  # noqa: N802 (pyqtgraph API)
        if ev.button() != Qt.MouseButton.LeftButton:
            return super().mouseDragEvent(ev)
        if ev.isStart():
            self._edge = self.edge_at(ev.buttonDownPos().x())
        if self._tool_active():
            # zoom wins everywhere; with the select tool, edges are still
            # editable: pressing near an edge enters edit mode instead of
            # drawing a new window.
            if self._select_tool_active() and self._edge is not None:
                return self._drag_edge(ev)
            return super().mouseDragEvent(ev)
        if self._edge is not None:
            return self._drag_edge(ev)
        return self._pan(ev)  # interior: pan the signals, never draw/move

    def _drag_edge(self, ev) -> None:
        """Live-resize the grabbed edge; all panels follow, commit on release."""
        ev.accept()
        x = ev.pos().x()
        start, end = self.getRegion()
        bounds = (min(x, end), end) if self._edge == 0 else (start, max(x, start))
        self.blockSignals(True)
        self.setRegion(bounds)
        self.blockSignals(False)
        self.sig_edge_live.emit(self.wid, *self.getRegion())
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
        edge = self.edge_at(ev.pos().x())
        if self._tool_active():
            # zoom keeps its cursor; the select tool still edits edges
            if self._select_tool_active() and edge is not None:
                self._apply_cursor(Qt.CursorShape.SizeHorCursor)
            else:
                self._apply_cursor(None)  # the active tool keeps its own cursor
            return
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


