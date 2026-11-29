"""Chunk export: one file per window + a manifest (CSV/HDF5, wide format)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from sysidwb.preprocess.chunk import Chunk

__all__ = ["export_chunks"]


def export_chunks(
    chunks: list[Chunk],
    directory: str | Path,
    fmt: str = "csv",
    tz: str = "UTC",
) -> list[Path]:
    """Write one file per chunk + a ``chunks_manifest.json``; return file paths."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for chunk in chunks:
        stamp = dt.datetime.fromtimestamp(chunk.window.start, dt.UTC)
        path = directory / f"chunk_{chunk.index:02d}_{stamp.strftime('%Y%m%dT%H%M%SZ')}.{fmt}"
        if fmt == "csv":
            chunk.save_csv(path, tz)
        elif fmt in ("h5", "hdf5"):
            chunk.save_hdf5(path, tz)
        else:
            raise ValueError(f"unknown chunk export format: {fmt}")
        paths.append(path)
    manifest = [
        {
            "file": p.name,
            "window": [c.window.start, c.window.end],
            "effective_window": [c.effective_window.start, c.effective_window.end],
            "timestep_s": c.dt,
            "outputs": c.outputs,
            "inputs": c.inputs,
            "input_zones": [list(z) for z in c.input_zones],
            "disturbances": c.disturbs,
        }
        for p, c in zip(paths, chunks, strict=True)
    ]
    (directory / "chunks_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return paths
