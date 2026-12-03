"""Export an identified model as a self-describing JSON payload.

The JSON payload is the recommended interchange format: it embeds the model
structure, every parameter with unit and description, the identification
and pre-processing settings, and the windows used — everything needed to
rebuild and re-simulate the model headless via the method registry.

For a numpy-only standalone script (no sysidwb import, embedded training
data, comparison ``main()``) see :mod:`sysidwb.identify.export_py`.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from sysidwb.core.session import ModelRecord
from sysidwb.core.windows import TimeWindow
from sysidwb.identify.settings import IdentifySettings, settings_to_dict
from sysidwb.preprocess.settings import PreprocessSettings

__all__ = ["model_payload", "export_model_json", "load_model_json"]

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


def load_model_json(path: str | Path) -> ModelRecord:
    """Read an exported model JSON back into a :class:`ModelRecord`.

    The inverse of :func:`export_model_json` + :func:`model_payload`:
    validates the format/version, then extracts method, structure and
    parameters (with units/descriptions).  The record is ready for
    ``get_method(...).rebuild`` — see :func:`sysidwb.gui.model_io.import_dialog`.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != _FORMAT:
        raise ValueError(
            f"not a '{_FORMAT}' file — use File → Export identified model to create one"
        )
    version = int(data.get("version", 0))
    if version > _VERSION:
        raise ValueError(f"model file version {version} is newer than supported ({_VERSION})")
    params = data.get("params") or {}
    if not params:
        raise ValueError("model file contains no parameters")
    if not data.get("method") or not data.get("structure"):
        raise ValueError("model file is missing method or structure")
    return ModelRecord(
        method=str(data["method"]),
        structure=dict(data["structure"]),
        params={name: float(p["value"]) for name, p in params.items()},
        param_meta={
            name: {"unit": p.get("unit", ""), "description": p.get("description", "")}
            for name, p in params.items()
        },
    )


