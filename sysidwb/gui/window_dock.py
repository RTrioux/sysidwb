"""Dock listing the time windows (id/start/end/duration/kind) + actions."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sysidwb.gui.format import fmt_time, human_duration
from sysidwb.gui.widgets import fill_table_row, make_table
from sysidwb.gui.window_manager import GWindow, WindowsModel

__all__ = ["WindowDock", "TESTING_COLOR"]

TESTING_COLOR = "#e03131"  # red cue for testing windows


class WindowDock(QWidget):
    """Table of windows + add/remove/clear buttons.

    Every window is either *identification* (the fit uses it) or *testing*
    (the fitted model is only evaluated on it).  Click a row to highlight
    the window on all plots; double-click also zooms to it; right-click a
    row to flip its kind.  With no window at all, the whole range is used.
    """

    sig_add_from_view = pyqtSignal(str)  # window kind to create
    sig_remove_selected = pyqtSignal()
    sig_clear_all = pyqtSignal()
    sig_zoom_to = pyqtSignal(float, float)
    sig_toggle_kind = pyqtSignal(int)  # window id

    def __init__(self, model: WindowsModel, tz: str = "UTC", parent: QWidget | None = None):
        super().__init__(parent)
        self._model = model
        self.tz = tz
        self._table = make_table(["#", "Start", "End", "Duration", "Kind"], stretch=3)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.itemClicked.connect(self._on_click)
        self._table.itemDoubleClicked.connect(self._on_double_click)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_context_menu)

        add_id = QPushButton("＋ identification")
        add_id.setToolTip("Add an identification window covering the visible time range")
        add_id.clicked.connect(lambda: self.sig_add_from_view.emit("identification"))
        add_test = QPushButton("＋ testing")
        add_test.setToolTip(
            "Add a testing window: the fitted model is evaluated there, never trained"
        )
        add_test.clicked.connect(lambda: self.sig_add_from_view.emit("testing"))
        remove = QPushButton("Remove")
        remove.setToolTip("Remove the selected window (or Del key)")
        remove.clicked.connect(self.sig_remove_selected.emit)
        clear = QPushButton("Clear")
        clear.setToolTip("Remove all windows — the whole range is then used")
        clear.clicked.connect(self.sig_clear_all.emit)

        buttons = QHBoxLayout()
        buttons.addWidget(add_id)
        buttons.addWidget(add_test)
        buttons.addStretch(1)
        buttons.addWidget(remove)
        buttons.addWidget(clear)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self._table, 1)
        layout.addLayout(buttons)
        model.sig_windows_changed.connect(self.refresh)
        model.sig_selection_changed.connect(self._on_selection)
        self.refresh(model.windows())

    def attach_tool_action(self, action) -> None:
        """Add a checkable tool button (e.g. "Select window") next to Add."""
        from PyQt6.QtWidgets import QToolButton

        button = QToolButton()
        button.setDefaultAction(action)  # shares check state + shortcut
        self.layout().itemAt(1).layout().insertWidget(2, button)

    # ------------------------------------------------------------------ update
    def refresh(self, windows: list[GWindow]) -> None:
        """Rebuild the table from the model."""
        tz = self.tz
        self._table.setRowCount(0)
        for w in sorted(windows, key=lambda x: x.start):
            row = self._table.rowCount()
            fill_table_row(
                self._table,
                row,
                [w.id, fmt_time(w.start, tz), fmt_time(w.end, tz),
                 human_duration(w.duration), w.kind],
            )
            if w.is_testing:
                self._table.item(row, 4).setForeground(QColor(TESTING_COLOR))
        if not windows:
            fill_table_row(self._table, 0, ["—", "(whole range)", "", "", "identification"])

    def set_timezone(self, tz: str) -> None:
        """Update the display timezone and refresh."""
        self.tz = tz
        self.refresh(self._model.windows())

    # ------------------------------------------------------------------- select
    def _on_click(self, item) -> None:
        wid = self._window_id_at(item.row())
        if wid is not None:
            self._model.select(wid)

    def _on_double_click(self, item) -> None:
        wid = self._window_id_at(item.row())
        if wid is not None:
            self._model.select(wid)
            w = next((x for x in self._model.windows() if x.id == wid), None)
            if w:
                self.sig_zoom_to.emit(w.start, w.end)

    def _window_id_at(self, row: int) -> int | None:
        item = self._table.item(row, 0)
        try:
            return int(item.text()) if item is not None else None
        except ValueError:
            return None

    # ------------------------------------------------------------------ context
    def _on_context_menu(self, pos) -> None:
        """Right-click on a row: flip identification <-> testing."""
        item = self._table.itemAt(pos)
        wid = self._window_id_at(item.row()) if item is not None else None
        if wid is None:
            return
        window = next((w for w in self._model.windows() if w.id == wid), None)
        other = "testing" if (window and not window.is_testing) else "identification"
        menu = QMenu(self)
        toggle = QAction(f"Mark as {other}", menu)
        toggle.triggered.connect(lambda: self.sig_toggle_kind.emit(wid))
        menu.addAction(toggle)
        menu.exec(self._table.viewport().mapToGlobal(pos))

    def _on_selection(self, window: GWindow | None) -> None:
        if window is None:
            self._table.clearSelection()
            return
        for row in range(self._table.rowCount()):
            if self._window_id_at(row) == window.id:
                self._table.selectRow(row)
                return
