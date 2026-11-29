"""Pipeline orchestration tests: windows selection, export, cancellation."""

from pathlib import Path

import numpy as np
import pytest

from sysidwb.core.series import Role, TimeSeries
from sysidwb.core.windows import TimeWindow, effective_windows
from sysidwb.identify.output_error import Cancelled
from sysidwb.identify.settings import GreyBoxSettings, IdentifySettings
from sysidwb.pipeline import ExportConfig, run_pipeline
from sysidwb.preprocess.settings import PreprocessSettings

REPO = Path(__file__).resolve().parents[2]


def _mini_series(n=60, dt=300.0):
    t = 1.7e9 + dt * np.arange(n)
    rng = np.random.default_rng(3)
    y = 18 + np.cumsum(rng.normal(0, 0.01, n))
    return [
        TimeSeries("y", t, y, role=Role.OUTPUT),
        TimeSeries("u", t, np.where(t % 3600 < 1800, 500.0, 0.0), role=Role.INPUT),
        TimeSeries("d", t, 6 + np.sin(t / 1e4), role=Role.DISTURBANCE),
    ]


def test_run_pipeline_end_to_end():
    series = _mini_series()
    t0, t1 = series[0].t_start, series[0].t_end
    outcome = run_pipeline(
        series,
        [TimeWindow(t0, t1)],
        PreprocessSettings(timestep_s=600),
        IdentifySettings(seed=1, greybox=GreyBoxSettings(n_starts=1, max_nfev=40)),
    )
    assert outcome.result is not None and not outcome.cancelled
    assert outcome.chunks[0].dt == 600.0
    assert outcome.result.metrics.per_output[0].output == "y"


def test_run_pipeline_window_selection():
    series = _mini_series(120)
    t0 = series[0].t_start
    windows = [TimeWindow(t0, t0 + 3600), TimeWindow(t0 + 7200, t0 + 10800)]
    settings = IdentifySettings(
        windows=[1], seed=1, greybox=GreyBoxSettings(n_starts=1, max_nfev=40)
    )
    outcome = run_pipeline(series, windows, PreprocessSettings(), settings)
    assert list(outcome.result.sims.keys()) == [1]  # only the selected window


def test_run_pipeline_export(tmp_path):
    series = _mini_series()
    t0 = series[0].t_start
    export = ExportConfig(directory=str(tmp_path), fmt="csv")
    outcome = run_pipeline(
        series,
        [TimeWindow(t0, t0 + 3600)],
        PreprocessSettings(),
        IdentifySettings(seed=1, greybox=GreyBoxSettings(n_starts=1, max_nfev=40)),
        export=export,
    )
    assert len(outcome.exported) == 1
    assert tmp_path.joinpath("chunks_manifest.json").exists()


def test_run_pipeline_cancel():
    series = _mini_series()
    t0 = series[0].t_start
    outcome = run_pipeline(
        series,
        [TimeWindow(t0, t0 + 3600)],
        PreprocessSettings(),
        IdentifySettings(seed=1, greybox=GreyBoxSettings(n_starts=2, max_nfev=30)),
        cancel=lambda: True,
    )
    assert outcome.cancelled and outcome.result is None


def test_run_pipeline_no_window_raises():
    """No windows = whole range; windows outside the data = clear error."""
    series = _mini_series()
    t0, t1 = series[0].t_start, series[0].t_end
    # windows that clip to nothing
    with pytest.raises(ValueError, match="window"):
        run_pipeline(
            series,
            [TimeWindow(t1 + 10_000.0, t1 + 20_000.0)],
            PreprocessSettings(),
            IdentifySettings(),
        )
    # no user window at all -> whole range is used (requirement 3.2)
    outcome = run_pipeline(
        series,
        effective_windows([], t0, t1),
        PreprocessSettings(),
        IdentifySettings(seed=1, greybox=GreyBoxSettings(n_starts=1, max_nfev=30)),
    )
    assert outcome.result is not None
    assert outcome.chunks[0].window.start == t0


def test_cancelled_exception_propagates():
    from sysidwb.identify.base import ParamSpec
    from sysidwb.identify.output_error import fit_output_error

    with pytest.raises(Cancelled):
        fit_output_error(
            lambda th: np.array([th[0]]),
            [ParamSpec("a", -1.0, 1.0, log=False)],
            GreyBoxSettings(n_starts=1),
            seed=0,
            cancel=lambda: True,
        )


def test_real_data_end_to_end():
    """Full flow on the motivating dataset (../data/extract_26_11_influxcli.csv).

    Import → roles (1 output, 2 inputs, 1 disturbance) → 2 windows → chunks →
    grey-box fit → RMSE + simulations.
    """
    from sysidwb.core.importer import import_file
    from sysidwb.core.series import Role

    real = REPO.parent / "data" / "extract_26_11_influxcli.csv"
    if not real.exists():
        pytest.skip(f"real example file not found: {real}")
    result = import_file(real)
    by = {s.name: s for s in result.series}
    for s in result.series:  # reset roles
        s.role = Role.UNUSED
    by["thermometre_salon_temperature"].role = Role.OUTPUT
    by["chauffage_salon_power"].role = Role.INPUT
    by["chauffage_cuisine_power"].role = Role.INPUT
    by["forecast_maison:temperature.temperature"].role = Role.DISTURBANCE

    t0 = min(s.t_start for s in result.series)
    t1 = max(s.t_end for s in result.series)
    span = t1 - t0
    windows = [
        TimeWindow(t0 + 0.10 * span, t0 + 0.45 * span),
        TimeWindow(t0 + 0.40 * span, t0 + 0.70 * span),  # overlaps -> merges
        TimeWindow(t0 + 0.80 * span, t0 + 0.95 * span),
    ]
    from sysidwb.core.windows import normalize_windows

    assert len(normalize_windows(windows)) == 2

    outcome = run_pipeline(
        result.series,
        normalize_windows(windows),
        PreprocessSettings(timestep_s=300),
        IdentifySettings(seed=4, greybox=GreyBoxSettings(n_starts=1, max_nfev=60)),
    )
    assert outcome.result is not None
    assert set(outcome.result.sims.keys()) == {0, 1}
    assert outcome.result.metrics.per_output[0].output == "thermometre_salon_temperature"
    assert 0.05 < outcome.result.metrics.global_rmse < 2.5  # degC, real data
    for p in outcome.result.params.values():
        assert np.isfinite(p.value) and p.value > 0


def test_testing_windows_validation(rc_data):
    """Windows marked 'testing' are evaluated, never fitted.

    Fit on the first half of the synthetic RC data, evaluate on the second
    half: the model must not be trained on the testing window, and the
    validation metrics must be reported separately.
    """
    import pytest

    from sysidwb.core.windows import KIND_TESTING, TimeWindow
    from sysidwb.identify.settings import GreyBoxSettings, IdentifySettings
    from sysidwb.pipeline import run_pipeline
    from sysidwb.preprocess.settings import PreprocessSettings

    t0 = rc_data[0].t_start
    t1 = max(s.t_end for s in rc_data)
    mid = t0 + (t1 - t0) / 2
    windows = [
        TimeWindow(t0, mid - 600.0),                  # identification
        TimeWindow(mid, t1, KIND_TESTING),            # testing
    ]
    pre = PreprocessSettings(timestep_s=300)
    settings = IdentifySettings(seed=3, greybox=GreyBoxSettings(n_starts=2, max_nfev=120))
    outcome = run_pipeline(rc_data, windows, pre, settings)

    assert outcome.test_indices == {1}
    assert outcome.result is not None
    # the fit used the identification window only
    assert any("1 window(s)" in w for w in outcome.result.warnings)
    assert 1 not in outcome.result.sims  # never simulated for the fit
    # the fitted model was evaluated on the testing window
    assert 1 in outcome.validation_sims
    chunk1 = next(c for c in outcome.chunks if c.index == 1)
    assert outcome.validation_sims[1].shape == (chunk1.n, len(chunk1.outputs))
    assert outcome.validation is not None and outcome.validation.per_window
    assert outcome.validation.per_window[0].chunk_index == 1
    # a decent RC fit on half the data generalizes to the other half
    assert outcome.validation.global_rmse < 1.0

    # all-testing is rejected
    all_testing = [TimeWindow(t0, mid - 600.0, KIND_TESTING),
                   TimeWindow(mid, t1, KIND_TESTING)]
    with pytest.raises(ValueError, match="identification"):
        run_pipeline(rc_data, all_testing, pre, settings)

    # without testing windows: behaviour unchanged (no validation)
    plain = run_pipeline(rc_data, [TimeWindow(t0, mid - 600.0)], pre, settings)
    assert plain.validation is None and not plain.validation_sims
