"""Tests for importers (influxdb-cli wide, HA long, JSON, HDF5)."""

from pathlib import Path

import numpy as np
import pytest

from sysidwb.core.importer import import_file
from sysidwb.core.series import Role

REPO = Path(__file__).resolve().parents[2]
REAL_EXAMPLE = REPO.parent / "data" / "extract_26_11_influxcli.csv"


def test_wide_csv(wide_csv):
    result = import_file(wide_csv)
    names = {s.name for s in result.series}
    assert names == {"room_temp", "heater", "outdoor"}  # .value stripped
    assert result.format == "wide-csv"
    room = next(s for s in result.series if s.name == "room_temp")
    assert room.role is Role.UNUSED  # roles are never auto-assigned on import
    assert room.unit == "°C"
    assert room.t.size == 20  # sparse rows dropped, no NaN kept
    assert np.all(np.diff(room.t) > 0)


def test_long_csv(long_csv):
    result = import_file(long_csv)
    names = {s.name for s in result.series}
    assert names == {"sensor.room_temp", "sensor.outdoor"}
    room = next(s for s in result.series if "room" in s.name)
    assert room.v[0] == pytest.approx(20.0)


def test_json_orient_table(tmp_path):
    import pandas as pd

    t = pd.date_range("2024-01-01", periods=10, freq="5min", tz="UTC")
    frame = pd.DataFrame(
        {"_time": t, "a.value": np.arange(10.0), "b.value": np.arange(10.0) * 2}
    )
    path = tmp_path / "t.json"
    frame.to_json(path, orient="table", index=False)
    result = import_file(path)
    assert {s.name for s in result.series} == {"a", "b"}
    assert result.series[0].t[0] == pytest.approx(t[0].timestamp())


def test_hdf5_pandas(tmp_path):
    pandas_hdf = pytest.importorskip("pandas")  # noqa
    import pandas as pd

    t = pd.date_range("2024-01-01", periods=8, freq="10min", tz="UTC")
    frame = pd.DataFrame({"_time": t, "x.value": np.linspace(0, 1, 8)})
    path = tmp_path / "t.h5"
    frame.to_hdf(path, key="signals", format="table")
    result = import_file(path)
    assert {s.name for s in result.series} == {"x"}
    assert result.series[0].v[3] == pytest.approx(np.linspace(0, 1, 8)[3])


def test_hdf5_sysidwb_layout(tmp_path, rc_data):
    """Chunk-style h5 (h5py) re-imports with the same names/values."""
    import h5py

    from sysidwb.preprocess.chunk import build_chunks
    from sysidwb.preprocess.settings import PreprocessSettings

    pre = PreprocessSettings(timestep_s=300)
    chunks = build_chunks(
        rc_data, [__import__("sysidwb.core.windows", fromlist=["TimeWindow"]).TimeWindow(
            rc_data[0].t_start, rc_data[0].t_start + 3600
        )], pre,
    ).chunks
    assert chunks, "chunk build failed"
    path = tmp_path / "chunk.h5"
    chunks[0].save_hdf5(path)
    with h5py.File(path) as f:
        assert "signals/t" in f
    result = import_file(path)
    assert {s.name for s in result.series} == set(chunks[0].names)
    assert len(result.series[0].t) == chunks[0].n


def test_unit_guess_only_not_roles(tmp_path):
    """Importers stay role-neutral: units may be guessed, roles never."""
    path = tmp_path / "u.csv"
    path.write_text("_time,x_power,y_temp\n1,1,2\n", encoding="utf-8")
    result = import_file(path)
    units = {s.name: s.unit for s in result.series}
    roles = {s.name: s.role for s in result.series}
    assert units["x_power"] == "W" and units["y_temp"] == "°C"
    assert set(roles.values()) == {Role.UNUSED}


def test_real_example_file():
    """The dataset that motivated the app: 13 sparse signals, wide CSV."""
    if not REAL_EXAMPLE.exists():
        pytest.skip(f"example file not found: {REAL_EXAMPLE}")
    result = import_file(REAL_EXAMPLE)
    assert len(result.series) == 13
    salon = next(s for s in result.series if "salon_temperature" in s.name)
    assert salon.role is Role.UNUSED  # user assigns roles, importer stays neutral
    assert salon.unit == "°C"
    assert salon.t[0] == pytest.approx(1795447200.0)  # 2026-11-23 15:20 UTC
    power = next(s for s in result.series if "chauffage_salon" in s.name)
    assert power.unit == "W"
