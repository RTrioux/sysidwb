"""Black-box method: first-order linear state-space, fitted by least squares.

The model (one state per output signal, same interface as the RC model):

    x[k+1] = A x[k] + Bu u[k] + Bd d[k] + c,     y[k] = x[k]

Everything is *learned from data*: every input may affect every output, no
wiring or physical knowledge is used — the "black box" counterpart of
``greybox-rc-output-error``.  Estimation is one-step-ahead ordinary least
squares (closed form, deterministic, no multi-start):

    minimize || [x_k  u_k  d_k  1] · Θ  -  x_{k+1} ||²  over all samples

Note the fit criterion is one-step prediction while the GUI overlays the
*simulated* output (recursion from the measured state at each window's
start), so long-horizon drift is possible — the usual ARX caveat.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from sysidwb.identify.base import IdentificationResult, ParamInfo, select_chunks
from sysidwb.identify.metrics import compute_metrics
from sysidwb.identify.rc_structure import IdentError

Progress = Callable[[float, str], None]
Cancel = Callable[[], bool]

__all__ = ["arx_method_label", "ARXModel", "identify_arx", "rebuild_arx"]

arx_method_label = "arx"  # registry key + settings dropdown value


class ARXModel:
    """A first-order linear state-space model with fixed matrices."""

    def __init__(self, structure: dict) -> None:
        """``structure``: ``{nz, nu, nd, dt, A, Bu, Bd, c}`` (lists/arrays)."""
        self.structure = dict(structure)
        self.nz = int(structure["nz"])
        self.nu = int(structure["nu"])
        self.nd = int(structure["nd"])
        self.dt = float(structure["dt"])
        self.A = np.array(structure["A"], dtype=np.float64)
        self.Bu = np.array(structure["Bu"], dtype=np.float64)
        self.Bd = np.array(structure["Bd"], dtype=np.float64)
        self.c = np.array(structure["c"], dtype=np.float64)
        shapes = {
            "A": (self.nz, self.nz),
            "Bu": (self.nz, self.nu),
            "Bd": (self.nz, self.nd),
            "c": (self.nz,),
        }
        for name, matrix in (("A", self.A), ("Bu", self.Bu), ("Bd", self.Bd), ("c", self.c)):
            if matrix.shape != shapes[name]:
                raise IdentError(f"{name} must have shape {shapes[name]}, got {matrix.shape}")

    # ------------------------------------------------------------- parameters
    @property
    def params(self) -> dict[str, ParamInfo]:
        """Matrix entries as flat named parameters (report/export)."""
        out: dict[str, ParamInfo] = {}
        for i in range(self.nz):
            for j in range(self.nz):
                out[f"a_{i}_{j}"] = ParamInfo(
                    float(self.A[i, j]), "-", f"influence of output {j} on output {i} per step"
                )
            for k in range(self.nu):
                out[f"bu_{i}_{k}"] = ParamInfo(
                    float(self.Bu[i, k]), "K/W·step",
                    f"influence of input {k} on output {i} per step",
                )
            for m in range(self.nd):
                out[f"bd_{i}_{m}"] = ParamInfo(
                    float(self.Bd[i, m]), "-",
                    f"influence of disturbance {m} on output {i} per step",
                )
            out[f"c_{i}"] = ParamInfo(float(self.c[i]), "K/step", f"bias of output {i}")
        return out

    # ------------------------------------------------------------- simulation
    def simulate(
        self, x0: np.ndarray, u: np.ndarray, d: np.ndarray, t: np.ndarray
    ) -> np.ndarray:
        """Recursion on the uniform grid ``t`` from state ``x0`` at ``t[0]``."""
        t = np.asarray(t, dtype=np.float64).ravel()
        u = np.atleast_2d(np.asarray(u, dtype=np.float64))
        d = np.atleast_2d(np.asarray(d, dtype=np.float64))
        if u.shape[0] != t.size:
            u = u.T
        if d.shape[0] != t.size:
            d = d.T
        if u.shape[1] != self.nu or d.shape[1] != self.nd:
            raise IdentError(
                f"expected u with {self.nu} column(s) and d with {self.nd}, got "
                f"{u.shape[1]} and {d.shape[1]}"
            )
        if t.size < 2:
            raise IdentError("t must have at least two grid points")
        dt = float(t[1] - t[0])
        if not np.isclose(dt, self.dt, rtol=1e-6):
            raise IdentError(
                f"ARX model identified at dt={self.dt:g}s but simulated at {dt:g}s "
                "— re-identify at the new timestep"
            )
        x = np.zeros((t.size, self.nz))
        x[0] = np.asarray(x0, dtype=np.float64)
        for k in range(t.size - 1):
            x[k + 1] = (
                self.A @ x[k] + self.Bu @ u[k] + self.Bd @ d[k] + self.c
            )
        return x


def _regression(chunks: list) -> tuple[np.ndarray, np.ndarray, float]:
    """Stack one-step regressors ``[x_k  u_k  d_k  1]`` and targets ``x_{k+1}``."""
    rows: list[np.ndarray] = []
    targets: list[np.ndarray] = []
    dt = float(chunks[0].dt)
    for c in chunks:
        if not np.isclose(c.dt, dt, rtol=1e-9):
            raise IdentError("ARX needs one common timestep across all windows")
        y, u, d = c.y_matrix(), c.u_matrix(), c.d_matrix()
        w = np.hstack([y[:-1], u[:-1], d[:-1], np.ones((c.n - 1, 1))])
        ok = np.isfinite(w).all(axis=1) & np.isfinite(y[1:]).all(axis=1)
        rows.append(w[ok])
        targets.append(y[1:][ok])
    X = np.vstack(rows)
    T = np.vstack(targets)
    if X.size == 0:
        raise IdentError("no complete sample to regress on (all NaN?)")
    return X, T, dt


def identify_arx(
    chunks: list, settings, progress: Progress | None = None, cancel: Cancel | None = None
) -> IdentificationResult:
    """Fit the first-order state-space model by ordinary least squares."""
    selected = select_chunks(chunks, settings)
    if not selected:
        raise IdentError("no chunk to identify on")
    if cancel and cancel():
        raise IdentError("cancelled before start")
    if progress:
        progress(0.2, "building one-step regression…")
    first = selected[0]
    for c in selected[1:]:
        if (c.outputs, c.inputs, c.disturbs) != (first.outputs, first.inputs, first.disturbs):
            raise IdentError(
                "all windows must expose the same signals with the same roles "
                f"(window {c.index} differs from window {first.index})"
            )
    nz, nu, nd = len(first.outputs), len(first.inputs), len(first.disturbs)
    X, T, dt = _regression(selected)
    if progress:
        progress(0.6, f"solving least squares ({X.shape[0]} samples)…")
    coef, *_ = np.linalg.lstsq(X, T, rcond=None)  # (nz+nu+nd+1, nz)
    A, Bu, Bd, c = coef[:nz].T, coef[nz : nz + nu].T, coef[nz + nu : nz + nu + nd].T, coef[-1]
    structure = {
        "nz": nz, "nu": nu, "nd": nd, "dt": dt,
        "A": A.tolist(), "Bu": Bu.tolist(), "Bd": Bd.tolist(), "c": c.tolist(),
        # channel names: the model's contract with the data (playback binds
        # by name before falling back to roles); ARXModel ignores them
        "outputs": list(first.outputs),
        "inputs": list(first.inputs),
        "disturbs": list(first.disturbs),
    }
    model = ARXModel(structure)
    sims = {
        ch.index: model.simulate(ch.y_matrix()[0], ch.u_matrix(), ch.d_matrix(), ch.t)
        for ch in selected
    }
    result = IdentificationResult(
        method=arx_method_label,
        model=model,
        metrics=compute_metrics(selected, sims),
        sims=sims,
        params=model.params,
        structure=structure,
        fit_info={"n_samples": int(X.shape[0]), "solver": "numpy lstsq (closed form)"},
    )
    result.warnings.append(
        f"fitted on {len(selected)} window(s), {X.shape[0]} one-step samples"
    )
    result.warnings.append(
        "black-box fit: one-step-ahead criterion, simulated overlay may drift "
        "over long horizons; parameters have no physical meaning"
    )
    if progress:
        progress(1.0, "least squares done")
    return result


def rebuild_arx(structure: dict, values: dict) -> ARXModel:
    """Rebuild from a persisted structure (matrices are the parameters)."""
    return ARXModel(structure)
