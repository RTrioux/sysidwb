"""Chunk: one pre-processed window — contiguous, gap-free, uniform grid."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from sysidwb.core.series import Role, TimeSeries, make_grid
from sysidwb.core.windows import TimeWindow
from sysidwb.preprocess.cut import slice_window
from sysidwb.preprocess.settings import NanPolicy, PreprocessSettings

__all__ = ["Chunk", "BuildResult", "build_chunks"]


@dataclass
class Chunk:
    """Resampled arrays for one window: ``t`` plus y/u/d keyed by series name.

    ``window`` is the user-requested window; after leading-NaN trimming the
    effective chunk span is ``self.t`` (see :attr:`effective_window`).
    """

    index: int
    window: TimeWindow
    dt: float
    t: np.ndarray
    y: dict[str, np.ndarray]
    u: dict[str, np.ndarray]
    d: dict[str, np.ndarray]
    roles: dict[str, Role]
    source: str = ""
    outputs: list[str] = field(default_factory=list)
    inputs: list[str] = field(default_factory=list)
    disturbs: list[str] = field(default_factory=list)
    input_zones: tuple[tuple[int, ...], ...] = ()  # input k -> zone indices

    def __post_init__(self) -> None:
        self.outputs = self.outputs or list(self.y)
        self.inputs = self.inputs or list(self.u)
        self.disturbs = self.disturbs or list(self.d)

    @property
    def n(self) -> int:
        """Number of grid samples."""
        return self.t.size

    @property
    def names(self) -> list[str]:
        """All signal names in y/u/d order."""
        return self.outputs + self.inputs + self.disturbs

    @property
    def effective_window(self) -> TimeWindow:
        """Window actually covered by ``t`` (post-trimming)."""
        return TimeWindow(float(self.t[0]), float(self.t[-1]))

    def column(self, name: str) -> np.ndarray:
        """Return the resampled array for signal ``name``."""
        return {**self.y, **self.u, **self.d}[name]

    def y_matrix(self) -> np.ndarray:
        """Outputs as ``(n, ny)`` array, columns in ``self.outputs`` order."""
        return np.column_stack([self.y[k] for k in self.outputs])

    def u_matrix(self) -> np.ndarray:
        """Inputs as ``(n, nu)`` array (shape ``(n, 0)`` when no input)."""
        return (
            np.column_stack([self.u[k] for k in self.inputs])
            if self.inputs
            else np.empty((self.n, 0))
        )

    def d_matrix(self) -> np.ndarray:
        """Disturbances as ``(n, nd)`` array, columns in ``self.disturbs`` order.

        Shape ``(n, 0)`` when no disturbance is assigned (the RC model then
        fits an *adiabatic* network without an outdoor term).
        """
        return (
            np.column_stack([self.d[k] for k in self.disturbs])
            if self.disturbs
            else np.empty((self.n, 0))
        )

    # ------------------------------------------------------------------ export
    def _times(self, tz: str) -> list[str]:
        zone = ZoneInfo(tz)
        return [dt.datetime.fromtimestamp(t, zone).isoformat() for t in self.t]

    def save_csv(self, path: Path, tz: str = "UTC") -> None:
        """Write the chunk as influxdb-cli-style wide CSV (``_time`` first)."""
        import pandas as pd

        path.parent.mkdir(parents=True, exist_ok=True)
        frame = pd.DataFrame({"_time": self._times(tz)})
        for name in self.names:
            frame[name] = self.column(name).astype(np.float64)
        frame.to_csv(path, index=False)

    def save_hdf5(self, path: Path, tz: str = "UTC") -> None:
        """Write the chunk as HDF5 (h5py layout: wide columns + metadata)."""
        import h5py

        path.parent.mkdir(parents=True, exist_ok=True)
        meta = {
            "index": self.index,
            "window": [self.window.start, self.window.end],
            "effective_window": [self.effective_window.start, self.effective_window.end],
            "dt": self.dt,
            "tz": tz,
            "roles": {k: r.value for k, r in self.roles.items()},
            "outputs": self.outputs,
            "inputs": self.inputs,
            "input_zones": [list(z) for z in self.input_zones],
            "disturbs": self.disturbs,
            "source": self.source,
        }
        with h5py.File(path, "w") as f:
            grp = f.create_group("signals")
            grp.create_dataset("t", data=self.t.astype(np.float64))
            for name in self.names:
                grp.create_dataset(name, data=self.column(name).astype(np.float64))
            grp.attrs["meta"] = json.dumps(meta)


@dataclass
class BuildResult:
    """Outcome of pipeline 2."""

    chunks: list[Chunk]
    warnings: list[str]
    skipped: dict[int, str]  # window index -> reason


def _resolve_wiring(
    inputs: list[str], outputs: list[str], input_map: dict[str, list[str]] | None,
    warnings: list[str],
) -> tuple[tuple[tuple[int, ...], ...], list[str]]:
    """Resolve the user's input->zone map to indices (one per input).

    Missing/unknown targets fall back to the positional default
    (input ``k`` -> zone ``k % n_zones``) with a warning.
    """
    wiring: list[tuple[int, ...]] = []
    bad: set[str] = set()
    for k, name in enumerate(inputs):
        targets = (input_map or {}).get(name) or []
        zones = tuple(outputs.index(t) for t in targets if t in outputs)
        bad.update(t for t in targets if t not in outputs)
        wiring.append(zones or (k % len(outputs),) if outputs else ())
    if bad:
        warnings.append(
            "wiring map targets not assigned as outputs: "
            + ", ".join(sorted(bad))
            + " — those inputs fall back to positional wiring"
        )
    return tuple(wiring), sorted(bad)


def build_chunks(
    series: list[TimeSeries],
    windows: list[TimeWindow],
    settings: PreprocessSettings,
    source: str = "",
    input_map: dict[str, list[str]] | None = None,
) -> BuildResult:
    """Build one :class:`Chunk` per window (ZOH resample on a uniform grid).

    Series with role UNUSED are ignored.  Windows whose data is unusable
    (a signal never sampled inside) are skipped with a reason.
    ``input_map``: input series name -> output series names it heats
    (empty/unset entries default to positional wiring).
    """
    used = [s for s in series if s.role is not Role.UNUSED]
    outputs = [s.name for s in series if s.role is Role.OUTPUT]
    inputs = [s.name for s in series if s.role is Role.INPUT]
    disturbs = [s.name for s in series if s.role is Role.DISTURBANCE]
    warnings: list[str] = []
    if not outputs:
        return BuildResult([], ["no output (y) series assigned"], {})
    wiring, _bad = _resolve_wiring(inputs, outputs, input_map, warnings)

    roles = {s.name: s.role for s in used}
    chunks: list[Chunk] = []
    skipped: dict[int, str] = {}
    dt = settings.timestep_s
    for i, w in enumerate(windows):
        arrays: dict[str, np.ndarray] = {}
        absent: list[str] = []
        grid = make_grid(w.start, w.end, dt)
        for s in used:
            sl = slice_window(s, w)
            if sl is None or not sl.has_data:
                absent.append(s.name)
                continue
            arrays[s.name] = sl.zoh_at(grid)
        absent += [n for n, a in arrays.items() if not np.isfinite(a).any()]
        if absent:
            skipped[i] = f"signals never sampled in window: {', '.join(sorted(set(absent)))}"
            continue
        if settings.nan_policy is NanPolicy.TRIM_LEADING:
            stack = np.column_stack([arrays[n] for n in arrays])
            finite_rows = np.isfinite(stack).all(axis=1)
            if not finite_rows.any():
                skipped[i] = "no grid row has values for every signal"
                continue
            first = int(np.flatnonzero(finite_rows)[0])
            if first > 0:
                arrays = {n: a[first:] for n, a in arrays.items()}
                grid = grid[first:]
                warnings.append(
                    f"window {i}: trimmed {first} leading sample(s) with missing data"
                )
        chunks.append(
            Chunk(
                index=i,
                window=w,
                dt=dt,
                t=grid,
                y={n: arrays[n] for n in outputs},
                u={n: arrays[n] for n in inputs},
                d={n: arrays[n] for n in disturbs},
                roles=roles,
                source=source,
                outputs=outputs,
                inputs=inputs,
                disturbs=disturbs,
                input_zones=wiring,
            )
        )
    if not chunks and windows:
        warnings.append("no usable window — check roles and window bounds")
    return BuildResult(chunks, warnings, skipped)

