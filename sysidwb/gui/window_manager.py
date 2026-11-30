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

from sysidwb.core.windows import KIND_IDENTIFICATION, KIND_TESTING, TimeWindow

__all__ = ["GWindow", "WindowsModel"]


@dataclass(frozen=True)
class GWindow:
    """A GUI time window: bounds, stable identity and kind (id/test)."""

    id: int
    start: float
    end: float
    kind: str = KIND_IDENTIFICATION

    @property
    def duration(self) -> float:
        """Window length in seconds."""
        return self.end - self.start

    @property
    def is_testing(self) -> bool:
        """True when this window is a *testing* window."""
        return self.kind == KIND_TESTING

    @property
    def as_window(self) -> TimeWindow:
        """Pure-core view of this window."""
        return TimeWindow(self.start, self.end, self.kind)


def _merge(items: list[GWindow], preferred: int | None = None) -> list[GWindow]:
    """Sorted union **per kind**; overlapping groups keep one id.

    Windows only merge within their own kind (identification/testing never
    merge — they may overlap).  The kept id is ``preferred`` when the group
    contains it, otherwise the id of the earliest-starting window.
    """
    out: list[GWindow] = []
    for kind in (KIND_IDENTIFICATION, KIND_TESTING):
        group: list[GWindow] = []
        for w in sorted(
            (x for x in items if x.kind == kind), key=lambda x: (x.start, x.end)
        ):
            if group and w.start <= group[-1].end:  # overlap or touching
                prev = group[-1]
                wid = preferred if preferred in (prev.id, w.id) else prev.id
                group[-1] = GWindow(wid, prev.start, max(prev.end, w.end), kind)
            else:
                group.append(w)
        out.extend(group)
    return sorted(out, key=lambda w: (w.start, w.end))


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

    def add(self, start: float, end: float, kind: str = KIND_IDENTIFICATION) -> None:
        """Add a window (merged with any overlapping one)."""
        if end <= start:
            return
        new = GWindow(next(self._next_id), start, end, kind)
        self._commit(self._windows + [new], "add window")

    def edit(self, wid: int, start: float, end: float) -> None:
        """Move/resize window ``wid`` (re-merged; id and kind survive)."""
        existing = next((w for w in self._windows if w.id == wid), None)
        if existing is None:
            return
        others = [w for w in self._windows if w.id != wid]
        moved = GWindow(wid, start, max(end, start + 1e-9), existing.kind)
        merged = _merge(others + [moved], preferred=wid)
        self.undo_stack.push(_SnapshotCommand(self, self._windows, merged, "edit window"))

    def set_kind(self, wid: int, kind: str) -> None:
        """Mark a window as 'identification' or 'testing' (undoable)."""
        if kind not in (KIND_IDENTIFICATION, KIND_TESTING):
            return
        updated = [replace(w, kind=kind) if w.id == wid else w for w in self._windows]
        self._commit(updated, f"set window {kind}")

    def toggle_kind(self, wid: int) -> None:
        """Flip a window between identification and testing."""
        w = next((x for x in self._windows if x.id == wid), None)
        if w is not None:
            self.set_kind(
                wid,
                KIND_IDENTIFICATION if w.is_testing else KIND_TESTING,
            )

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
