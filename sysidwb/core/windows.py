"""Time window set logic: merge overlapping windows, default = whole range.

Pure functions/dataclasses, no Qt (undo stack lives in
:mod:`sysidwb.gui.window_manager`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

__all__ = [
    "KIND_IDENTIFICATION",
    "KIND_TESTING",
    "TimeWindow",
    "normalize_windows",
    "clip_windows",
]

KIND_IDENTIFICATION = "identification"
KIND_TESTING = "testing"


@dataclass(frozen=True, order=True)
class TimeWindow:
    """Half-open-ish time interval ``[start, end]`` in epoch seconds.

    ``order=True`` sorts by start, which makes :func:`normalize_windows`
    trivial.  ``duration`` is exposed for the window list dock.
    """

    start: float
    end: float
    kind: str = KIND_IDENTIFICATION  # "identification" | "testing"

    @property
    def duration(self) -> float:
        """Window length in seconds."""
        return self.end - self.start

    def contains(self, t: float) -> bool:
        """True if ``start <= t <= end`` (inclusive end: samples at a shared
        boundary belong to both neighbouring windows)."""
        return self.start <= t <= self.end

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return f"[{self.start:.0f}, {self.end:.0f}]"


def normalize_windows(
    windows: Iterable[TimeWindow | tuple[float, float]],
    merge_gap: float = 0.0,
) -> list[TimeWindow]:
    """Sort, validate and merge overlapping/touching windows *per kind*.

    Union semantics within one kind: two identification (or two testing)
    windows that overlap *or* touch (``gap <= merge_gap``) become one.
    Identification and testing windows **never** merge — they may overlap
    (a testing window inside a bigger identification one is a valid
    hold-out).  The result is sorted; windows of one kind are mutually
    non-overlapping.  Invalid (empty) intervals are dropped.
    """
    items = []
    for w in windows:
        if isinstance(w, TimeWindow):
            s, e, kind = w.start, w.end, w.kind
        else:
            s, e = float(w[0]), float(w[1])
            kind = w[2] if len(w) > 2 else KIND_IDENTIFICATION
        if e > s:
            items.append(TimeWindow(s, e, kind))
    out: list[TimeWindow] = []
    for kind in (KIND_IDENTIFICATION, KIND_TESTING):
        group: list[TimeWindow] = []
        for w in sorted(x for x in items if x.kind == kind):
            if group and w.start <= group[-1].end + merge_gap:
                prev = group[-1]
                group[-1] = TimeWindow(prev.start, max(prev.end, w.end), kind)
            else:
                group.append(w)
        out.extend(group)
    out.sort()
    return out


def clip_windows(windows: list[TimeWindow], start: float, end: float) -> list[TimeWindow]:
    """Clip windows to ``[start, end]`` and drop the empty results."""
    out = []
    for w in windows:
        s, e = max(w.start, start), min(w.end, end)
        if e > s:
            out.append(TimeWindow(s, e, w.kind))
    return normalize_windows(out)


def effective_windows(
    windows: list[TimeWindow], data_start: float, data_end: float
) -> list[TimeWindow]:
    """Windows to identify on: the user windows, or the whole range if none."""
    if windows:
        return clip_windows(windows, data_start, data_end)
    if data_end > data_start:
        return [TimeWindow(data_start, data_end)]
    return []
