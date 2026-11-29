"""Grey-box RC network model (1R1C per output zone), simulated exactly.

Structure (one zone per *output* signal):

    C_i dT_i/dt = sum_j H_ij (T_j - T_i) + U_i (T_out - T_i) + sum_k eta_k P_k

with ``P_k`` the input power feeding ``zone(input_zones[k])`` and ``T_out``
the disturbance ``d[:, outdoor_index]`` (extra disturbances are ignored).
Without a disturbance (``nd == 0``) the ``U_i (T_out - T_i)`` term is dropped:
zones are modelled as *adiabatic* to the outdoor.
The state is the vector of zone temperatures; outputs are the states.

Because the system is linear and u/d are held constant between grid points,
each fit evaluates an *exact* discrete-time equivalent:

    x[k+1] = F x[k] + G w[k],   F = expm(A dt),  G = A^-1 (F - I) B

so one simulation is a cheap discrete recursion (``scipy.signal.dlsim``).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.linalg import expm
from scipy.signal import StateSpace, dlsim

from sysidwb.identify.base import ParamInfo, ParamSpec

__all__ = ["RCStructure", "param_spec", "RCModel", "IdentError"]


class IdentError(Exception):
    """Raised when identification inputs are inconsistent."""


@dataclass(frozen=True)
class RCStructure:
    """Dimensionality and wiring of the RC network.

    ``nd == 0`` is allowed: the zones are then *adiabatic* to the outdoor
    (no ``U`` parameter, no outdoor input) — a deliberate simplification
    for datasets without a measured ambient temperature.
    """

    nz: int  # zones = outputs
    nu: int  # inputs
    nd: int  # disturbances (0 = adiabatic zones, outdoor ignored)
    input_zones: tuple[int, ...] = ()  # input k -> zone index (default: k % nz)
    outdoor_index: int = 0

    def __post_init__(self) -> None:
        self.__dict__["input_zones"] = tuple(
            self.input_zones or [k % self.nz for k in range(self.nu)]
        )
        if len(self.input_zones) != self.nu:
            raise IdentError("input_zones must have one entry per input")
        if self.nz < 1:
            raise IdentError("need at least one output (zone)")
        if self.nd and not 0 <= self.outdoor_index < self.nd:
            raise IdentError("outdoor_index out of range")
        if not self.nd:
            self.__dict__["outdoor_index"] = -1

    def to_dict(self) -> dict:
        """Serializable structure (session/log)."""
        return {
            "nz": self.nz,
            "nu": self.nu,
            "nd": self.nd,
            "input_zones": list(self.input_zones),
            "outdoor_index": self.outdoor_index,
        }

    @staticmethod
    def from_dict(data: dict) -> RCStructure:
        """Rebuild from :meth:`to_dict` output."""
        return RCStructure(
            nz=int(data["nz"]),
            nu=int(data["nu"]),
            nd=int(data["nd"]),
            input_zones=tuple(data.get("input_zones") or ()),
            outdoor_index=int(data.get("outdoor_index", 0)),
        )


def _pfx(i: int) -> str:
    return f"zone{i}"


def param_spec(st: RCStructure) -> list[ParamSpec]:
    """Parameter list with physical units and fit bounds.

    - ``C_zonei``: effective thermal capacitance [J/K]
    - ``U_zonei``: conductance to outdoor (envelope + ventilation) [W/K]
      — only present when a disturbance is assigned (``nd > 0``)
    - ``H_zonei_zonej``: inter-zone conductance [W/K] (i < j)
    - ``eta_inputk``: effective fraction of input power heating its zone [-]
    """
    out: list[ParamSpec] = []
    for i in range(st.nz):
        out.append(
            ParamSpec(f"C_{_pfx(i)}", 1e4, 1e9, "J/K", f"capacitance of zone {i}", log=True)
        )
    if st.nd:
        for i in range(st.nz):
            out.append(
                ParamSpec(
                    f"U_{_pfx(i)}", 1e-3, 2e3, "W/K",
                    f"envelope+ventilation to outdoor, zone {i}",
                )
            )
    for i in range(st.nz):
        for j in range(i + 1, st.nz):
            out.append(ParamSpec(f"H_{_pfx(i)}_{_pfx(j)}", 1e-3, 2e3, "W/K", f"coupling {i}<->{j}"))
    for k in range(st.nu):
        out.append(
            ParamSpec(
                f"eta_input{k}", 0.01, 2.0, "-", f"effective power fraction of input {k}", log=False
            )
        )
    return out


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
    def params(self) -> dict[str, ParamInfo]:
        """Parameter infos with physical units and descriptions."""
        return {
            spec.name: ParamInfo(
                self._values[spec.name], spec.unit, spec.description
            )
            for spec in param_spec(self.structure)
        }

    @classmethod
    def from_values(cls, structure: RCStructure, values: dict[str, float]) -> RCModel:
        """Build a model from plain values (session reload)."""
        return cls(structure, values)

    # ------------------------------------------------------------- dynamics
    def _continuous(self) -> tuple[np.ndarray, np.ndarray]:
        """State-space ``(A, B)`` with state = zone temperatures.

        With ``nd == 0`` the zones are adiabatic: no ``U`` conductance, the
        outdoor column of ``B`` is absent (``B`` is ``nz x nu``).
        """
        st = self.structure
        nz = st.nz
        C = np.array([self._values[f"C_{_pfx(i)}"] for i in range(nz)])
        A = np.zeros((nz, nz))
        for i in range(nz):
            conduct = 0.0
            for j in range(nz):
                if i == j:
                    continue
                h = self._values[f"H_{_pfx(min(i, j))}_{_pfx(max(i, j))}"]
                A[i, j] = h / C[i]
                conduct += h
            if st.nd:
                conduct += self._values[f"U_{_pfx(i)}"]
            A[i, i] = -conduct / C[i]
        B = np.zeros((nz, st.nd + st.nu))
        if st.nd:
            for i in range(nz):
                B[i, st.outdoor_index] = self._values[f"U_{_pfx(i)}"] / C[i]
        for k, zone in enumerate(st.input_zones):
            B[zone, st.nd + k] = self._values[f"eta_input{k}"] / C[zone]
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
