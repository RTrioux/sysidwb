"""Identification settings (method + per-method options + window selection)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

__all__ = ["GreyBoxSettings", "IdentifySettings", "settings_to_dict", "settings_from_dict"]


@dataclass
class GreyBoxSettings:
    """Options of the ``greybox-rc-output-error`` method.

    ``priors``: parameter name -> ``(mu, sigma)``; adds ``(theta - mu) / sigma``
    to the residuals (regularisation towards physical knowledge).
    ``fixed``: parameter name -> value; excluded from the optimization.
    ``fix_input_gains``: fix ``eta_inputK = 1`` for inputs mapped to a single
    zone (resistive heaters — all electrical power becomes heat there); this
    is physically sound and breaks the C/U/eta scale degeneracy of RC models
    fitted on temperature data alone.  Inputs heating *several* zones keep
    free gains: their split between zones is unknown and must be fitted.
    """

    n_starts: int = 3
    solver: str = "trf"  # scipy least_squares method: trf | dogbox | lm
    max_nfev: int = 200
    fix_input_gains: bool = True
    priors: dict[str, tuple[float, float]] = field(default_factory=dict)
    fixed: dict[str, float] = field(default_factory=dict)


@dataclass
class IdentifySettings:
    """Method-agnostic identification settings (the method dropdown)."""

    method: str = "greybox-rc-output-error"
    windows: list[int] | None = None  # window indices to identify on; None = all
    seed: int = 42
    greybox: GreyBoxSettings = field(default_factory=GreyBoxSettings)


def settings_to_dict(settings: IdentifySettings) -> dict:
    """Serializable form of identification settings (for sessions/logging)."""
    data = asdict(settings)
    data["greybox"]["priors"] = {k: list(v) for k, v in settings.greybox.priors.items()}
    return data


def settings_from_dict(data: dict) -> IdentifySettings:
    """Rebuild settings from :func:`settings_to_dict` output."""
    data = dict(data or {})
    gb = dict(data.get("greybox") or {})
    priors = {k: tuple(v) for k, v in (gb.get("priors") or {}).items()}
    fixed = dict(gb.get("fixed") or {})
    windows = data.get("windows")
    return IdentifySettings(
        method=data.get("method", "greybox-rc-output-error"),
        windows=windows if isinstance(windows, list) else None,
        seed=int(data.get("seed", 42)),
        greybox=GreyBoxSettings(
            n_starts=int(gb.get("n_starts", 3)),
            solver=str(gb.get("solver", "trf")),
            max_nfev=int(gb.get("max_nfev", 200)),
            fix_input_gains=bool(gb.get("fix_input_gains", True)),
            priors=priors,
            fixed=fixed,
        ),
    )
