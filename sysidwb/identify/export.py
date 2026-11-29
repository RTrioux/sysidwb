"""Export an identified model: self-describing JSON + standalone Python loader.

The JSON payload is the recommended interchange format: it embeds the model
structure, every parameter with unit and description, the identification
and pre-processing settings, and the windows used — everything needed to
rebuild and re-simulate the model headless via the method registry.

The Python loader embeds the same payload and calls the registry, so the
exported model can be used directly from a script (controller, MPC,
simulation) without the GUI:

    python model.py            # prints the parameters
    from model import load_model
    y = load_model().simulate(x0, u, d, t)
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from sysidwb.core.session import ModelRecord
from sysidwb.core.windows import TimeWindow
from sysidwb.identify.settings import IdentifySettings, settings_to_dict
from sysidwb.preprocess.settings import PreprocessSettings

__all__ = ["model_payload", "export_model_json", "export_model_python"]

_FORMAT = "sysidwb-model"
_VERSION = 1


def model_payload(
    record: ModelRecord,
    settings: IdentifySettings,
    pre: PreprocessSettings,
    windows: list[TimeWindow],
    source: str = "",
) -> dict:
    """Assemble the serializable description of one identified model."""
    params = {
        name: {
            "value": float(value),
            "unit": (record.param_meta.get(name) or {}).get("unit", ""),
            "description": (record.param_meta.get(name) or {}).get("description", ""),
        }
        for name, value in record.params.items()
    }
    return {
        "format": _FORMAT,
        "version": _VERSION,
        "exported_at": dt.datetime.now(dt.UTC).isoformat(),
        "method": record.method,
        "structure": record.structure,
        "params": params,
        "identification": settings_to_dict(settings),
        "preprocess": {
            "timestep_s": pre.timestep_s,
            "resampling": "zero-order hold",
            "nan_policy": pre.nan_policy.value,
            "timezone": pre.timezone,
        },
        "windows": [
            {"start": w.start, "end": w.end, "duration_s": w.end - w.start}
            for w in windows
        ],
        "source": source,
    }


def export_model_json(path: str | Path, payload: dict) -> Path:
    """Write the model payload as JSON; returns the written path."""
    path = Path(path)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def export_model_python(path: str | Path, payload: dict) -> Path:
    """Write a standalone Python script that rebuilds the model.

    The script embeds the payload as a Python literal and uses the method
    registry, so it works for any registered identification method, GUI
    not required.  (``repr`` rather than ``json.dumps``: JSON's
    ``null``/``true`` are not valid Python literals.)
    """
    path = Path(path)
    body = repr(payload)
    script = f'''"""Model identified with SysID Workbench.

Rebuilt from the embedded payload via the method registry — no GUI needed.
Requires the ``sysidwb`` package importable (repo root on PYTHONPATH).

Usage:
    model = load_model()                     # -> callable Model object
    y = model.simulate(x0, u, d, t)          # x0: (nz,), u: (n, nu),
                                             # d: (n, nd), t: uniform grid
"""

from __future__ import annotations

PAYLOAD = {body}


def load_model():
    """Rebuild the identified model (callable: ``simulate(x0, u, d, t)``)."""
    from sysidwb.identify.registry import get_method

    values = {{name: p["value"] for name, p in PAYLOAD["params"].items()}}
    spec = get_method(PAYLOAD["method"])
    return spec.rebuild(PAYLOAD["structure"], values)


if __name__ == "__main__":
    model = load_model()
    for name, info in model.params.items():
        unit = f" {{info.unit}}" if info.unit else ""
        print(f"{{name}} = {{info.value:.6g}}{{unit}}")
'''
    path.write_text(script, encoding="utf-8")
    return path
