"""Fit metrics: RMSE and bias per output, per window and global."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from sysidwb.core.windows import TimeWindow

__all__ = ["WindowMetric", "OutputMetric", "Metrics", "compute_metrics"]


@dataclass
class WindowMetric:
    """Simulation error of one output signal inside one window."""

    chunk_index: int
    window: TimeWindow
    output: str
    rmse: float
    bias: float
    n: int

    @property
    def row(self) -> list:
        """Display row: [window, output, n, rmse, bias]."""
        return [self.chunk_index, self.output, self.n, self.rmse, self.bias]


@dataclass
class OutputMetric:
    """Pooled simulation error of one output signal over all windows."""

    output: str
    rmse: float
    bias: float
    n: int

    @property
    def row(self) -> list:
        """Display row: [output, n, rmse, bias]."""
        return [self.output, self.n, self.rmse, self.bias]


@dataclass
class Metrics:
    """Collection of per-window and per-output metrics."""

    per_window: list[WindowMetric] = field(default_factory=list)
    per_output: list[OutputMetric] = field(default_factory=list)

    @property
    def global_rmse(self) -> float:
        """RMSE pooled over all outputs and windows."""
        total = sum(m.n * m.rmse**2 for m in self.per_output)
        count = sum(m.n for m in self.per_output)
        return float(np.sqrt(total / count)) if count else float("nan")


def _rmse_bias(err: np.ndarray) -> tuple[float, float]:
    return float(np.sqrt(np.mean(err**2))), float(np.mean(err))


def compute_metrics(chunks: list, sims: dict[int, np.ndarray]) -> Metrics:
    """Compute metrics from simulated outputs.

    ``sims`` maps chunk index -> simulated array ``(n, n_outputs)`` with
    columns in the same order as ``chunk.outputs``.
    """
    per_window: list[WindowMetric] = []
    per_output: dict[str, list[np.ndarray]] = {}
    for chunk in chunks:
        sim = sims.get(chunk.index)
        if sim is None:
            continue
        measured = chunk.y_matrix()
        for j, name in enumerate(chunk.outputs):
            err = sim[:, j] - measured[:, j]
            rmse, bias = _rmse_bias(err)
            per_window.append(
                WindowMetric(chunk.index, chunk.effective_window, name, rmse, bias, err.size)
            )
            per_output.setdefault(name, []).append(err)
    per_output_rows = []
    for name, errs in per_output.items():
        err = np.concatenate(errs)
        rmse, bias = _rmse_bias(err)
        per_output_rows.append(OutputMetric(name, rmse, bias, err.size))
    return Metrics(per_window=per_window, per_output=per_output_rows)
