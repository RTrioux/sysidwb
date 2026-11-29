"""Tests for the grey-box RC model: exact simulation + parameter recovery."""

import numpy as np
import pytest

from sysidwb.core.windows import TimeWindow
from sysidwb.identify.greybox_rc import IdentError, RCModel, RCStructure, param_spec
from sysidwb.identify.settings import GreyBoxSettings, IdentifySettings
from sysidwb.preprocess.chunk import build_chunks
from sysidwb.preprocess.settings import PreprocessSettings
from sysidwb.tests.conftest import true_params


def test_param_spec_covers_structure():
    spec = param_spec(RCStructure(nz=2, nu=1, nd=1))
    names = {s.name for s in spec}
    assert names == {"C_zone0", "C_zone1", "U_zone0", "U_zone1", "H_zone0_zone1", "eta_input0"}


def test_simulate_exact_discretization():
    """Discrete recursion must match a fine Euler integration of the ODE."""
    values = {"C_zone0": 1e6, "U_zone0": 10.0, "eta_input0": 1.0}
    model = RCModel(RCStructure(nz=1, nu=1, nd=1), values)
    dt = 300.0
    t = 1000.0 + dt * np.arange(50)
    u = np.zeros((t.size, 1))
    d = np.full((t.size, 1), 5.0)
    y = model.simulate(np.array([20.0]), u, d, t)
    # manual fine-grid Euler with same ZOH inputs
    x, steps = 20.0, 60
    for _ in range(t.size - 1):
        for _ in range(steps):
            x += (dt / steps) / 1e6 * (10.0 * (5.0 - x) + 0.0)
    assert y[-1, 0] == pytest.approx(x, abs=1e-3)


def test_simulate_rejects_bad_shapes():
    model = RCModel(RCStructure(nz=1, nu=1, nd=1),
                    {"C_zone0": 1e6, "U_zone0": 10.0, "eta_input0": 1.0})
    t = np.arange(10.0) * 300
    with pytest.raises(IdentError):
        model.simulate(np.array([1.0]), np.zeros((10, 2)), np.zeros((10, 1)), t)
    with pytest.raises(IdentError):
        model.simulate(np.array([1.0]), np.zeros((10, 1)), np.zeros((10, 1)), t[:1])


def test_recovery_of_known_params(rc_data):
    """Acceptance: recover known U/C within tolerance on synthetic RC data.

    Input gains are fixed at 1 (resistive heaters — physically known); this
    also breaks the C/U/eta scale degeneracy inherent to RC models fitted on
    temperature data.
    """
    series = rc_data
    start, end = series[0].t_start, series[0].t_end
    windows = [TimeWindow(start, start + (end - start) / 2),
               TimeWindow(start + (end - start) / 2, end)]
    chunks = build_chunks(series, windows, PreprocessSettings(timestep_s=300)).chunks
    assert len(chunks) == 2

    settings = IdentifySettings(
        seed=5,
        greybox=GreyBoxSettings(n_starts=2, max_nfev=120, fix_input_gains=True),
    )
    from sysidwb.identify.greybox_fit import identify_greybox_rc

    result = identify_greybox_rc(chunks, settings)
    truth = true_params()
    got = {k: p.value for k, p in result.params.items()}
    assert got["eta_input0"] == pytest.approx(1.0)  # fixed
    assert got["C_zone0"] == pytest.approx(truth["C_zone0"], rel=0.25)
    assert got["U_zone0"] == pytest.approx(truth["U_zone0"], rel=0.25)
    assert got["C_zone1"] == pytest.approx(truth["C_zone1"], rel=0.25)
    assert got["U_zone1"] == pytest.approx(truth["U_zone1"], rel=0.25)
    assert got["H_zone0_zone1"] == pytest.approx(truth["H_zone0_zone1"], rel=0.35)
    # RMSE stays small; the residual gap comes from the sparse input ZOH
    # (powers sampled every ~37-53 min) versus the true fine-grid signal.
    assert result.metrics.global_rmse < 0.3
    assert result.metrics.per_window and result.metrics.per_output


def test_fitted_curve_tracks_data(rc_data):
    """Simulation error stays small where the model was fitted."""
    from sysidwb.identify.greybox_fit import identify_greybox_rc

    chunks = build_chunks(
        rc_data, [TimeWindow(rc_data[0].t_start, rc_data[0].t_end)],
        PreprocessSettings(timestep_s=600),
    ).chunks
    result = identify_greybox_rc(
        chunks, IdentifySettings(seed=2, greybox=GreyBoxSettings(n_starts=1, max_nfev=60))
    )
    y_meas = chunks[0].y_matrix()
    y_sim = result.sims[chunks[0].index]
    assert np.sqrt(np.mean((y_sim - y_meas) ** 2)) < 0.5


def test_adiabatic_fit_without_disturbance():
    """nd=0 (no outdoor series): adiabatic zones, recover C from power only.

    The exact test system is ``C dT/dt = eta P`` with eta fixed at 1
    (resistive heater), simulated on the same 5-min grid as the chunks.
    """
    from sysidwb.core.series import Role, TimeSeries
    from sysidwb.identify.greybox_fit import identify_greybox_rc, structure_from_chunks
    from sysidwb.tests.conftest import EPOCH

    C, dt, n = 5.0e6, 300.0, 300
    t = EPOCH + dt * np.arange(n)
    hours = (t - EPOCH) % 86400 / 3600.0
    power = np.where((hours >= 5) & (hours < 9), 1000.0, 0.0)
    temp = np.empty(n)
    temp[0] = 19.0
    for k in range(n - 1):  # exact Euler on the fit grid (A = 0 here)
        temp[k + 1] = temp[k] + dt / C * power[k]

    series = [
        TimeSeries("temp", t, temp, "°C", Role.OUTPUT),
        TimeSeries("power", t, power, "W", Role.INPUT),
    ]
    chunks = build_chunks(
        series, [TimeWindow(t[0], t[-1])], PreprocessSettings(timestep_s=dt)
    ).chunks
    assert chunks[0].d_matrix().shape == (chunks[0].n, 0)

    structure = structure_from_chunks(chunks)
    assert structure.nd == 0
    assert structure.outdoor_index == -1

    settings = IdentifySettings(seed=5, greybox=GreyBoxSettings(n_starts=2, max_nfev=120))
    result = identify_greybox_rc(chunks, settings)
    got = {k: p.value for k, p in result.params.items()}
    assert set(got) == {"C_zone0", "eta_input0"}  # no U params when adiabatic
    assert got["C_zone0"] == pytest.approx(C, rel=0.15)
    assert any("adiabatic" in w for w in result.warnings)
    assert result.metrics.global_rmse < 0.05


def test_structure_rejects_no_driver_and_bad_outdoor_index():
    from sysidwb.identify.greybox_fit import structure_from_chunks

    # no input and no disturbance -> nothing can drive the zones
    class _Bare:
        outputs, inputs, disturbs, index = ["y"], [], [], 0

    with pytest.raises(IdentError):
        structure_from_chunks([_Bare()])
    # outdoor_index must fall inside the disturbance list when nd > 0
    with pytest.raises(IdentError):
        RCStructure(nz=1, nu=1, nd=1, outdoor_index=3)
