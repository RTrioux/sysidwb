"""Time-window model with merge-on-add semantics and an undo/redo stack.

Windows carry stable ids (surviving merges of the window they belong to) so
plots and the dock can track selection across edits.  Every user mutation is
a QUndoCommand snapshotting the whole (small) window list.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, replace

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QUndoCommand, QUndoStack

from sysidwb.core.windows import TimeWindow

__all__ = ["GWindow", "WindowsModel"]


@dataclass(frozen=True)
class GWindow:
    """A GUI time window: bounds plus a stable identity."""

    id: int
    start: float
    end: float

    @property
    def duration(self) -> float:
        """Window length in seconds."""
        return self.end - self.start

    @property
    def as_window(self) -> TimeWindow:
        """Pure-core view of this window."""
        return TimeWindow(self.start, self.end)


def _merge(items: list[GWindow], preferred: int | None = None) -> list[GWindow]:
    """Sorted, non-overlapping union; overlapping groups keep one id.

    The kept id is ``preferred`` when the group contains it, otherwise the id
    of the earliest-starting window of the group.
    """
    ordered = sorted(items, key=lambda w: (w.start, w.end))
    out: list[GWindow] = []
    for w in ordered:
        if out and w.start <= out[-1].end:  # overlap or touching
            wid = preferred if preferred in (out[-1].id, w.id) else out[-1].id
            out[-1] = GWindow(wid, out[-1].start, max(out[-1].end, w.end))
        else:
            out.append(w)
    return out


class WindowsModel(QObject):
    """User time windows + selection, with undo/redo.

    With no window, :meth:`effective` returns the whole data range
    (clipped to the loaded data).
    """

    sig_windows_changed = pyqtSignal(list)
    sig_selection_changed = pyqtSignal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._windows: list[GWindow] = []
        self._selected: int | None = None
        self._data_range: tuple[float, float] | None = None
        self._next_id = itertools.count(1)
        self.undo_stack = QUndoStack(self)

    # ------------------------------------------------------------- accessors
    def windows(self) -> list[GWindow]:
        """Current (sorted, non-overlapping) windows."""
        return list(self._windows)

    def effective(self) -> list[TimeWindow]:
        """Windows to identify on: user windows, or the whole range if none."""
        if self._windows:
            return [w.as_window for w in self._windows]
        if self._data_range and self._data_range[1] > self._data_range[0]:
            return [TimeWindow(*self._data_range)]
        return []

    def selected(self) -> GWindow | None:
        """Currently selected window (highlighted on plots and dock)."""
        if self._selected is None:
            return None
        return next((w for w in self._windows if w.id == self._selected), None)

    def set_data_range(self, start: float, end: float) -> None:
        """Set the loaded-data range (default window when nothing selected)."""
        self._data_range = (start, end)
        if self._windows:
            self._commit([replace(w, start=max(w.start, start), end=min(w.end, end))
                          for w in self._windows], "clip")
            self._windows = [w for w in self._windows if w.end > w.start]
            self.sig_windows_changed.emit(list(self._windows))

    # -------------------------------------------------------------- mutations
    def _commit(self, items: list[GWindow], text: str) -> None:
        merged = _merge(items, preferred=None)
        self.undo_stack.push(_SnapshotCommand(self, self._windows, merged, text))

    def add(self, start: float, end: float) -> None:
        """Add a window (merged with any overlapping one)."""
        if end <= start:
            return
        new = GWindow(next(self._next_id), start, end)
        self._commit(self._windows + [new], "add window")

    def edit(self, wid: int, start: float, end: float) -> None:
        """Move/resize window ``wid`` (re-merged; the id survives when possible)."""
        others = [w for w in self._windows if w.id != wid]
        moved = GWindow(wid, start, max(end, start + 1e-9))
        merged = _merge(others + [moved], preferred=wid)
        self.undo_stack.push(_SnapshotCommand(self, self._windows, merged, "edit window"))

    def remove(self, wid: int) -> None:
        """Remove the window with id ``wid``."""
        remaining = [w for w in self._windows if w.id != wid]
        self._commit(remaining, "remove window")

    def clear(self) -> None:
        """Remove all windows (whole range becomes the window)."""
        self._commit([], "clear windows")

    def select(self, wid: int | None) -> None:
        """Select a window (or None); highlights it on every panel."""
        if wid != self._selected:
            self._selected = wid
            self.sig_selection_changed.emit(self.selected())

    # -------------------------------------------------------------- internals
    def _apply(self, windows: list[GWindow]) -> None:
        self._windows = windows
        if self._selected is not None and not any(
            w.id == self._selected for w in windows
        ):
            self._selected = None
            self.sig_selection_changed.emit(None)
        self.sig_windows_changed.emit(list(windows))


class _SnapshotCommand(QUndoCommand):
    """Undo command holding full before/after window snapshots."""

    def __init__(
        self, model: WindowsModel, before: list[GWindow], after: list[GWindow], text: str
    ) -> None:
        super().__init__(text)
        self._model = model
        self._before = list(before)
        self._after = list(after)

    def undo(self) -> None:
        self._model._apply(list(self._before))

    def redo(self) -> None:
        self._model._apply(list(self._after))
