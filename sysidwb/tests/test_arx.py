"""Tests for the black-box ARX method: recovery, determinism, pipeline."""

from __future__ import annotations

import numpy as np
import pytest

from sysidwb.core.series import Role, TimeSeries
from sysidwb.core.windows import TimeWindow
from sysidwb.identify.arx import ARXModel, arx_method_label, identify_arx, rebuild_arx
from sysidwb.identify.rc_structure import IdentError
from sysidwb.identify.registry import available_methods, get_method, run_identification
from sysidwb.identify.settings import IdentifySettings
from sysidwb.pipeline import run_pipeline
from sysidwb.preprocess.chunk import build_chunks
from sysidwb.preprocess.settings import PreprocessSettings
from sysidwb.tests.conftest import EPOCH

A_TRUE = [[0.95, 0.02], [0.0, 0.90]]
BU_TRUE = [[0.05, 0.0], [0.0, 0.03]]
BD_TRUE = [[0.02], [0.01]]
C_TRUE = [0.05, -0.02]


def _arx_data(n: int = 300, dt: float = 300.0, noise: float = 0.0, seed: int = 3):
    """Simulate the known first-order system on a uniform grid."""
    rng = np.random.default_rng(seed)
    t = EPOCH + dt * np.arange(n)
    hours = (t - EPOCH) % 86400 / 3600.0
    u = np.column_stack([
        np.where((hours >= 6) & (hours < 10), 900.0, 0.0),
        np.where((hours >= 17) & (hours < 22), 700.0, 0.0),
    ])
    d = (6 + 5 * np.sin(2 * np.pi * t / 86400.0)).reshape(-1, 1)
    A, Bu, Bd, c = (np.array(x) for x in (A_TRUE, BU_TRUE, BD_TRUE, C_TRUE))
    x = np.zeros((n, 2))
    x[0] = [19.0, 18.0]
    for k in range(n - 1):
        x[k + 1] = A @ x[k] + Bu @ u[k] + Bd @ d[k] + c
    x = x + (rng.normal(0, noise, x.shape) if noise else 0.0)
    return t, x, u, d


def _arx_chunks(noise: float = 0.0):
    t, x, u, d = _arx_data(noise=noise)
    series = [
        TimeSeries("temp_a", t, x[:, 0], "°C", Role.OUTPUT),
        TimeSeries("temp_b", t, x[:, 1], "°C", Role.OUTPUT),
        TimeSeries("heat_a", t, u[:, 0], "W", Role.INPUT),
        TimeSeries("heat_b", t, u[:, 1], "W", Role.INPUT),
        TimeSeries("outdoor", t, d[:, 0], "°C", Role.DISTURBANCE),
    ]
    return build_chunks(
        series, [TimeWindow(t[0], t[-1])], PreprocessSettings(timestep_s=300.0)
    ).chunks


def test_arx_recovers_known_system():
    """Closed-form least squares recovers the exact matrices (no noise)."""
    chunks = _arx_chunks()
    result = identify_arx(chunks, IdentifySettings(method=arx_method_label))
    st = result.structure
    assert st["nz"] == 2 and st["nu"] == 2 and st["nd"] == 1 and st["dt"] == 300.0
    assert np.allclose(st["A"], A_TRUE, atol=1e-8)
    assert np.allclose(st["Bu"], BU_TRUE, atol=1e-8)
    assert np.allclose(st["Bd"], BD_TRUE, atol=1e-8)
    assert np.allclose(st["c"], C_TRUE, atol=1e-8)
    assert result.metrics.per_window and result.metrics.per_output
    assert result.sims and result.sims[chunks[0].index].shape == (chunks[0].n, 2)


def test_arx_robust_to_moderate_noise():
    """Small measurement noise only shifts the estimate slightly."""
    chunks = _arx_chunks(noise=0.02)
    result = identify_arx(chunks, IdentifySettings(method=arx_method_label))
    assert np.allclose(result.structure["A"], A_TRUE, atol=5e-3)
    assert np.allclose(result.structure["Bu"], BU_TRUE, atol=2e-3)


def test_arx_deterministic_and_registered():
    chunks = _arx_chunks(noise=0.01)
    s1 = identify_arx(chunks, IdentifySettings(method=arx_method_label))
    s2 = identify_arx(chunks, IdentifySettings(method=arx_method_label))
    assert s1.structure == s2.structure  # closed form: bit-identical
    names = {m.name for m in available_methods()}
    assert {"greybox-rc-output-error", arx_method_label} <= names
    assert get_method(arx_method_label).identify is identify_arx


def test_arx_dt_mismatch_rejected():
    """ARX matrices depend on the timestep; simulate must reject another dt."""
    model = rebuild_arx(identify_arx(_arx_chunks(), IdentifySettings()).structure, {})
    t = np.arange(50.0) * 600.0  # different dt
    with pytest.raises(IdentError):
        model.simulate(np.array([19.0, 18.0]), np.zeros((50, 2)), np.zeros((50, 1)), t)


def test_arx_model_params_flat():
    model = ARXModel(
        {"nz": 1, "nu": 1, "nd": 0, "dt": 300.0,
         "A": [[0.9]], "Bu": [[0.1]], "Bd": np.zeros((1, 0)), "c": [0.05]}
    )
    params = model.params
    assert set(params) == {"a_0_0", "bu_0_0", "c_0"}
    assert params["a_0_0"].value == pytest.approx(0.9)


def test_run_pipeline_with_arx():
    """Full pipeline: chunks -> ARX fit -> metrics/sims for the overlay."""
    t, x, u, d = _arx_data(n=240)
    series = [
        TimeSeries("temp_a", t, x[:, 0], "°C", Role.OUTPUT),
        TimeSeries("temp_b", t, x[:, 1], "°C", Role.OUTPUT),
        TimeSeries("heat_a", t, u[:, 0], "W", Role.INPUT),
        TimeSeries("heat_b", t, u[:, 1], "W", Role.INPUT),
        TimeSeries("outdoor", t, d[:, 0], "°C", Role.DISTURBANCE),
    ]
    outcome = run_pipeline(
        series,
        [TimeWindow(t[0], t[-1])],
        PreprocessSettings(timestep_s=300.0),
        IdentifySettings(method=arx_method_label),
    )
    assert outcome.result is not None
    assert outcome.result.method == arx_method_label
    assert outcome.result.metrics.global_rmse < 1e-6  # noiseless data
    # the registry wrapper logs and times it like any other method
    logged = run_identification(outcome.chunks, IdentifySettings(method=arx_method_label))
    assert logged.elapsed_s >= 0.0 and logged.log_path
