"""Report dock: fit summary, parameters with physical meaning, metrics."""

from __future__ import annotations

import html

from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from sysidwb.gui.format import fmt_time
from sysidwb.gui.widgets import fill_table_row, make_table
from sysidwb.identify.base import IdentificationResult, export_params_json

__all__ = ["ReportDock"]


class ReportDock(QWidget):
    """Metrics + parameter report of the last identification run."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._result: IdentificationResult | None = None
        self._tz = "UTC"
        self._summary = QLabel("No identification yet — assign roles, then Run identification.")
        self._summary.setWordWrap(True)
        self._params = make_table(["Parameter", "Value", "Unit", "Description"], stretch=3)
        self._metrics = make_table(["Window", "Output", "n", "RMSE", "Bias"])
        self._global = make_table(["Output", "n", "RMSE", "Bias"])
        self._validation = make_table(["Testing window", "Output", "n", "RMSE", "Bias"])
        self._notes = QPlainTextEdit()
        self._notes.setReadOnly(True)
        self._notes.setMaximumHeight(110)

        export = QPushButton("Export params…")
        export.setToolTip(
            "Parameters only, as JSON — for the full model "
            "(structure, settings, windows) use File → Export identified model"
        )
        export.clicked.connect(self._export_params)

        tabs = QTabWidget()
        tabs.addTab(self._params, "Parameters")
        tabs.addTab(self._metrics, "Per window")
        tabs.addTab(self._global, "Global")
        tabs.addTab(self._validation, "Validation")
        tabs.setTabVisible(tabs.indexOf(self._validation), False)
        self._tabs = tabs
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self._summary)
        layout.addWidget(tabs, 1)
        layout.addWidget(QLabel("Warnings / notes:"))
        layout.addWidget(self._notes)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(export)
        layout.addLayout(row)

    def set_timezone(self, tz: str) -> None:
        """Display timezone for window rows."""
        self._tz = tz

    # ---------------------------------------------------------------- display
    def show_result(
        self,
        result: IdentificationResult | None,
        chunks: list | None = None,
        validation=None,
    ) -> None:
        """Display an identification result (None clears the report).

        ``validation``: metrics of the fitted model on *testing* windows
        (None = no testing window / clear the tab).
        """
        self._result = result
        self._params.setRowCount(0)
        self._metrics.setRowCount(0)
        self._global.setRowCount(0)
        self.show_validation(validation)
        if result is None:
            self._summary.setText("No identification yet.")
            self._notes.clear()
            return
        summary_tail = (
            f" | testing RMSE {validation.global_rmse:.3g} "
            f"({sum(m.n for m in validation.per_output)} samples)"
            if validation is not None and validation.per_output
            else ""
        )
        fit = result.fit_info
        self._summary.setText(
            f"<b>{result.method}</b> — {result.elapsed_s:.1f} s, "
            f"{fit.get('n_starts', 1)} start(s), cost {fit.get('cost', float('nan')):.3g}"
            + self._wiring_html(result, chunks)
            + summary_tail
        )
        for name, p in result.params.items():
            fill_table_row(
                self._params, self._params.rowCount(),
                [name, f"{p.value:.4g}", p.unit, p.description],
            )
        for m in result.metrics.per_window:
            fill_table_row(
                self._metrics,
                self._metrics.rowCount(),
                [f"#{m.chunk_index}", m.output, m.n, f"{m.rmse:.4f}", f"{m.bias:+.4f}"],
            )
        for m in result.metrics.per_output:
            fill_table_row(
                self._global,
                self._global.rowCount(),
                [m.output, m.n, f"{m.rmse:.4f}", f"{m.bias:+.4f}"],
            )
        notes = list(result.warnings)
        notes.append(f"log: {result.log_path}" if result.log_path else "")
        self._notes.setPlainText("\n".join(n for n in notes if n))

    def window_label(self, start: float, end: float) -> str:
        """Human label for a window, used in summary rows."""
        return f"{fmt_time(start, self._tz)} → {fmt_time(end, self._tz)}"

    def show_validation(self, metrics) -> None:
        """Fill (or hide/clear) the Validation tab: testing windows only."""
        self._validation.setRowCount(0)
        visible = metrics is not None and bool(metrics.per_window)
        self._tabs.setTabVisible(self._tabs.indexOf(self._validation), visible)
        if not visible:
            return
        for m in metrics.per_window:
            fill_table_row(
                self._validation,
                self._validation.rowCount(),
                [f"#{m.chunk_index}", m.output, m.n, f"{m.rmse:.4f}", f"{m.bias:+.4f}"],
            )

    @staticmethod
    def _wiring_html(result: IdentificationResult, chunks: list | None) -> str:
        """Wiring lines (grey-box): 'input → zone(s)' resolved per chunk."""
        if not chunks or result.method != "greybox-rc-output-error":
            return ""
        first = chunks[0]
        lines = []
        for name, zones in zip(first.inputs, first.input_zones, strict=False):
            targets = "+".join(first.outputs[z] for z in zones) or "—"
            lines.append(f"{name} → {targets}")
        if not lines:
            return ""
        joined = "<br>".join(html.escape(line) for line in lines)
        return f"<br><b>wiring:</b> {joined}"

    def _export_params(self) -> None:
        if self._result is None:
            return
        from PyQt6.QtWidgets import QFileDialog, QMessageBox

        path, _ = QFileDialog.getSaveFileName(
            self, "Export model parameters", "model_params.json", "JSON (*.json)"
        )
        if path:
            export_params_json(path, self._result.params, self._result.method)
            QMessageBox.information(self, "Export", f"Parameters written to {path}")
