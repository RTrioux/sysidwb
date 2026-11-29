"""Tests for metrics, the fitter, the registry and run logging."""

import numpy as np
import pytest

from sysidwb.core.windows import TimeWindow
from sysidwb.identify.base import ParamSpec
from sysidwb.identify.metrics import compute_metrics
from sysidwb.identify.output_error import Cancelled, fit_output_error
from sysidwb.identify.registry import available_methods, get_method, run_identification
from sysidwb.identify.settings import GreyBoxSettings, IdentifySettings
from sysidwb.preprocess.chunk import build_chunks
from sysidwb.preprocess.settings import PreprocessSettings


class _FakeChunk:
    def __init__(self, index, y, outputs=("y",)):
        self.index = index
        self.outputs = list(outputs)
        self.y = {name: y[:, j] for j, name in enumerate(self.outputs)}
        self.window = self.effective_window = TimeWindow(0.0, 1.0)

    def y_matrix(self):
        return np.column_stack([self.y[k] for k in self.outputs])


def test_metrics_rmse_bias():
    y = np.array([1.0, 2.0, 3.0, 4.0]).reshape(-1, 1)
    chunk = _FakeChunk(0, y)
    sims = {0: np.array([[1.5, 2.5, 2.5, 5.5]]).T}
    m = compute_metrics([chunk], sims)
    assert len(m.per_window) == 1
    row = m.per_window[0]
    assert row.n == 4
    assert row.rmse == pytest.approx(np.sqrt((0.25 + 0.25 + 0.25 + 2.25) / 4))
    assert row.bias == pytest.approx((0.5 + 0.5 - 0.5 + 1.5) / 4)
    assert m.global_rmse == pytest.approx(row.rmse)


def test_fit_deterministic_and_cancel():
    specs = [ParamSpec("a", -10.0, 10.0, log=False), ParamSpec("b", 0.1, 5.0)]
    calls = []

    def residuals(theta):
        calls.append(theta.copy())
        return np.array([(theta[0] - 3.0), (theta[1] - 2.0) / 10.0])

    opts = GreyBoxSettings(n_starts=3, max_nfev=50)
    theta1, _ = fit_output_error(residuals, specs, opts, seed=42)
    calls.clear()
    theta2, _ = fit_output_error(residuals, specs, opts, seed=42)
    assert np.allclose(theta1, theta2)  # deterministic
    assert theta1[0] == pytest.approx(3.0, abs=1e-2)
    assert theta1[1] == pytest.approx(2.0, abs=1e-2)
    # priors pull b towards its mean
    opts_p = GreyBoxSettings(n_starts=1, max_nfev=50, priors={"b": (3.0, 0.05)})
    theta_p, _ = fit_output_error(residuals, specs, opts_p, seed=1)
    assert abs(theta_p[1] - 3.0) < abs(theta1[1] - 3.0)
    # cancellation
    with pytest.raises(Cancelled):
        fit_output_error(residuals, specs, opts, seed=1, cancel=lambda: True)
    # fixed-only spec
    from sysidwb.identify.greybox_rc import IdentError

    with pytest.raises(IdentError):
        fit_output_error(residuals, [], opts, seed=1)


def test_registry_dispatch_and_logging(rc_data, isolated_app_data):
    chunks = build_chunks(
        rc_data, [TimeWindow(rc_data[0].t_start, rc_data[0].t_start + 7200)],
        PreprocessSettings(timestep_s=600),
    ).chunks
    names = [spec.name for spec in available_methods()]
    assert "greybox-rc-output-error" in names
    assert "arx" in names  # black-box method is registered
    from sysidwb.identify.registry import UnknownMethodError

    with pytest.raises(UnknownMethodError):
        get_method("state-space")  # placeholder methods are not registered yet
    result = run_identification(
        chunks,
        IdentifySettings(seed=1, greybox=GreyBoxSettings(n_starts=1, max_nfev=50)),
    )
    assert result.elapsed_s > 0
    assert result.log_path and isolated_app_data.joinpath(
        "identification_runs.jsonl"
    ).exists()
    import json

    line = isolated_app_data.joinpath("identification_runs.jsonl").read_text().splitlines()[-1]
    record = json.loads(line)
    assert record["method"] == "greybox-rc-output-error"
    assert "C_zone0" in record["params"]
