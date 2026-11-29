"""Identification worker: pipelines 2+3 run off the UI thread."""

from __future__ import annotations

from PyQt6.QtCore import QThread, pyqtSignal

from sysidwb.core.series import TimeSeries
from sysidwb.core.windows import TimeWindow
from sysidwb.identify.settings import IdentifySettings
from sysidwb.pipeline import ExportConfig, RunOutcome, run_pipeline
from sysidwb.preprocess.settings import PreprocessSettings

__all__ = ["IdentWorker"]


class IdentWorker(QThread):
    """Runs :func:`run_pipeline` with progress/cancel reporting."""

    sig_progress = pyqtSignal(int, str)
    sig_done = pyqtSignal(object)  # RunOutcome
    sig_failed = pyqtSignal(str)

    def __init__(
        self,
        series: list[TimeSeries],
        windows: list[TimeWindow],
        pre: PreprocessSettings,
        ident: IdentifySettings,
        source: str = "",
        export: ExportConfig | None = None,
        input_map: dict[str, list[str]] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._args = (series, windows, pre, ident, source, export, input_map)
        self._cancelled = False

    def cancel(self) -> None:
        """Request cooperative cancellation (checked between multi-starts)."""
        self._cancelled = True

    def run(self) -> None:  # pragma: no cover - QThread entry point
        series, windows, pre, ident, source, export, input_map = self._args
        try:
            outcome: RunOutcome = run_pipeline(
                series,
                windows,
                pre,
                ident,
                source,
                export,
                progress=lambda frac, msg: self.sig_progress.emit(int(frac * 100), msg),
                cancel=lambda: self._cancelled,
                input_map=input_map,
            )
        except Exception as exc:  # noqa: BLE001 - reported to the GUI
            self.sig_failed.emit(f"{type(exc).__name__}: {exc}")
            return
        self.sig_done.emit(outcome)
