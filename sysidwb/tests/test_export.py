"""Tests for the identified-model export (JSON payload + standalone Python)."""

from __future__ import annotations

import json

import numpy as np

from sysidwb.core.session import ModelRecord
from sysidwb.core.windows import TimeWindow
from sysidwb.identify.export import export_model_json, model_payload
from sysidwb.identify.settings import IdentifySettings
from sysidwb.preprocess.settings import PreprocessSettings


def _record() -> ModelRecord:
    """An identified adiabatic 1-zone model, as the run controller builds it."""
    return ModelRecord(
        method="greybox-rc-output-error",
        structure={
            "nz": 1, "nu": 1, "nd": 0,
            "input_zones": [[0]], "outdoor_index": -1,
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


def test_python_export_is_standalone(tmp_path):
    """The generated script needs only numpy: f(), simulate(), main() + data."""
    import csv

    from sysidwb.core.series import Role, TimeSeries
    from sysidwb.core.windows import TimeWindow
    from sysidwb.identify.export_py import export_model_python
    from sysidwb.identify.greybox_rc import RCModel, RCStructure
    from sysidwb.preprocess.chunk import build_chunks
    from sysidwb.preprocess.settings import PreprocessSettings
    from sysidwb.tests.conftest import EPOCH

    # an exact adiabatic 1-zone model + the data it generated
    model = RCModel(
        RCStructure(nz=1, nu=1, nd=0), {"C_zone0": 5.0e6, "eta_input0_zone0": 1.0}
    )
    dt, n = 300.0, 48
    t = EPOCH + dt * np.arange(n)
    power = np.where(np.arange(n) % 8 < 4, 1000.0, 0.0)
    temps = model.simulate(np.array([19.0]), power.reshape(-1, 1), np.empty((n, 0)), t)
    series = [
        TimeSeries("temp", t, temps[:, 0], "°C", Role.OUTPUT),
        TimeSeries("power", t, power, "W", Role.INPUT),
    ]
    chunks = build_chunks(
        series, [TimeWindow(t[0], t[-1])], PreprocessSettings(timestep_s=dt)
    ).chunks
    record = _record()
    payload = _payload()
    payload["method"] = record.method

    path = export_model_python(tmp_path / "model.py", payload, model, chunks=chunks)
    text = path.read_text(encoding="utf-8")
    assert "sysidwb" not in text  # zero dependency on this package
    assert "import numpy" in text

    namespace: dict = {}
    exec(compile(text, str(path), "exec"), namespace)  # noqa: S102 - test artifact
    # the model reproduces exactly on the embedded (rounded) data
    assert len(namespace["WINDOWS"]) == 1
    assert namespace["WINDOWS"][0]["outputs"] == ["temp"]
    out_csv = tmp_path / "cmp.csv"
    namespace["main"](str(out_csv))
    rows = list(csv.reader(out_csv.open()))
    assert rows[0] == ["window", "time", "output", "measured", "simulated", "error"]
    assert len(rows) == 1 + n  # one output over one window
    assert all(abs(float(r[-1])) < 1e-3 for r in rows[1:])  # errors ~ 0
    # f() is one exact step of the model
    y = model.simulate(
        np.array([19.0]), power.reshape(-1, 1), np.empty((n, 0)), t
    )
    assert np.allclose(
        namespace["f"](y[0], [power[0]], []), y[1], atol=1e-9
    )


def test_model_json_roundtrip(tmp_path):
    """Export → import: the ModelRecord survives a JSON round-trip."""

    from sysidwb.identify.export import export_model_json, load_model_json

    record = _record()
    path = export_model_json(tmp_path / "model.json", _payload())
    loaded = load_model_json(path)
    assert loaded.method == record.method
    assert loaded.structure == record.structure
    assert loaded.params == record.params
    assert loaded.param_meta["C_zone0"]["unit"] == "J/K"
    # the record rebuilds into a working model via the registry
    from sysidwb.identify.registry import get_method

    model = get_method(loaded.method).rebuild(loaded.structure, loaded.params)
    t = np.arange(10.0) * 300
    y = model.simulate(np.array([19.0]), np.zeros((10, 1)), np.empty((10, 0)), t)
    assert y.shape == (10, 1)


def test_load_model_json_rejects_bad_files(tmp_path):
    import json

    import pytest

    from sysidwb.identify.export import load_model_json

    # not a model file at all
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"hello": "world"}), encoding="utf-8")
    with pytest.raises(ValueError, match="sysidwb-model"):
        load_model_json(bad)
    # version from the future
    future = tmp_path / "future.json"
    future.write_text(
        json.dumps({"format": "sysidwb-model", "version": 99, "params": {"a": 1.0}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="newer"):
        load_model_json(future)
    # right format but empty / incomplete
    empty = tmp_path / "empty.json"
    empty.write_text(
        json.dumps({"format": "sysidwb-model", "version": 1, "params": {}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="no parameters"):
        load_model_json(empty)
