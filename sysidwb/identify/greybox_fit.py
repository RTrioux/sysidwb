"""``greybox-rc-output-error``: assemble structure, fit, simulate, report."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from sysidwb.identify.base import IdentificationResult, select_chunks
from sysidwb.identify.greybox_rc import RCModel, RCStructure, param_spec
from sysidwb.identify.metrics import compute_metrics
from sysidwb.identify.output_error import fit_output_error
from sysidwb.identify.rc_structure import IdentError
from sysidwb.identify.settings import IdentifySettings

Progress = Callable[[float, str], None]
Cancel = Callable[[], bool]

__all__ = ["identify_greybox_rc", "structure_from_chunks", "rebuild_greybox"]


def structure_from_chunks(chunks: list) -> RCStructure:
    """Infer the RC structure (zones/inputs/disturbances) from chunks.

    Disturbances are optional: with none assigned the zones are *adiabatic*
    (no envelope-to-outdoor term) — useful to test how far a heater-only
    model explains the data, at the cost of ignoring real heat losses.
    Input wiring comes from the chunks (explicit user map, or the
    positional default resolved at build time).
    """
    if not chunks:
        raise IdentError("no chunk to identify on")
    first = chunks[0]
    for c in chunks[1:]:
        if (c.outputs, c.inputs, c.disturbs, c.input_zones) != (
            first.outputs, first.inputs, first.disturbs, first.input_zones
        ):
            raise IdentError(
                "all windows must expose the same signals with the same roles "
                f"(window {c.index} differs from window {first.index})"
            )
    if not first.inputs and not first.disturbs:
        raise IdentError(
            "assign at least one input (u) or one disturbance (d) series"
        )
    return RCStructure(
        nz=len(first.outputs), nu=len(first.inputs), nd=len(first.disturbs),
        input_zones=tuple(first.input_zones or ()),
        outdoor_index=0,
    )


def structure_dict(structure: RCStructure, first) -> dict:
    """Serializable structure **with channel names** — the model's contract.

    ``outputs`` / ``inputs`` / ``disturbs`` record which series fed each
    port; playback (replay, F6, model import) binds by these names before
    falling back to roles.  :meth:`RCStructure.from_dict` ignores them.
    """
    return structure.to_dict() | {
        "outputs": list(first.outputs),
        "inputs": list(first.inputs),
        "disturbs": list(first.disturbs),
    }


def rebuild_greybox(structure: dict, values: dict[str, float]) -> RCModel:
    """Rebuild a fitted RC model from persisted structure + values."""
    return RCModel.from_values(RCStructure.from_dict(structure), values)


def identify_greybox_rc(
    chunks: list, settings: IdentifySettings, progress: Progress | None = None,
    cancel: Cancel | None = None,
) -> IdentificationResult:
    """Fit the RC network on the selected windows by output-error minimization."""
    selected = select_chunks(chunks, settings)
    structure = structure_from_chunks(selected)
    specs_all = param_spec(structure)
    fixed = {
        k: float(v)
        for k, v in settings.greybox.fixed.items()
        if k in {s.name for s in specs_all}
    }
    if settings.greybox.fix_input_gains:
        # η=1 is physical for a resistive heater mapped to ONE zone; an input
        # heating several zones has an unknown split -> gains stay free.
        fixed.update(
            {f"eta_input{k}_zone{z}": 1.0
             for k, zones in enumerate(structure.input_zones)
             if len(zones) == 1
             for z in zones}
        )
    free = [s for s in specs_all if s.name not in fixed]

    def sim_factory(theta: dict) -> RCModel:
        return RCModel(structure, {**theta, **fixed})

    def residuals(theta: np.ndarray) -> np.ndarray:
        model = sim_factory(dict(zip([s.name for s in free], theta, strict=True)))
        parts = []
        for c in selected:
            y0 = c.y_matrix()[0]
            if not np.isfinite(y0).all():
                raise IdentError(
                    f"window {c.index}: output has NaN at window start — "
                    "set NaN policy to 'trim leading' or move the window"
                )
            sim = model.simulate(y0, c.u_matrix(), c.d_matrix(), c.t)
            parts.append((sim - c.y_matrix()).ravel())
        return np.concatenate(parts)

    theta, info = fit_output_error(
        residuals, free, settings.greybox, settings.seed, progress, cancel
    )
    values = {**fixed, **dict(zip([s.name for s in free], theta, strict=True))}
    model = sim_factory(values)

    sims: dict[int, np.ndarray] = {}
    for c in selected:
        sims[c.index] = model.simulate(c.y_matrix()[0], c.u_matrix(), c.d_matrix(), c.t)

    result = IdentificationResult(
        method="greybox-rc-output-error",
        model=model,
        metrics=compute_metrics(selected, sims),
        sims=sims,
        params=model.params,
        structure=structure_dict(structure, selected[0]),
        fit_info=info,
    )
    n_used = len(selected)
    result.warnings.append(f"fitted on {n_used} window(s), {len(free)} free parameter(s)")
    wiring = ", ".join(
        f"input {k} -> {'+'.join(f'zone {z}' for z in zones) or '—'}"
        for k, zones in enumerate(structure.input_zones)
    )
    result.warnings.append(f"wiring: {wiring}")
    if structure.nd == 0:
        result.warnings.append(
            "no disturbance assigned — zones are fitted as adiabatic "
            "(envelope heat losses are ignored)"
        )
    return result
