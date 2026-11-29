"""Tests for pipeline 2: cut, ZOH resample, chunk building and export."""

import numpy as np
import pytest

from sysidwb.core.series import Role, TimeSeries, make_grid
from sysidwb.core.windows import TimeWindow
from sysidwb.preprocess.chunk import build_chunks
from sysidwb.preprocess.chunk_export import export_chunks
from sysidwb.preprocess.cut import slice_window
from sysidwb.preprocess.resample import resample_window
from sysidwb.preprocess.settings import NanPolicy, PreprocessSettings


def test_slice_window_keeps_zoh_anchor():
    s = TimeSeries("x", np.array([0.0, 10.0, 20.0, 30.0]), np.array([1.0, 2.0, 3.0, 4.0]))
    sl = slice_window(s, TimeWindow(12.0, 22.0))
    assert sl is not None
    assert sl.t.tolist() == [20.0]
    assert sl.pre_t.tolist() == [10.0]  # anchor before window start
    values = sl.zoh_at(np.array([12.0, 20.0, 22.0]))
    assert values.tolist() == [2.0, 3.0, 3.0]  # held from anchor / in-window sample
    assert slice_window(s, TimeWindow(50.0, 60.0)).pre_v.tolist() == [4.0]


def test_resample_matches_zoh_at():
    t = np.array([0.0, 7.0, 14.0, 21.0])
    s = TimeSeries("x", t, np.array([10.0, 20.0, 30.0, 40.0]))
    w = TimeWindow(5.0, 25.0)
    grid, values = resample_window(s, w, 5.0)
    assert grid.tolist() == make_grid(5.0, 25.0, 5.0).tolist()
    assert np.allclose(values, s.zoh_at(grid), equal_nan=True)


def test_build_chunks_trim_leading():
    # y has no sample before t=100 -> leading NaN trimmed
    y = TimeSeries("y", np.array([100.0, 200.0, 300.0]), np.array([18.0, 19.0, 20.0]),
                   role=Role.OUTPUT)
    u = TimeSeries("u", np.array([0.0, 100.0, 200.0]), np.array([0.0, 500.0, 0.0]),
                   role=Role.INPUT)
    d = TimeSeries("d", np.array([0.0, 100.0]), np.array([7.0, 8.0]), role=Role.DISTURBANCE)
    pre = PreprocessSettings(timestep_s=100.0)
    result = build_chunks([y, u, d], [TimeWindow(0.0, 300.0)], pre)
    assert len(result.chunks) == 1
    chunk = result.chunks[0]
    assert chunk.t[0] == 100.0  # trimmed to first fully-known row
    assert chunk.y["y"][0] == 18.0
    assert chunk.u["u"][0] == 500.0
    assert chunk.window == TimeWindow(0.0, 300.0)
    assert chunk.effective_window == TimeWindow(100.0, 300.0)


def test_build_chunks_keep_policy_leaves_nan():
    y = TimeSeries("y", np.array([100.0, 200.0]), np.array([1.0, 2.0]), role=Role.OUTPUT)
    d = TimeSeries("d", np.array([0.0, 100.0]), np.array([5.0, 6.0]), role=Role.DISTURBANCE)
    pre = PreprocessSettings(timestep_s=100.0, nan_policy=NanPolicy.KEEP)
    result = build_chunks([y, d], [TimeWindow(0.0, 200.0)], pre)
    assert np.isnan(result.chunks[0].y["y"][0])


def test_build_chunks_skips_window_without_signal():
    y = TimeSeries("y", np.array([0.0, 50.0]), np.array([1.0, 2.0]), role=Role.OUTPUT)
    d = TimeSeries("d", np.array([100.0, 200.0]), np.array([5.0, 6.0]),
                   role=Role.DISTURBANCE)
    pre = PreprocessSettings(timestep_s=50.0)
    result = build_chunks([y, d], [TimeWindow(150.0, 250.0)], pre)
    assert result.chunks == [] or all("never sampled" in r for r in result.skipped.values())


def test_chunk_export_csv_roundtrip(tmp_path, rc_data):
    from sysidwb.core.importer import import_file
    from sysidwb.preprocess.chunk_export import export_chunks as _exp

    pre = PreprocessSettings(timestep_s=300)
    chunks = build_chunks(
        rc_data, [TimeWindow(rc_data[0].t_start, rc_data[0].t_start + 7200)], pre
    ).chunks
    assert chunks
    paths = _exp(chunks, tmp_path, "csv")
    assert len(paths) == 1
    assert (tmp_path / "chunks_manifest.json").exists()
    reimported = import_file(paths[0])
    by_name = {s.name: s for s in reimported.series}
    for name in chunks[0].names:
        assert name in by_name
        assert by_name[name].t.size == chunks[0].n
        assert np.allclose(by_name[name].v, chunks[0].column(name), equal_nan=True)


def test_chunk_export_h5(tmp_path, rc_data):
    pre = PreprocessSettings(timestep_s=300)
    chunks = build_chunks(
        rc_data, [TimeWindow(rc_data[0].t_start, rc_data[0].t_start + 3600)], pre
    ).chunks
    paths = export_chunks(chunks, tmp_path, "h5")
    import h5py

    with h5py.File(paths[0]) as f:
        assert f["signals/t"].shape[0] == chunks[0].n
        meta = f["signals"].attrs["meta"]
        assert "outputs" in meta
    with pytest.raises(ValueError):
        export_chunks(chunks, tmp_path, "parquet")


def test_build_chunks_requires_output():
    s = TimeSeries("u", np.array([0.0, 1.0]), np.array([0.0, 1.0]), role=Role.INPUT)
    result = build_chunks([s], [TimeWindow(0.0, 1.0)], PreprocessSettings())
    assert result.chunks == [] and result.warnings


def test_input_map_resolution_and_fallback(rc_data):
    """Explicit wiring is resolved to indices; bad targets fall back."""
    pre = PreprocessSettings(timestep_s=300)
    w = [TimeWindow(rc_data[0].t_start, rc_data[0].t_start + 7200)]
    # crossed wiring: salon heater -> chambre, chambre heater -> salon
    build = build_chunks(
        rc_data, w, pre,
        input_map={"power_salon": ["temp_chambre"], "power_chambre": ["temp_salon"]},
    )
    assert build.chunks[0].input_zones == ((1,), (0,))
    # positional default without a map
    plain = build_chunks(rc_data, w, pre)
    assert plain.chunks[0].input_zones == ((0,), (1,))
    # unknown target -> warning + positional fallback for that input
    partial = build_chunks(rc_data, w, pre, input_map={"power_salon": ["nonexistent"]})
    assert any("positional" in warn for warn in partial.warnings)
    assert partial.chunks[0].input_zones == ((0,), (1,))
