"""Identification session: save/load (JSON + optional embedded HDF5 data).

A session stores: raw data reference (path) or embedded copy, series meta
(role, unit, panel), user windows, pre-processing + identification settings
and the identified model (method, structure, parameters) so state round-trips
losslessly.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from sysidwb.core.importer import import_file
from sysidwb.core.series import Role, TimeSeries
from sysidwb.core.windows import TimeWindow, normalize_windows

SESSION_VERSION = 1
__all__ = [
    "SESSION_VERSION",
    "SeriesMeta",
    "ModelRecord",
    "SessionData",
    "save_session",
    "load_session",
    "session_from_series",
]


@dataclass
class SeriesMeta:
    """Persistent per-series state (the series name is the key)."""

    name: str
    role: Role = Role.UNUSED
    unit: str | None = None
    panel: int | None = None
    zones: list[str] | None = None  # inputs: output names this input heats


@dataclass
class ModelRecord:
    """Identified model, persisted so a loaded session can re-simulate."""

    method: str
    structure: dict
    params: dict[str, float]
    param_meta: dict[str, dict] = field(default_factory=dict)


@dataclass
class SessionData:
    """Everything the GUI needs to restore an identification session."""

    source: str | None = None
    source_format: str | None = None
    series: list[SeriesMeta] = field(default_factory=list)
    windows: list[TimeWindow] = field(default_factory=list)
    preprocess: dict = field(default_factory=dict)
    identify: dict = field(default_factory=dict)
    model: ModelRecord | None = None
    embedded: bool = False


class SessionError(Exception):
    """Raised on unreadable/invalid session files."""


def session_from_series(
    series: list[TimeSeries],
    panels: dict[str, int | None],
    input_map: dict[str, list[str]] | None = None,
) -> SessionData:
    """Build the series-meta part of a session from GUI state."""
    return SessionData(
        series=[
            _meta(s, panels.get(s.name), (input_map or {}).get(s.name)) for s in series
        ]
    )


def _meta(s: TimeSeries, panel: int | None, zones: list[str] | None) -> SeriesMeta:
    return SeriesMeta(
        name=s.name, role=s.role, unit=s.unit, panel=panel,
        zones=list(zones) if zones else None,
    )


# ------------------------------------------------------------------ (de)serial
def _session_to_dict(session: SessionData) -> dict:
    data = asdict(session)
    data["version"] = SESSION_VERSION
    data["windows"] = [[w.start, w.end, w.kind] for w in session.windows]
    data["series"] = [
        {**asdict(m), "role": m.role.value, "panel": m.panel} for m in session.series
    ]
    if session.model is not None:
        data["model"] = asdict(session.model)
    return data


def _session_from_dict(data: dict) -> SessionData:
    if data.get("version", 0) > SESSION_VERSION:
        raise SessionError(f"session version {data['version']} is newer than supported")
    model = None
    if data.get("model"):
        model = ModelRecord(**data["model"])
    series = [
        SeriesMeta(
            name=m["name"],
            role=Role(m.get("role", "unused")),
            unit=m.get("unit"),
            panel=m.get("panel"),
            zones=m.get("zones") or None,
        )
        for m in data.get("series", [])
    ]
    return SessionData(
        source=data.get("source"),
        source_format=data.get("source_format"),
        series=series,
        windows=normalize_windows(
            [
                TimeWindow(float(entry[0]), float(entry[1]),
                           entry[2] if len(entry) > 2 else "identification")
                for entry in data.get("windows", [])
            ]
        ),
        preprocess=data.get("preprocess", {}),
        identify=data.get("identify", {}),
        model=model,
        embedded=bool(data.get("embedded", False)),
    )


# ------------------------------------------------------------------- save/load
def save_session(
    path: str | Path,
    session: SessionData,
    series: list[TimeSeries] | None = None,
    embed: bool = False,
) -> Path:
    """Write session ``path.json`` (+ ``path.h5`` with raw data when *embed*)."""
    path = Path(path)
    session.embedded = embed
    payload = _session_to_dict(session)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    if embed and series is not None:
        _write_embedded(path.with_suffix(".h5"), series)
    return path


def _write_embedded(path: Path, series: list[TimeSeries]) -> None:
    import h5py

    with h5py.File(path, "w") as f:
        for s in series:
            grp = f.create_group(f"series/{s.name}")
            grp.create_dataset("t", data=s.t.astype(np.float64))
            grp.create_dataset("v", data=s.v.astype(np.float64))
            grp.attrs["unit"] = s.unit or ""
            grp.attrs["role"] = s.role.value


def load_session(path: str | Path) -> tuple[SessionData, list[TimeSeries] | None, list[str]]:
    """Load a session and its data.

    Returns ``(session, series, warnings)``.  ``series`` is ``None`` when no
    data could be found (missing source and no embedded copy).
    """
    path = Path(path)
    try:
        session = _session_from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise SessionError(f"{path.name}: invalid session file ({exc})") from exc
    warnings: list[str] = []
    series: list[TimeSeries] | None = None
    embedded = path.with_suffix(".h5")
    if session.embedded and embedded.exists():
        series = _read_embedded(embedded)
    elif session.source and Path(session.source).exists():
        try:
            series = import_file(session.source).series
        except Exception as exc:  # noqa: BLE001 - report any import failure
            warnings.append(f"source data could not be re-imported: {exc}")
    else:
        warnings.append(
            "raw data not found (no embedded copy, source file missing) — "
            "session metadata loaded only"
        )
    if series is not None:
        meta = {m.name: m for m in session.series}
        order = [m.name for m in session.series]
        series.sort(
            key=lambda s: order.index(s.name) if s.name in order else len(order)
        )  # preserve the session's series order (zone/panel numbering)
        for s in series:
            if s.name in meta:
                s.role = meta[s.name].role
                s.unit = meta[s.name].unit or s.unit
        unknown = [m.name for m in session.series if m.name not in {s.name for s in series}]
        warnings.extend(f"series '{n}' listed in session but not in data" for n in unknown)
    return session, series, warnings


def _read_embedded(path: Path) -> list[TimeSeries]:
    import h5py

    out: list[TimeSeries] = []
    with h5py.File(path, "r") as f:
        for name in f["series"]:
            grp = f[f"series/{name}"]
            out.append(
                TimeSeries(
                    name=name,
                    t=grp["t"][()],
                    v=grp["v"][()],
                    unit=str(grp.attrs.get("unit", "")) or None,
                    role=Role(str(grp.attrs.get("role", "unused"))),
                )
            )
    return out
