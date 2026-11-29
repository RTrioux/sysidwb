"""Tests for core series + ZOH helpers."""

import numpy as np
import pytest

from sysidwb.core.series import TimeSeries, drop_nonfinite, make_grid


def test_zoh_at_holds_and_nan_before_first():
    t = np.array([10.0, 20.0, 30.0])
    v = np.array([1.0, 2.0, 3.0])
    s = TimeSeries("x", t, v)
    out = s.zoh_at(np.array([5.0, 10.0, 19.0, 20.0, 29.9, 100.0]))
    assert np.isnan(out[0])
    assert out[1] == 1.0  # sample exactly at t counts
    assert out[2] == 1.0  # held, no interpolation
    assert out[3] == 2.0
    assert out[4] == 2.0
    assert out[5] == 3.0


def test_stairs_shape_and_hold():
    s = TimeSeries("x", np.array([0.0, 10.0]), np.array([5.0, 7.0]))
    x, y = s.stairs(x_end=25.0)
    assert x.shape == y.shape == (4,)
    assert x.tolist() == [0.0, 10.0, 10.0, 25.0]
    assert y.tolist() == [5.0, 5.0, 7.0, 7.0]


def test_make_grid_includes_exact_end():
    grid = make_grid(0.0, 600.0, 300.0)
    assert grid.tolist() == [0.0, 300.0, 600.0]
    grid = make_grid(0.0, 599.0, 300.0)
    assert grid.tolist() == [0.0, 300.0]
    with pytest.raises(ValueError):
        make_grid(0.0, 10.0, 0.0)


def test_drop_nonfinite_and_duplicates():
    t = np.array([1.0, 1.0, 2.0, np.nan, 3.0])
    v = np.array([5.0, 6.0, np.nan, 9.0, 7.0])
    tt, vv = drop_nonfinite(t, v)
    assert tt.tolist() == [1.0, 3.0]
    assert vv.tolist() == [6.0, 7.0]  # duplicate keeps last, NaN dropped


def test_series_validation():
    with pytest.raises(ValueError, match="strictly increasing"):
        TimeSeries("x", np.array([2.0, 1.0]), np.array([0.0, 1.0]))
    with pytest.raises(ValueError, match="finite"):
        TimeSeries("x", np.array([1.0, 2.0]), np.array([np.nan, 1.0]))
