"""Grey-box RC network model (1R1C per output zone), simulated exactly.

Structure (one zone per *output* signal):

    C_i dT_i/dt = sum_j H_ij (T_j - T_i) + U_i (T_out - T_i)
                 + sum_{k in inputs feeding i} eta_kz P_k

with ``P_k`` the input power, ``eta_kz`` the effective-gain of the edge
(input k -> zone z, see :mod:`rc_structure`) and ``T_out`` the disturbance
``d[:, outdoor_index]`` (extra disturbances are ignored).
Without a disturbance (``nd == 0``) the ``U_i (T_out - T_i)`` term is dropped:
zones are modelled as *adiabatic* to the outdoor.
The state is the vector of zone temperatures; outputs are the states.

Because the system is linear and u/d are held constant between grid points,
each fit evaluates an *exact* discrete-time equivalent:

    x[k+1] = F x[k] + G w[k],   expm([[A·dt, B·dt], [0, 0]]) = [[F, G], [0, I]]

so one simulation is a cheap discrete recursion (``scipy.signal.dlsim``).
"""

from __future__ import annotations

import numpy as np
from scipy.linalg import expm
from scipy.signal import StateSpace, dlsim

from sysidwb.identify.rc_structure import IdentError, RCStructure, param_spec

__all__ = ["RCStructure", "param_spec", "IdentError", "RCModel"]  # re-export structure


class RCModel:
    """A concrete RC-network model with fixed parameter values."""

    def __init__(self, structure: RCStructure, values: dict[str, float]) -> None:
        self.structure = structure
        self._values = {spec.name: float(values[spec.name]) for spec in param_spec(structure)}
        self._dt_cache: tuple[float, tuple] | None = None

    # ------------------------------------------------------------- parameters
    @property
    def values(self) -> dict[str, float]:
        """Raw parameter values by name."""
        return dict(self._values)

    @property
    def params(self) -> dict:
        """Parameter infos with physical units and descriptions."""
        from sysidwb.identify.base import ParamInfo

        return {
            spec.name: ParamInfo(self._values[spec.name], spec.unit, spec.description)
            for spec in param_spec(self.structure)
        }

    @classmethod
    def from_values(cls, structure: RCStructure, values: dict[str, float]) -> RCModel:
        """Build a model from plain values (session reload).

        Migrates legacy parameter names: ``eta_input{k}`` (single-zone
        wiring, pre-matrix sessions) becomes ``eta_input{k}_zone{z}``.
        """
        vals = dict(values)
        for k, zones in enumerate(structure.input_zones):
            legacy = f"eta_input{k}"
            new = f"eta_input{k}_zone{zones[0]}"
            if legacy in vals and new not in vals:
                vals[new] = vals.pop(legacy)
        return cls(structure, vals)

    # ------------------------------------------------------------- dynamics
    def _continuous(self) -> tuple[np.ndarray, np.ndarray]:
        """State-space ``(A, B)`` with state = zone temperatures.

        With ``nd == 0`` the zones are adiabatic: no ``U`` conductance, the
        outdoor column of ``B`` is absent (``B`` is ``nz x nu``).
        """
        st = self.structure
        nz = st.nz
        C = np.array([self._values[f"C_zone{i}"] for i in range(nz)])
        A = np.zeros((nz, nz))
        for i in range(nz):
            conduct = 0.0
            for j in range(nz):
                if i == j:
                    continue
                h = self._values[f"H_zone{min(i, j)}_zone{max(i, j)}"]
                A[i, j] = h / C[i]
                conduct += h
            if st.nd:
                conduct += self._values[f"U_zone{i}"]
            A[i, i] = -conduct / C[i]
        B = np.zeros((nz, st.nd + st.nu))
        if st.nd:
            for i in range(nz):
                B[i, st.outdoor_index] = self._values[f"U_zone{i}"] / C[i]
        for k, zones in enumerate(st.input_zones):
            for z in zones:
                B[z, st.nd + k] = self._values[f"eta_input{k}_zone{z}"] / C[z]
        return A, B

    def _discrete(self, dt: float) -> tuple[np.ndarray, np.ndarray]:
        """Exact ZOH discretization ``(F, G)`` at step ``dt``.

        Computed as the block matrix exponential ``expm([[A·dt, B·dt], [0, 0]])``
        instead of ``A⁻¹ (F - I) B``: exact and well-conditioned even for
        singular ``A`` (adiabatic 1-zone model, where ``A = 0``) or tiny
        time steps, with no ``expm − I`` cancellation.
        """
        if self._dt_cache and self._dt_cache[0] == dt:
            return self._dt_cache[1]
        A, B = self._continuous()
        nz, m = A.shape[0], B.shape[1]
        M = np.zeros((nz + m, nz + m))
        M[:nz, :nz] = A * dt
        M[:nz, nz:] = B * dt
        EM = expm(M)
        F, G = EM[:nz, :nz], EM[:nz, nz:]
        self._dt_cache = (dt, (F, G))
        return F, G

    def simulate(
        self, x0: np.ndarray, u: np.ndarray, d: np.ndarray, t: np.ndarray
    ) -> np.ndarray:
        """Simulate on the uniform grid ``t``; returns ``(n, nz)`` outputs.

        ``u``/``d`` are held constant between grid points (ZOH), matching the
        pre-processing; ``x0`` is the state at ``t[0]`` (measured values).
        """
        st = self.structure
        t = np.asarray(t, dtype=np.float64).ravel()
        u = np.atleast_2d(np.asarray(u, dtype=np.float64))
        d = np.atleast_2d(np.asarray(d, dtype=np.float64))
        if u.shape[0] != t.size:
            u = u.T
        if d.shape[0] != t.size:
            d = d.T
        if u.shape[1] != st.nu or d.shape[1] != st.nd:
            raise IdentError(
                f"expected u with {st.nu} column(s) and d with {st.nd}, got "
                f"{u.shape[1]} and {d.shape[1]}"
            )
        if t.size < 2:
            raise IdentError("t must have at least two grid points")
        dt = float(t[1] - t[0])
        if not np.allclose(np.diff(t), dt, rtol=1e-6, atol=1e-3):
            raise IdentError("t must be a uniform grid (use preprocessed chunks)")
        w = np.hstack([d, u])
        if not np.isfinite(w).all() or not np.isfinite(x0).all():
            raise IdentError("NaN in simulation inputs — check NaN policy / window bounds")
        F, G = self._discrete(dt)
        sys = StateSpace(F, G, np.eye(st.nz), np.zeros((st.nz, w.shape[1])), dt=dt)
        out = dlsim(sys, w, x0=np.asarray(x0, dtype=np.float64))
        return np.asarray(out[1])  # (t_out, y_out[, x_out]) depending on scipy version
