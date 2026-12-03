"""Channel binding: name-based playback contract (headless)."""

from __future__ import annotations

import numpy as np
import pytest

from sysidwb.core.binding import BindingError, bind_channels, resolve_playback_series
from sysidwb.core.series import Role, TimeSeries

T = np.arange(0.0, 100.0, 1.0)


def _series(name: str, role: Role = Role.UNUSED) -> TimeSeries:
    return TimeSeries(name, T, np.full_like(T, 1.0), "-", role)


STRUCT = {
    "nz": 2, "nu": 1, "nd": 1, "input_zones": [[0, 1]], "outdoor_index": 0,
    "outputs": ["temp_salon", "temp_chambre"],
    "inputs": ["power_salon"],
    "disturbs": ["outdoor"],
}


def test_legacy_structure_without_names_returns_none():
    legacy = {"nz": 2, "nu": 1, "nd": 1, "input_zones": [[0, 1]]}
    assert bind_channels(legacy, [_series("temp_salon")]) is None


def test_binds_by_name_and_ignores_roles():
    scrambled = [
        _series("power_salon", Role.UNUSED),
        _series("outdoor", Role.OUTPUT),  # wrong role, must not matter
        _series("temp_chambre", Role.INPUT),
        _series("temp_salon", Role.UNUSED),
        _series("extra", Role.DISTURBANCE),
    ]
    binding = bind_channels(STRUCT, scrambled)
    assert binding is not None
    roles = {s.name: s.role for s in binding.series}
    assert roles["temp_salon"] is Role.OUTPUT
    assert roles["temp_chambre"] is Role.OUTPUT
    assert roles["power_salon"] is Role.INPUT
    assert roles["outdoor"] is Role.DISTURBANCE
    assert roles["extra"] is Role.UNUSED
    # model channel order is preserved (positional wiring relies on it)
    named = [s.name for s in binding.series if s.role is not Role.UNUSED]
    assert named == ["temp_salon", "temp_chambre", "power_salon", "outdoor"]
    assert "GUI roles ignored" in binding.note


def test_missing_channel_raises_with_name():
    data = [_series("temp_salon"), _series("temp_chambre"), _series("power_salon")]
    with pytest.raises(BindingError, match="outdoor"):
        bind_channels(STRUCT, data)


def test_inconsistent_structure_raises():
    broken = dict(STRUCT, outputs=["only_one"])
    with pytest.raises(BindingError, match="inconsistent"):
        bind_channels(broken, [_series("only_one")] * 4)


def test_resolve_prefers_names_over_roles():
    data = [
        _series("temp_salon", Role.UNUSED), _series("temp_chambre", Role.UNUSED),
        _series("power_salon", Role.UNUSED), _series("outdoor", Role.UNUSED),
    ]
    series, notes = resolve_playback_series(STRUCT, data)
    assert any("channel name" in n for n in notes)
    assert sum(s.role is Role.OUTPUT for s in series) == 2


def test_resolve_falls_back_to_roles_with_note():
    data = [
        _series("other_y", Role.OUTPUT), _series("other_y2", Role.OUTPUT),
        _series("other_u", Role.INPUT), _series("other_d", Role.DISTURBANCE),
    ]
    series, notes = resolve_playback_series(STRUCT, data)
    assert series is data  # positional by roles, untouched
    assert any("positionally" in n for n in notes)


def test_resolve_refuses_when_nothing_matches():
    data = [_series("other_y", Role.OUTPUT), _series("other_u", Role.INPUT)]
    with pytest.raises(BindingError, match="2 output"):
        resolve_playback_series(STRUCT, data)


def test_fit_records_channel_names_end_to_end():
    """Fit -> structure carries channel names -> replay binds scrambled roles."""
    from dataclasses import replace as _replace

    from sysidwb.core.windows import TimeWindow
    from sysidwb.identify.registry import get_method
    from sysidwb.identify.settings import GreyBoxSettings, IdentifySettings
    from sysidwb.pipeline import run_pipeline
    from sysidwb.preprocess.chunk import build_chunks
    from sysidwb.preprocess.settings import PreprocessSettings
    from sysidwb.tests.conftest import irregular_series, simulate_rc

    t, y, powers, outdoor = simulate_rc(n_hours=36)
    series = irregular_series(t, y, powers, outdoor, noise_scale=0.01)
    windows = [TimeWindow(t[0], t[-1])]
    settings = IdentifySettings(seed=3, greybox=GreyBoxSettings(n_starts=1, max_nfev=60))
    outcome = run_pipeline(series, windows, PreprocessSettings(), settings)
    st = outcome.result.structure
    assert st["outputs"] == ["temp_salon", "temp_chambre"]
    assert st["inputs"] == ["power_salon", "power_chambre"]
    assert st["disturbs"] == ["outdoor"]

    # the fitted model replays on role-scrambled copies of the same data
    scrambled = [_replace(s, role=Role.UNUSED) for s in reversed(series)]
    playback, notes = resolve_playback_series(st, scrambled)
    assert any("channel name" in n for n in notes)
    model = get_method(outcome.result.method).rebuild(
        st, {k: p.value for k, p in outcome.result.params.items()}
    )
    built = build_chunks(playback, windows, PreprocessSettings())
    sim = model.simulate(
        built.chunks[0].y_matrix()[0],
        built.chunks[0].u_matrix(),
        built.chunks[0].d_matrix(),
        built.chunks[0].t,
    )
    assert sim.shape == built.chunks[0].y_matrix().shape
