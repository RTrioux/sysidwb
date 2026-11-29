"""Method registry: setting name -> identify/rebuild callables.

Registering a method requires:

- ``name``: the dropdown value (e.g. ``"greybox-rc-output-error"``),
- ``identify(chunks, settings, progress, cancel) -> IdentificationResult``,
- ``rebuild(structure, values) -> Model`` for session reload.

Planned methods (``arx``, ``state-space``, ``transfer-function``) will plug
in here with the same interface.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from sysidwb.core.runlog import record_run
from sysidwb.identify.base import IdentificationResult, Model
from sysidwb.identify.settings import IdentifySettings, settings_to_dict

Progress = Callable[[float, str], None]
Cancel = Callable[[], bool]

__all__ = ["MethodSpec", "register_method", "get_method", "available_methods", "run_identification"]


class UnknownMethodError(Exception):
    """Raised when settings reference an unregistered method."""


@dataclass(frozen=True)
class MethodSpec:
    """One registered identification method."""

    name: str
    description: str
    identify: Callable[..., IdentificationResult]
    rebuild: Callable[[dict, dict], Model]


_REGISTRY: dict[str, MethodSpec] = {}


def register_method(spec: MethodSpec) -> None:
    """Add a method to the registry (name must be unique)."""
    if spec.name in _REGISTRY:
        raise ValueError(f"method already registered: {spec.name}")
    _REGISTRY[spec.name] = spec


def get_method(name: str) -> MethodSpec:
    """Return the registered spec for ``name``."""
    if name not in _REGISTRY:
        raise UnknownMethodError(
            f"unknown identification method '{name}' (available: {', '.join(_REGISTRY)})"
        )
    return _REGISTRY[name]


def available_methods() -> list[MethodSpec]:
    """All registered methods (for the settings dropdown)."""
    return list(_REGISTRY.values())


def run_identification(
    chunks: list,
    settings: IdentifySettings,
    progress: Progress | None = None,
    cancel: Cancel | None = None,
) -> IdentificationResult:
    """Dispatch to the selected method, time the run and log it (JSONL)."""
    spec = get_method(settings.method)
    start = time.perf_counter()
    result = spec.identify(chunks, settings, progress, cancel)
    result.elapsed_s = time.perf_counter() - start
    record = {
        "method": settings.method,
        "settings": settings_to_dict(settings),
        "params": {k: p.value for k, p in result.params.items()},
        "param_meta": {
            k: {"unit": p.unit, "description": p.description} for k, p in result.params.items()
        },
        "metrics": {
            "per_window": [m.row for m in result.metrics.per_window],
            "per_output": [m.row for m in result.metrics.per_output],
        },
        "n_chunks": len(chunks),
        "warnings": result.warnings,
        "elapsed_s": result.elapsed_s,
    }
    result.log_path = str(record_run(record))
    return result


# ----------------------------------------------------------------- default
def _register_default() -> None:
    """Register the built-in methods (grey-box RC + black-box ARX)."""
    from sysidwb.identify.arx import identify_arx, rebuild_arx
    from sysidwb.identify.greybox_fit import identify_greybox_rc, rebuild_greybox

    register_method(
        MethodSpec(
            name="greybox-rc-output-error",
            description="physical RC network (1R1C per zone), output-error fit",
            identify=identify_greybox_rc,
            rebuild=rebuild_greybox,
        )
    )
    register_method(
        MethodSpec(
            name="arx",
            description="black-box linear state-space, one-step least squares "
            "(no wiring needed)",
            identify=identify_arx,
            rebuild=rebuild_arx,
        )
    )


_register_default()
