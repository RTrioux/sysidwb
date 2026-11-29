"""Dock listing imported series with role badges and panel assignment.

- Role column: colored combo (output y / input u / disturbance d / unused),
- Panel column: which stacked plot hosts the series ("—" = not plotted,
  "1..N" = panel index, "+ new panel" appends one).
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QPalette
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from sysidwb.core.series import Role, TimeSeries
from sysidwb.gui.theme import role_color

__all__ = ["SeriesDock"]

NEW_PANEL = object()  # sentinel combo data


class SeriesDock(QWidget):
    """Signal list with editable role and panel assignment."""

    sig_role_changed = pyqtSignal(str, object)      # name, Role
    sig_panel_changed = pyqtSignal(str, object)     # name, int | None | NEW_PANEL
    sig_selection_changed = pyqtSignal(str)         # name (row clicked)
    sig_unit_changed = pyqtSignal(str, str)         # name, unit

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._series: list[TimeSeries] = []
        self._populating = False
        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Series", "Role", "Panel", "Unit"])
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.horizontalHeader().setStretchLastSection(False)
        self._table.setColumnWidth(0, 220)
        self._table.setColumnWidth(3, 70)
        self._table.itemClicked.connect(self._on_item_clicked)
        self._table.itemChanged.connect(self._on_unit_edited)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self._table)

    # ---------------------------------------------------------------- populate
    def set_series(self, series: list[TimeSeries]) -> None:
        """Rebuild the whole table (after import or session load)."""
        self._populating = True
        try:
            self._series = list(series)
            self._table.setRowCount(0)
            for s in series:
                self._append_row(s)
        finally:
            self._populating = False

    def _append_row(self, s: TimeSeries) -> None:
        row = self._table.rowCount()
        self._table.insertRow(row)
        name = QTableWidgetItem(s.name)
        name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
        name.setToolTip(f"{s.name} — {s.t.size} samples")
        self._table.setItem(row, 0, name)

        role_combo = QComboBox()
        for role in Role:
            role_combo.addItem(f"{role.badge or '·'}  {role.value}", role)
        role_combo.setCurrentText(s.role.value)
        self._color_role_combo(role_combo, s.role)
        role_combo.currentIndexChanged.connect(
            lambda idx, name=s.name, combo=role_combo: self._on_role(name, combo)
        )
        self._table.setCellWidget(row, 1, role_combo)

        panel_combo = QComboBox()
        panel_combo.addItem("—", None)
        panel_combo.currentIndexChanged.connect(
            lambda idx, name=s.name, combo=panel_combo: self._on_panel(name, combo)
        )
        self._table.setCellWidget(row, 2, panel_combo)

        unit = QTableWidgetItem(s.unit or "")
        unit.setToolTip("Editable unit label (display/export metadata)")
        unit.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self._table.setItem(row, 3, unit)  # editable by default

    def _on_unit_edited(self, item) -> None:
        """User typed a new unit in the Unit column."""
        if self._populating or item.column() != 3 or not self._series:
            return
        row = item.row()
        if 0 <= row < len(self._series):
            unit = item.text().strip()
            self._series[row].unit = unit or None
            self.sig_unit_changed.emit(self._series[row].name, unit)

    # ------------------------------------------------------------- panel combos
    def set_panel_options(self, panel_count: int, assignment: dict[str, int | None]) -> None:
        """Refresh the panel combos (called after panels are (re)created)."""
        for row, s in enumerate(self._series):
            combo = self._table.cellWidget(row, 2)
            if not isinstance(combo, QComboBox):
                continue
            current = assignment.get(s.name)
            with with_qcombo_blocked(combo):
                combo.clear()
                combo.addItem("—", None)
                for i in range(panel_count):
                    combo.addItem(str(i + 1), i)
                combo.addItem("+ new panel", NEW_PANEL)
                if current is None:
                    combo.setCurrentIndex(0)
                else:
                    k = (current if isinstance(current, int) else 0) + 1
                    combo.setCurrentIndex(min(k, panel_count))

    def _on_role(self, name: str, combo: QComboBox) -> None:
        role = combo.currentData()
        self._color_role_combo(combo, role)
        self.sig_role_changed.emit(name, role)

    def _on_panel(self, name: str, combo: QComboBox) -> None:
        self.sig_panel_changed.emit(name, combo.currentData())

    def _on_item_clicked(self, item) -> None:
        self.sig_selection_changed.emit(self._series[item.row()].name)

    def _color_role_combo(self, combo: QComboBox, role: Role) -> None:
        """Tint the combo text with the role color, keeping the theme background.

        A stylesheet would hand the widget over to QStyleSheetStyle, which
        paints its own (unthemed, light) background — the bug behind the
        "reversed theme" combos.  Tinting a *copy of the current application
        palette* keeps the themed background; the copy must come from the
        app palette (not from a bare ``QPalette()``), because Qt resolves a
        custom palette against the widget's *previous* palette, which
        would freeze the old theme's background.  MainWindow re-runs
        :meth:`refresh_role_colors` after every theme switch.
        """
        pal = QPalette(QApplication.palette())
        color = QColor(role_color(role))
        pal.setColor(QPalette.ColorRole.WindowText, color)
        pal.setColor(QPalette.ColorRole.Text, color)
        pal.setColor(QPalette.ColorRole.ButtonText, color)
        combo.setPalette(pal)

    def refresh_role_colors(self) -> None:
        """Re-apply role colors after a theme switch (called by MainWindow)."""
        for row, s in enumerate(self._series):
            combo = self._table.cellWidget(row, 1)
            if isinstance(combo, QComboBox):
                self._color_role_combo(combo, s.role)


class _qcombo_blocker:
    """Context manager: block signals while programmatically updating a combo."""

    def __init__(self, combo: QComboBox) -> None:
        self.combo = combo

    def __enter__(self) -> None:
        self.combo.blockSignals(True)

    def __exit__(self, *args) -> None:
        self.combo.blockSignals(False)


def with_qcombo_blocked(combo: QComboBox) -> _qcombo_blocker:
    """Block combo signals inside a ``with`` block."""
    return _qcombo_blocker(combo)


def highlight_brush(color: str) -> QBrush:
    """Small helper used by tests to verify badge coloring."""
    return QBrush(QColor(color))
