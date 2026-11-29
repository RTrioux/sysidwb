"""Model interface and identification result types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, runtime_checkable

import numpy as np

if TYPE_CHECKING:
    from sysidwb.identify.metrics import Metrics

__all__ = [
    "ParamSpec",
    "ParamInfo",
    "Model",
    "IdentificationResult",
    "select_chunks",
]


@dataclass(frozen=True)
class ParamSpec:
    """Specification of one model parameter for fitting and reporting."""

    name: str
    lo: float
    hi: float
    unit: str = ""
    description: str = ""
    log: bool = True  # sample initial guesses log-uniformly


@dataclass
class ParamInfo:
    """A fitted (or fixed) parameter value with physical meaning."""

    value: float
    unit: str = ""
    description: str = ""


@runtime_checkable
class Model(Protocol):
    """A callable identified model.

    ``simulate(x0, u, d, t)`` integrates the model on the uniform grid
    ``t`` (epoch seconds, step ``dt``), holding inputs/disturbances
    zero-order between grid points, from initial state ``x0``.
    """

    params: dict[str, ParamInfo]

    def simulate(
        self, x0: np.ndarray, u: np.ndarray, d: np.ndarray, t: np.ndarray
    ) -> np.ndarray:
        """Return the model output ``y`` with shape ``(len(t), n_outputs)``."""
        ...  # pragma: no cover - protocol


@dataclass
class IdentificationResult:
    """Everything the GUI needs after a fit: model, metrics, simulations."""

    method: str
    model: Model
    metrics: Metrics
    sims: dict[int, np.ndarray] = field(default_factory=dict)  # chunk index -> (n, nz)
    params: dict[str, ParamInfo] = field(default_factory=dict)
    structure: dict = field(default_factory=dict)
    fit_info: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    elapsed_s: float = 0.0
    log_path: str = ""


def select_chunks(chunks: list, settings) -> list:
    """Chunks selected by the settings (``windows`` indices; None = all)."""
    if settings.windows is None:
        return list(chunks)
    wanted = set(settings.windows)
    return [c for c in chunks if c.index in wanted]


def export_params_json(path, params: dict[str, ParamInfo], method: str) -> None:
    """Write identified parameters (with units/descriptions) to a JSON file."""
    import json
    from pathlib import Path

    payload = {
        "method": method,
        "params": {
            name: {
                "value": float(p.value),
                "unit": p.unit,
                "description": p.description,
            }
            for name, p in params.items()
        },
    }
    Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
