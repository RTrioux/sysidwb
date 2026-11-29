"""RC network structure: zones, wiring of inputs to zones, parameter spec.

The wiring is a *matrix*: one input can heat several zones (e.g. a single
boiler feeding radiators in several rooms).  Each (input, zone) edge carries
its own effective-gain parameter ``eta_input{k}_zone{z}``.

Without an explicit wiring the default is positional: input ``k`` feeds
zone ``k % nz`` — the historical behaviour, kept so old sessions and
simple ordered datasets keep working unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass

from sysidwb.identify.base import ParamSpec

__all__ = ["IdentError", "RCStructure", "param_spec"]


class IdentError(Exception):
    """Raised when identification inputs are inconsistent."""


def _pfx(i: int) -> str:
    return f"zone{i}"


def _normalize(zones: object) -> tuple[int, ...]:
    """Legacy int or list of ints -> sorted tuple of ints."""
    if isinstance(zones, int):
        zones = (zones,)
    return tuple(sorted({int(z) for z in zones}))


@dataclass(frozen=True)
class RCStructure:
    """Dimensionality and wiring of the RC network.

    ``nd == 0`` is allowed: the zones are then *adiabatic* to the outdoor
    (no ``U`` parameter, no outdoor input) — a deliberate simplification
    for datasets without a measured ambient temperature.

    ``input_zones[k]`` lists the zone indices heated by input ``k``
    (legacy sessions store a single int per input; both load fine).
    """

    nz: int  # zones = outputs
    nu: int  # inputs
    nd: int  # disturbances (0 = adiabatic zones, outdoor ignored)
    input_zones: tuple[tuple[int, ...], ...] = ()  # input k -> zone indices
    outdoor_index: int = 0

    def __post_init__(self) -> None:
        if self.nz < 1:
            raise IdentError("need at least one output (zone)")
        zones = tuple(
            _normalize(z) for z in (self.input_zones or [(k % self.nz,) for k in range(self.nu)])
        )
        if len(zones) != self.nu:
            raise IdentError("input_zones must have one entry per input")
        for k, zs in enumerate(zones):
            if not zs or any(not 0 <= z < self.nz for z in zs):
                raise IdentError(f"input {k} maps to invalid zone(s) {zs}")
        self.__dict__["input_zones"] = zones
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
            "input_zones": [list(z) for z in self.input_zones],
            "outdoor_index": self.outdoor_index,
        }

    @staticmethod
    def from_dict(data: dict) -> RCStructure:
        """Rebuild from :meth:`to_dict` output (legacy ints supported)."""
        return RCStructure(
            nz=int(data["nz"]),
            nu=int(data["nu"]),
            nd=int(data["nd"]),
            input_zones=tuple(data.get("input_zones") or ()),
            outdoor_index=int(data.get("outdoor_index", 0)),
        )


def param_spec(st: RCStructure) -> list[ParamSpec]:
    """Parameter list with physical units and fit bounds.

    - ``C_zonei``: effective thermal capacitance [J/K]
    - ``U_zonei``: conductance to outdoor (envelope + ventilation) [W/K]
      — only present when a disturbance is assigned (``nd > 0``)
    - ``H_zonei_zonej``: inter-zone conductance [W/K] (i < j)
    - ``eta_inputk_zonez``: effective fraction of input ``k``'s power
      heating zone ``z`` [-] — one per wiring edge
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
            out.append(
                ParamSpec(f"H_{_pfx(i)}_{_pfx(j)}", 1e-3, 2e3, "W/K", f"coupling {i}<->{j}")
            )
    for k, zones in enumerate(st.input_zones):
        for z in zones:
            out.append(
                ParamSpec(
                    f"eta_input{k}_zone{z}", 0.01, 2.0, "-",
                    f"effective power fraction of input {k} into zone {z}",
                    log=False,
                )
            )
    return out
