"""End-to-end orchestration: series + windows + settings -> chunks -> model.

Used by the GUI worker thread (pipeline 1 stays responsive) and by headless
tests.  No Qt imports here.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace

from sysidwb.core.series import TimeSeries
from sysidwb.core.windows import KIND_TESTING, TimeWindow, effective_windows
from sysidwb.identify.base import IdentificationResult
from sysidwb.identify.metrics import Metrics, compute_metrics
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
    # evaluation on *testing* windows (the model is never fitted there)
    test_indices: set[int] = field(default_factory=set)
    validation: Metrics | None = None
    validation_sims: dict[int, object] = field(default_factory=dict)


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

    # testing windows are evaluated, never fitted; the manual window
    # selection (settings.windows) still narrows the *identification* set
    outcome.test_indices = {
        i for i, w in enumerate(eff) if w.kind == KIND_TESTING
    }
    ident_idx = {i for i, w in enumerate(eff) if i not in outcome.test_indices}
    if outcome.test_indices:
        if ident.windows is not None:
            ident_idx &= set(ident.windows)
        if not ident_idx:
            raise ValueError(
                "every window is marked 'testing' — mark at least one "
                "'identification' window for the fit"
            )
        ident = replace(ident, windows=sorted(ident_idx))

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

    # evaluate the fitted model on the testing windows (if any)
    test_chunks = [c for c in build.chunks if c.index in outcome.test_indices]
    if test_chunks and outcome.result is not None and outcome.result.model is not None:
        model = outcome.result.model
        try:
            outcome.validation_sims = {
                c.index: model.simulate(
                    c.y_matrix()[0], c.u_matrix(), c.d_matrix(), c.t
                )
                for c in test_chunks
            }
            outcome.validation = compute_metrics(test_chunks, outcome.validation_sims)
        except Exception as exc:  # noqa: BLE001 - evaluation is best-effort
            outcome.warnings.append(f"testing-window evaluation failed: {exc}")
    missing = outcome.test_indices - set(outcome.validation_sims)
    if missing:
        outcome.warnings.append(
            "testing window(s) "
            + ", ".join(f"#{i}" for i in sorted(missing))
            + " could not be evaluated (check roles / data coverage)"
        )
    return outcome
