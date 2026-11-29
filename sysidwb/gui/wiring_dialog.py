"""Model wiring dialog: which output zone(s) each input heats (grey-box).

A checkbox matrix — rows are input series, columns are output zones.  One
input may heat several zones (e.g. one boiler feeding several radiators);
each checked edge gets its own effective-gain parameter.  Unmapped inputs
fall back to the positional default (k-th input heats the k-th output).

The black-box ``arx`` method ignores this wiring and learns all
input->output relations from the data.
"""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from sysidwb.core.series import Role, TimeSeries

__all__ = ["WiringDialog"]


class WiringDialog(QDialog):
    """Edit the input -> zone(s) wiring used by the grey-box RC model."""

    def __init__(
        self,
        series: list[TimeSeries],
        input_map: dict[str, list[str]] | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Model wiring (grey-box)")
        self.setMinimumWidth(560)
        inputs = [s.name for s in series if s.role is Role.INPUT]
        outputs = [s.name for s in series if s.role is Role.OUTPUT]
        mapping = {k: list(v or []) for k, v in (input_map or {}).items()}

        hint = QLabel(
            "Check which zone(s) each input heats — an input may heat several "
            "zones (one effective-gain parameter per edge).<br>"
            "Unmapped inputs default to <i>positional wiring</i>: the k-th "
            "input heats the k-th output (k % n_zones)."
        )
        hint.setWordWrap(True)

        self._table = QTableWidget(len(inputs), max(1, len(outputs)))
        self._table.setHorizontalHeaderLabels(outputs or ["(no output assigned)"])
        self._table.setVerticalHeaderLabels(inputs or ["(no input assigned)"])
        self._table.verticalHeader().setVisible(True)
        self._table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        for i, name in enumerate(inputs):
            for j, out in enumerate(outputs):
                box = QCheckBox()
                box.setChecked(out in mapping.get(name, []))
                box.setToolTip(f"'{name}' heats '{out}'")
                self._table.setCellWidget(i, j, box)
        self._inputs = inputs
        self._outputs = outputs

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self._table)
        grid = QGridLayout()
        grid.addWidget(buttons)
        layout.addLayout(grid)
        if not inputs or not outputs:
            hint.setText(
                "Assign at least one output (y) and one input (u) series "
                "before defining the wiring."
            )
            self._table.setEnabled(False)

    def wiring(self) -> dict[str, list[str]]:
        """The edited map: input name -> output names it heats (may be empty)."""
        out: dict[str, list[str]] = {}
        for i, name in enumerate(self._inputs):
            zones = [
                self._outputs[j]
                for j in range(len(self._outputs))
                if isinstance(self._table.cellWidget(i, j), QCheckBox)
                and self._table.cellWidget(i, j).isChecked()
            ]
            out[name] = zones
        return out
