"""End-to-end orchestration: series + windows + settings -> chunks -> model.

Used by the GUI worker thread (pipeline 1 stays responsive) and by headless
tests.  No Qt imports here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from sysidwb.core.series import TimeSeries
from sysidwb.core.windows import TimeWindow, effective_windows
from sysidwb.identify.base import IdentificationResult
from sysidwb.identify.output_error import Cancelled
from sysidwb.identify.registry import run_identification
from sysidwb.identify.settings import IdentifySettings
from sysidwb.preprocess.chunk import BuildResult, Chunk, build_chunks
from sysidwb.preprocess.chunk_export import export_chunks
from sysidwb.preprocess.settings import PreprocessSettings

Progress = Callable[[float, str], None]
Cancel = Callable[[], bool]


@dataclass
class ExportConfig:
    """Where/how to export pre-processed chunks."""

    directory: str
    fmt: str = "csv"  # "csv" | "h5"


@dataclass
class RunOutcome:
    """Everything the GUI needs after "Run identification"."""

    chunks: list[Chunk] = field(default_factory=list)
    result: IdentificationResult | None = None
    warnings: list[str] = field(default_factory=list)
    skipped: dict[int, str] = field(default_factory=dict)
    exported: list[str] = field(default_factory=list)
    cancelled: bool = False


def run_pipeline(
    series: list[TimeSeries],
    windows: list[TimeWindow],
    pre: PreprocessSettings,
    ident: IdentifySettings,
    source: str = "",
    export: ExportConfig | None = None,
    progress: Progress | None = None,
    cancel: Cancel | None = None,
    input_map: dict[str, list[str]] | None = None,
) -> RunOutcome:
    """Cut/resample the windows, optionally export chunks, then identify.

    ``input_map``: input series name -> output series names it heats
    (grey-box wiring; empty entries default to positional wiring).
    """
    if progress:
        progress(0.02, "resampling windows…")
    data_start = min(s.t_start for s in series)
    data_end = max(s.t_end for s in series)
    eff = effective_windows(windows, data_start, data_end)
    if not eff:
        raise ValueError("no time window to identify on (empty data?)")

    build: BuildResult = build_chunks(series, eff, pre, source, input_map)
    outcome = RunOutcome(chunks=build.chunks, warnings=build.warnings, skipped=build.skipped)
    if not build.chunks:
        raise ValueError(
            "no usable window — "
            + ("; ".join(build.warnings) or "check signal roles and window bounds")
        )

    if export is not None:
        if progress:
            progress(0.1, "exporting chunks…")
        paths = export_chunks(build.chunks, export.directory, export.fmt, pre.timezone)
        outcome.exported = [str(p) for p in paths]

    if progress:
        progress(0.15, "identifying…")

    def fit_progress(frac: float, msg: str) -> None:
        if progress:
            progress(0.15 + 0.85 * frac, msg)

    try:
        outcome.result = run_identification(build.chunks, ident, fit_progress, cancel)
    except Cancelled:
        outcome.cancelled = True
    return outcome
