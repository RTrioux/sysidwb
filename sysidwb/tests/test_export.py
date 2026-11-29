"""Tests for the identified-model export (JSON payload + Python loader)."""

from __future__ import annotations

import json

import numpy as np

from sysidwb.core.session import ModelRecord
from sysidwb.core.windows import TimeWindow
from sysidwb.identify.export import export_model_json, export_model_python, model_payload
from sysidwb.identify.settings import IdentifySettings
from sysidwb.preprocess.settings import PreprocessSettings


def _record() -> ModelRecord:
    """An identified adiabatic 1-zone model, as the run controller builds it."""
    return ModelRecord(
        method="greybox-rc-output-error",
        structure={
            "nz": 1, "nu": 1, "nd": 0,
            "input_zones": [0], "outdoor_index": -1,
        },
        params={"C_zone0": 5.0e6, "eta_input0": 1.0},
        param_meta={
            "C_zone0": {"unit": "J/K", "description": "capacitance of zone 0"},
            "eta_input0": {"unit": "-", "description": "effective power fraction of input 0"},
        },
    )


def _payload() -> dict:
    return model_payload(
        _record(),
        IdentifySettings(),
        PreprocessSettings(),
        [TimeWindow(1_700_000_000.0, 1_700_003_600.0)],
        source="flat_2024.csv",
    )


def test_payload_is_self_describing():
    payload = _payload()
    assert payload["format"] == "sysidwb-model"
    assert payload["method"] == "greybox-rc-output-error"
    assert payload["params"]["C_zone0"] == {
        "value": 5.0e6, "unit": "J/K", "description": "capacitance of zone 0",
    }
    assert payload["windows"][0]["duration_s"] == 3600.0
    assert payload["preprocess"]["resampling"] == "zero-order hold"
    assert payload["source"] == "flat_2024.csv"
    # fully JSON-serializable
    json.loads(json.dumps(payload))


def test_export_model_json_roundtrip(tmp_path):
    path = export_model_json(tmp_path / "model.json", _payload())
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["structure"]["nd"] == 0
    assert data["identification"]["method"] == "greybox-rc-output-error"


def test_python_loader_rebuilds_a_simulating_model(tmp_path):
    """The generated script is valid Python and rebuilds a working model."""
    path = export_model_python(tmp_path / "model.py", _payload())
    text = path.read_text(encoding="utf-8")
    namespace: dict = {}
    exec(compile(text, str(path), "exec"), namespace)  # noqa: S102 - test artifact

    model = namespace["load_model"]()
    t = np.arange(10.0) * 300.0
    u = np.zeros((t.size, 1))
    d = np.empty((t.size, 0))  # nd = 0: no disturbance column
    y = model.simulate(np.array([19.0]), u, d, t)
    assert y.shape == (t.size, 1)
    # A = 0 (adiabatic): no heater, no losses -> temperature stays at x0
    assert np.allclose(y, 19.0)
