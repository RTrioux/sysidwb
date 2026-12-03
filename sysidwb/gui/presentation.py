"""Present identification results in the GUI: report dock + plot overlays.

The single display path shared by every producer of a simulation —
run (F5), replay/simulate (F6), session load, model import — so
reporting, overlay segments and warnings stay in sync by construction.
"""

from __future__ import annotations

from sysidwb.core.session import ModelRecord
from sysidwb.identify.base import IdentificationResult, ParamInfo
from sysidwb.identify.metrics import Metrics

__all__ = ["overlay_sims", "params_only_result", "present_result"]


def overlay_sims(stack, result: IdentificationResult, chunks: list) -> None:
    """Overlay every window's simulated output on its output's panel.

    One dashed segment per window (each initialized at the window start);
    previous overlays are cleared first.  An output that is not plotted
    gets a warning on ``result`` instead of a silent skip.
    """
    stack.clear_overlays()
    for chunk in chunks:
        sim = result.sims.get(chunk.index)
        if sim is None:
            continue
        for j, out in enumerate(chunk.outputs):
            if not stack.overlay_segment(out, chunk.t, sim[:, j]):
                result.warnings.append(f"output '{out}' is not plotted — overlay skipped")


def present_result(
    win, result: IdentificationResult, chunks: list | None, validation=None
) -> None:
    """Show ``result`` in the report dock and overlay its simulations."""
    win.report_dock.show_result(result, chunks, validation)
    overlay_sims(win.stack, result, chunks or [])


def params_only_result(
    record: ModelRecord, warnings: list[str] | None = None
) -> IdentificationResult:
    """Report entry with the model parameters only (no simulation possible)."""
    return IdentificationResult(
        method=record.method,
        model=None,
        metrics=Metrics(),
        params={
            k: ParamInfo(v, m.get("unit", ""), m.get("description", ""))
            for k, v in record.params.items()
            for m in [record.param_meta.get(k, {})]
        },
        structure=record.structure,
        warnings=list(warnings or []),
    )
