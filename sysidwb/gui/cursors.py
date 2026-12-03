"""Vertical data cursors spanning every panel, with per-signal readouts.

Inspired by oscilloscope cursors / MATLAB data tips: a cursor is one
vertical line at time ``x`` drawn on *every* panel, moved together;
each panel shows the ZOH value of its plotted series along the line
(``name: value unit``, colored per series).  Cursors are additive and
independent of time windows and model overlays.
"""

from __future__ import annotations

import pyqtgraph as pg
from PyQt6.QtCore import QObject, Qt, pyqtSignal

from sysidwb.core.series import TimeSeries
from sysidwb.gui.theme import highlight_pen_color

__all__ = ["CursorManager", "CURSOR_COLOR"]

CURSOR_COLOR = "#dddddd"  # neutral, distinct from roles and the overlay
SELECTED_FILL = (255, 212, 59, 110)  # selected readout background (theme accent)


class CursorLine(pg.InfiniteLine):
    """A cursor's line on one panel: draggable, click selects the cursor."""

    sig_clicked = pyqtSignal(object)  # the owning _Cursor

    def mouseClickEvent(self, ev):  # noqa: N802 (pyqtgraph API)
        if ev.button() == Qt.MouseButton.LeftButton and self.cursor is not None:
            ev.accept()
            self.sig_clicked.emit(self.cursor)
        else:
            super().mouseClickEvent(ev)


class _Cursor:
    """One cursor: an InfiniteLine per panel + the readout TextItems."""

    def __init__(self, x: float, stack) -> None:
        self.stack = stack
        self.x = float(x)
        self._syncing = False  # re-entrancy guard for cross-panel drag sync
        self.selected = False
        self.lines: dict[int, CursorLine] = {}        # id(panel) -> line
        self.labels: dict[int, pg.TextItem] = {}          # id(panel) -> readout
        for panel in stack.panels:
            self._attach(panel)

    # ----------------------------------------------------------------- pieces
    def _attach(self, panel) -> None:
        line = CursorLine(
            pos=self.x, angle=90, movable=True,
            pen=pg.mkPen(CURSOR_COLOR, width=1, style=Qt.PenStyle.DashLine),
            hoverPen=pg.mkPen(CURSOR_COLOR, width=2),
        )
        line.cursor = self  # back-reference for the click/drag handlers
        line.setZValue(15)  # above window regions, below nothing interactive
        line.sigPositionChanged.connect(self._on_line_moved)
        line.sig_clicked.connect(self.stack.cursors._on_clicked)
        panel.item.addItem(line)
        label = pg.TextItem(anchor=(0.0, 0.0), fill=(0, 0, 0, 150))
        label.setZValue(20)
        panel.item.addItem(label, ignoreBounds=True)
        self.lines[id(panel)] = line
        self.labels[id(panel)] = label
        self._update_panel(panel)

    def set_selected(self, selected: bool) -> None:
        """Visual selection: solid accent line + accented readout fill."""
        self.selected = selected
        color = highlight_pen_color() if selected else CURSOR_COLOR
        style = Qt.PenStyle.SolidLine if selected else Qt.PenStyle.DashLine
        width = 2.0 if selected else 1.0
        for line in self.lines.values():
            line.setPen(pg.mkPen(color, width=width, style=style))
            line.setHoverPen(pg.mkPen(color, width=width + 1.0))
        fill = SELECTED_FILL if selected else (0, 0, 0, 150)
        for label in self.labels.values():
            label.fill = pg.mkBrush(*fill)
            label.update()

    def detach(self) -> None:
        for panel in list(self.stack.panels):
            self._detach_panel(panel)

    def _detach_panel(self, panel) -> None:
        for store in (self.lines, self.labels):
            item = store.pop(id(panel), None)
            if item is not None:
                panel.item.removeItem(item)

    # ---------------------------------------------------------------- update
    def _on_line_moved(self, *args) -> None:
        """A line was dragged: read its x, propagate to every panel once."""
        line = args[0] if args and isinstance(args[0], pg.InfiniteLine) else None
        if line is None:  # defensive: first stored line
            line = next(iter(self.lines.values()))
        if self._syncing:
            return
        self._syncing = True
        try:
            self.moved(float(line.value()))
        finally:
            self._syncing = False

    def moved(self, x: float) -> None:
        """One panel's line was dragged: propagate and refresh readouts."""
        self.x = float(x)
        for panel in self.stack.panels:
            line = self.lines.get(id(panel))
            if line is not None and line.value() != self.x:
                line.setPos(self.x)
        self.refresh()

    def refresh(self) -> None:
        for panel in self.stack.panels:
            if id(panel) in self.lines:
                self._update_panel(panel)

    def _update_panel(self, panel) -> None:
        label = self.labels.get(id(panel))
        if label is None:
            return
        parts = []
        for name in panel.curves:
            if name.startswith("__"):
                continue
            series: TimeSeries | None = panel.series_map.get(name)
            value = series.value_at(self.x) if series is not None else None
            color = panel.color_of(name) or CURSOR_COLOR
            text = f"{value:.3g}" if value is not None else "—"
            unit = f" {series.unit}" if (series is not None and series.unit) else ""
            parts.append(
                f"<span style='color:{color};white-space:pre'>"
                f"{name}: {text}{unit}</span>"
            )
        label.setHtml("<br>".join(parts) or "<i>no signal</i>")
        top = panel.viewbox.viewRange()[1][1]
        label.setPos(self.x, top)


class CursorManager(QObject):
    """Owns the cursors of one :class:`~sysidwb.gui.plot_stack.PlotStack`.

    At most one cursor is *selected* (click its line); selection is
    exclusive with time-window selection and is what ``Del`` removes.
    """

    sig_selection_changed = pyqtSignal(object)  # selected _Cursor | None

    def __init__(self, stack, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.stack = stack
        self.cursors: list[_Cursor] = []
        self.selected: _Cursor | None = None

    # -------------------------------------------------------------- selection
    def select(self, cursor: _Cursor | None) -> None:
        """Select one cursor (or None); restyles and notifies once."""
        if cursor is not None and cursor not in self.cursors:
            cursor = None
        if cursor is self.selected:
            return
        if self.selected is not None:
            self.selected.set_selected(False)
        self.selected = cursor
        if cursor is not None:
            cursor.set_selected(True)
        self.sig_selection_changed.emit(cursor)

    def _on_clicked(self, cursor: _Cursor) -> None:
        self.select(None if cursor is self.selected else cursor)

    def _after_remove(self, cursor: _Cursor) -> None:
        if self.selected is cursor:
            self.selected = None
            self.sig_selection_changed.emit(None)

    # ------------------------------------------------------------------- add
    def add(self, x: float) -> int:
        """Add a cursor at ``x``; returns its index."""
        cursor = _Cursor(x, self.stack)
        cursor.refresh()
        self.cursors.append(cursor)
        self.select(cursor)
        return len(self.cursors) - 1

    def remove(self, cursor: _Cursor) -> None:
        """Remove one cursor (deselects it first)."""
        cursor.detach()
        self.cursors.remove(cursor)
        self._after_remove(cursor)

    def attach_panel(self, panel) -> None:
        """Show every existing cursor on a newly added panel."""
        for cursor in self.cursors:
            cursor._attach(panel)  # noqa: SLF001 - same module
        self.refresh()

    def detach_panel(self, panel) -> None:
        for cursor in self.cursors:
            cursor._detach_panel(panel)  # noqa: SLF001 - same module

    # ---------------------------------------------------------------- remove
    def remove_nearest(self, x: float) -> bool:
        """Remove the cursor closest to ``x``; False when there is none."""
        if not self.cursors:
            return False
        best = min(self.cursors, key=lambda c: abs(c.x - float(x)))
        self.remove(best)
        return True

    def clear(self) -> int:
        """Remove every cursor; returns how many."""
        for cursor in self.cursors:
            cursor.detach()
        n = len(self.cursors)
        self.cursors.clear()
        had_selection = self.selected is not None
        self.selected = None
        if had_selection:
            self.sig_selection_changed.emit(None)
        return n

    # ------------------------------------------------------------------ state
    def refresh(self) -> None:
        for cursor in self.cursors:
            cursor.refresh()

    def positions(self) -> list[float]:
        return [c.x for c in self.cursors]
