"""Tests for window merging and whole-range default."""

from sysidwb.core.windows import (
    TimeWindow,
    clip_windows,
    effective_windows,
    normalize_windows,
)


def test_merge_overlapping_and_touching():
    out = normalize_windows(
        [TimeWindow(0, 10), TimeWindow(5, 15), TimeWindow(15, 20), TimeWindow(30, 40)]
    )
    # [0,10]+[5,15]+[15,20] -> [0,20] (touching merges too), [30,40] stays
    assert [(w.start, w.end) for w in out] == [(0.0, 20.0), (30.0, 40.0)]


def test_merge_unsorted_input():
    out = normalize_windows([(50, 60), (0, 10), (8, 12)])
    assert [(w.start, w.end) for w in out] == [(0.0, 12.0), (50.0, 60.0)]


def test_empty_intervals_dropped():
    out = normalize_windows([(0, 0), (5, 5), (1, 2)])
    assert [(w.start, w.end) for w in out] == [(1.0, 2.0)]


def test_clip_windows():
    out = clip_windows([TimeWindow(-5, 10), TimeWindow(15, 100)], 0, 50)
    assert [(w.start, w.end) for w in out] == [(0.0, 10.0), (15.0, 50.0)]


def test_effective_whole_range_when_empty():
    eff = effective_windows([], 100, 200)
    assert eff == [TimeWindow(100, 200)]
    eff = effective_windows([TimeWindow(120, 150)], 100, 200)
    assert eff == [TimeWindow(120, 150)]
    assert effective_windows([], 5, 5) == []


def test_window_kind_defaults_and_merge_rule():
    """Windows default to 'identification'; a merged group keeps it."""
    from sysidwb.core.windows import KIND_IDENTIFICATION, KIND_TESTING

    assert TimeWindow(0.0, 1.0).kind == KIND_IDENTIFICATION
    # testing + identification overlap -> identification (never silently
    # turn an identification window into a testing one)
    merged = normalize_windows(
        [TimeWindow(0.0, 10.0, KIND_TESTING), TimeWindow(5.0, 20.0, KIND_IDENTIFICATION)]
    )
    assert merged == [TimeWindow(0.0, 20.0, KIND_IDENTIFICATION)]
    # two testing windows still merge into a testing window
    both = normalize_windows(
        [TimeWindow(0.0, 10.0, KIND_TESTING), TimeWindow(10.0, 20.0, KIND_TESTING)]
    )
    assert both == [TimeWindow(0.0, 20.0, KIND_TESTING)]
    # legacy [start, end] tuples load as identification
    legacy = normalize_windows([(0.0, 5.0), TimeWindow(5.0, 9.0, KIND_TESTING)])
    assert legacy == [TimeWindow(0.0, 9.0, KIND_IDENTIFICATION)]
