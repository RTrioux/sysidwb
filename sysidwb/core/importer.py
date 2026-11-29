"""File importers: influxdb-cli wide CSV, Home-Assistant long CSV, HDF5, JSON.

Every importer returns a list of :class:`TimeSeries` holding **only the actual
sampled points** (NaNs dropped, duplicates resolved by keeping the last
value) so unsynchronized signals stay unsynchronized in memory.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from sysidwb.core.series import Role, TimeSeries, drop_nonfinite

__all__ = ["ImportResult", "import_file", "guess_roles"]

TIME_COLUMNS = ("_time", "time", "timestamp", "datetime", "date", "last_changed", "last_updated")
SUFFIXES = (".csv", ".h5", ".hdf5", ".json")

BINARY_STATES = {
    "on": 1.0, "off": 0.0, "true": 1.0, "false": 0.0,
    "open": 1.0, "closed": 0.0, "home": 1.0, "away": 0.0,
}


class ImportError_(Exception):
    """Raised when a file cannot be imported."""


@dataclass
class ImportResult:
    """Outcome of an import: series plus bookkeeping for the session."""

    series: list[TimeSeries]
    path: Path
    format: str  # "wide-csv" | "long-csv" | "hdf5-pandas" | "hdf5-sysidwb" | "json"
    warnings: list[str] = field(default_factory=list)


# ----------------------------------------------------------------- detection
def _find_time_column(df: pd.DataFrame) -> str | None:
    for col in df.columns:
        if str(col).lower() in TIME_COLUMNS:
            return col
    # fall back: first column that looks like dates
    first = df.iloc[:, 0]
    if pd.api.types.is_datetime64_any_dtype(first):
        return df.columns[0]
    try:
        parsed = pd.to_datetime(first.head(20), errors="coerce", utc=True)
    except (ValueError, TypeError):
        return None
    if parsed.notna().mean() > 0.9:
        return df.columns[0]
    return None


def _to_epoch(values: pd.Series) -> np.ndarray:
    ts = pd.to_datetime(values, errors="coerce", utc=True)
    return ts.astype("int64").to_numpy(dtype=np.float64) / 1e9


def _series_from_wide(
    df: pd.DataFrame, time_col: str, warnings: list[str]
) -> list[TimeSeries]:
    """One TimeSeries per data column (NaN rows dropped)."""
    t_all = _to_epoch(df[time_col])
    out = []
    for col in df.columns:
        if col == time_col:
            continue
        name = str(col)
        short = name[:-len(".value")] if name.endswith(".value") else name
        raw = pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=np.float64)
        t, v = drop_nonfinite(t_all, raw)
        if t.size == 0:
            warnings.append(f"no numeric samples for '{short}' (column skipped)")
            continue
        out.append(TimeSeries(name=short, t=t, v=v, meta={"column": name}))
    return out


# -------------------------------------------------------------------- inputs
def _import_wide_csv(path: Path, warnings: list[str]) -> list[TimeSeries]:
    df = pd.read_csv(path)
    time_col = _find_time_column(df)
    if time_col is None:
        raise ImportError_(
            f"{path.name}: no time column found (expected one of {', '.join(TIME_COLUMNS)})"
        )
    if not pd.api.types.is_datetime64_any_dtype(df[time_col]):
        tzless = pd.to_datetime(df[time_col], errors="coerce", utc=False)
        if pd.api.types.is_datetime64_ns_dtype(tzless) and tzless.dt.tz is None:
            warnings.append("naive timestamps assumed UTC")
    return _series_from_wide(df, time_col, warnings)


def _import_long_csv(path: Path, warnings: list[str]) -> list[TimeSeries]:
    df = pd.read_csv(path)
    cols = {str(c).lower(): c for c in df.columns}
    entity = next((cols[k] for k in ("entity_id", "entity") if k in cols), None)
    state = next((cols[k] for k in ("state", "value") if k in cols), None)
    time_col = next((cols[k] for k in TIME_COLUMNS if k in cols), None)
    if not (entity and state and time_col):
        raise ImportError_(f"{path.name}: not a long CSV (entity_id/state/time columns)")
    raw = df[state].copy()
    as_str = raw.astype(str).str.strip().str.lower()
    if as_str.isin(BINARY_STATES).all():
        raw = as_str.map(BINARY_STATES)
        warnings.append("binary states mapped on=1/off=0")
    df = df.assign(**{state: pd.to_numeric(raw, errors="coerce")})
    pivot = df.pivot_table(index=time_col, columns=entity, values=state, aggfunc="last")
    pivot = pivot.reset_index()
    return _series_from_wide(pivot, time_col, warnings)


def _import_json(path: Path, warnings: list[str]) -> list[TimeSeries]:
    try:
        df = pd.read_json(path, orient="table")
    except ValueError as exc:  # not a table-orient json
        raise ImportError_(f"{path.name}: invalid JSON table ({exc})") from exc
    if isinstance(df.index.dtype, pd.DatetimeTZDtype) or "index" in str(df.index.name or ""):
        df = df.reset_index()
    time_col = _find_time_column(df)
    if time_col is None:
        raise ImportError_(f"{path.name}: no time column in JSON table")
    return _series_from_wide(df, time_col, warnings)


def _import_hdf5(path: Path, warnings: list[str]) -> list[TimeSeries]:
    import h5py

    with h5py.File(path, "r") as f:
        if "signals/t" in f:  # sysidwb layout (chunk / embedded exports)
            t = f["signals/t"][()]
            meta = json.loads(dict(f["signals"].attrs).get("meta", "{}"))
            series = []
            for name in [k for k in f["signals"].keys() if k != "t"]:
                v = f[f"signals/{name}"][()]
                tt, vv = drop_nonfinite(t, np.asarray(v, dtype=np.float64))
                if tt.size:
                    series.append(
                        TimeSeries(name=name, t=tt, v=vv, unit=meta.get("units", {}).get(name))
                    )
            return series
    try:
        df = pd.read_hdf(path, key="signals")
    except ImportError as exc:
        raise ImportError_(
            f"{path.name}: pandas-HDF5 needs PyTables (pip install tables) — {exc}"
        ) from exc
    except Exception as exc:  # wrong key / corrupted store
        raise ImportError_(f"{path.name}: cannot read HDF5 ({exc})") from exc
    time_col = _find_time_column(df)
    if time_col is None:
        raise ImportError_(f"{path.name}: no time column in HDF5 dataset")
    return _series_from_wide(df, time_col, warnings)


def import_file(path: str | Path) -> ImportResult:
    """Import any supported file into a list of raw :class:`TimeSeries`."""
    path = Path(path)
    if not path.exists():
        raise ImportError_(f"file not found: {path}")
    warnings: list[str] = []
    suffix = path.suffix.lower()
    if suffix == ".csv":
        head = path.open(encoding="utf-8", errors="replace").readline()
        if "entity_id" in head.lower():
            series, fmt = _import_long_csv(path, warnings), "long-csv"
        else:
            series, fmt = _import_wide_csv(path, warnings), "wide-csv"
    elif suffix in (".h5", ".hdf5"):
        series, fmt = _import_hdf5(path, warnings), "hdf5"
    elif suffix == ".json":
        series, fmt = _import_json(path, warnings), "json"
    else:
        raise ImportError_(f"unsupported file type: {path.suffix} (expected {SUFFIXES})")
    if not series:
        raise ImportError_(f"{path.name}: no usable time series found")
    for s in series:
        s.unit = s.unit or _guess_unit(s.name)
        s.role = guess_role(s.name)
    return ImportResult(series=series, path=path, format=fmt, warnings=warnings)


# ----------------------------------------------------------------- heuristics
def _guess_unit(name: str) -> str | None:
    low = name.lower()
    if "temp" in low:
        return "°C"
    if "power" in low or "watt" in low:
        return "W"
    return None


def guess_role(name: str) -> Role:
    """Conservative role heuristic applied on import (user can override)."""
    low = name.lower()
    if "forecast" in low or "outdoor" in low or "outside" in low or "exterior" in low:
        return Role.DISTURBANCE
    if "power" in low or "chauffage" in low:
        return Role.INPUT
    if "temp" in low:
        return Role.OUTPUT
    return Role.UNUSED


def guess_roles(series: list[TimeSeries]) -> None:
    """Apply :func:`guess_role` in place on all series."""
    for s in series:
        s.role = guess_role(s.name)
