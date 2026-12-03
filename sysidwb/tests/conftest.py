"""Shared fixtures: synthetic RC data, import file builders, offscreen Qt app."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pytest

from sysidwb.core.series import Role, TimeSeries
from sysidwb.identify.greybox_rc import RCModel, RCStructure

EPOCH = 1_700_000_000.0  # arbitrary UTC start (2023-11-14)


def simulate_rc(
    n_hours: float = 72.0,
    dt: float = 60.0,
    values: dict[str, float] | None = None,
    seed: int = 7,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Simulate a 2-zone RC flat on a fine uniform grid.

    Returns ``(t, temps (n,2), powers (n,2), outdoor (n,))``.  True values
    are available via :func:`true_params`.
    """
    values = values or true_params()
    structure = RCStructure(nz=2, nu=2, nd=1)
    model = RCModel(structure, values)
    n = int(n_hours * 3600 / dt)
    t = EPOCH + dt * np.arange(n)
    rng = np.random.default_rng(seed)
    outdoor = 6 + 7 * np.sin(2 * np.pi * (t / 86400.0) - 1.2) + rng.normal(0, 0.1, n)
    hours = (t - EPOCH) % 86400 / 3600.0
    power1 = np.where((hours >= 5) & (hours < 10), 1200.0, 0.0)
    power2 = np.where((hours >= 17) & (hours < 22), 900.0, 0.0)
    powers = np.column_stack([power1, power2])
    x0 = np.array([19.5, 18.0])
    y = model.simulate(x0, powers, outdoor.reshape(-1, 1), t)
    y = y + rng.normal(0, 0.02, y.shape)  # measurement noise
    return t, y, powers, outdoor


def true_params() -> dict[str, float]:
    """Ground-truth parameters of the synthetic flat."""
    return {
        "C_zone0": 4.0e6,
        "C_zone1": 6.5e6,
        "U_zone0": 32.0,
        "U_zone1": 21.0,
        "H_zone0_zone1": 15.0,
        "eta_input0_zone0": 1.0,
        "eta_input1_zone1": 1.0,
    }


def irregular_series(
    t: np.ndarray,
    y: np.ndarray,
    powers: np.ndarray,
    outdoor: np.ndarray,
    noise_scale: float = 0.0,
) -> list[TimeSeries]:
    """Sample the simulated signals at *different*, irregular rates (ZOH world)."""
    rng = np.random.default_rng(11)
    idx_t = np.sort(rng.choice(np.arange(0, t.size, 5), size=int(t.size / 5), replace=False))
    idx_u1 = np.arange(0, t.size, 37)
    idx_u2 = np.arange(0, t.size, 53)
    idx_d = np.arange(0, t.size, 61)
    return [
        TimeSeries("temp_salon", t[idx_t], y[idx_t, 0] + noise_scale, "°C", Role.OUTPUT),
        TimeSeries("temp_chambre", t[idx_t], y[idx_t, 1] + noise_scale, "°C", Role.OUTPUT),
        TimeSeries("power_salon", t[idx_u1], powers[idx_u1, 0], "W", Role.INPUT),
        TimeSeries("power_chambre", t[idx_u2], powers[idx_u2, 1], "W", Role.INPUT),
        TimeSeries("outdoor", t[idx_d], outdoor[idx_d], "°C", Role.DISTURBANCE),
    ]


@pytest.fixture(scope="session")
def qt_app():
    """One offscreen QApplication for the whole test session."""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def rc_data() -> list[TimeSeries]:
    """Unsynchronized synthetic RC series (2 zones, 2 heaters, outdoor)."""
    t, y, powers, outdoor = simulate_rc()
    return irregular_series(t, y, powers, outdoor)


@pytest.fixture()
def wide_csv(tmp_path: Path) -> Path:
    """influxdb-cli style wide CSV with sparse, unsynchronized signals."""
    t = EPOCH + 300.0 * np.arange(40)
    rows = ["_time,room_temp.value,heater.value,outdoor.value"]
    for i, ts in enumerate(t):
        stamp = dt.datetime.fromtimestamp(ts, dt.UTC).isoformat()
        room = f"{20 + 0.1 * i:.2f}" if i % 2 == 0 else ""
        heater = f"{1500 if i % 7 < 3 else 0:.1f}" if i % 3 == 0 else ""
        out = f"{8 - 0.05 * i:.2f}" if i % 4 == 0 else ""
        rows.append(f"{stamp},{room},{heater},{out}")
    path = tmp_path / "wide.csv"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


@pytest.fixture()
def long_csv(tmp_path: Path) -> Path:
    """Home-Assistant recorder style long CSV."""
    rows = ["entity_id,state,last_changed"]
    for i in range(12):
        stamp = dt.datetime.fromtimestamp(EPOCH + 300 * i, dt.UTC).isoformat()
        rows.append(f"sensor.room_temp,{20 + 0.2 * i:.2f},{stamp}")
        rows.append(f"sensor.outdoor,{5 - 0.1 * i:.2f},{stamp}")
    path = tmp_path / "long.csv"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


@pytest.fixture()
def isolated_app_data(tmp_path, monkeypatch):
    """Redirect run logs (JSONL) into tmp_path."""
    import sysidwb.core.runlog as runlog

    data_dir = tmp_path / "appdata"
    data_dir.mkdir()
    monkeypatch.setattr(runlog, "app_data_dir", lambda: data_dir)
    yield data_dir


@pytest.fixture(autouse=True)
def isolated_prefs(tmp_path, monkeypatch):
    """Keep every test away from the real user config file."""
    import sysidwb.core.preferences as preferences

    monkeypatch.setattr(preferences, "config_path", lambda: tmp_path / "preferences.json")
    preferences.set_current(preferences.Preferences())
    yield preferences
