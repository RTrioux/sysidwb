"""Run logging: stdlib logging setup + JSONL record of identification runs.

Records go to the per-user application data dir (``~/.local/share/sysidwb``
on Linux, ``%APPDATA%/sysidwb`` on Windows) so fits stay reproducible.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any

__all__ = ["app_data_dir", "setup_logging", "record_run", "runs_path"]

LOG = logging.getLogger("sysidwb")


def app_data_dir() -> Path:
    """Platform application-data directory for sysidwb."""
    import os

    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif os.environ.get("XDG_DATA_HOME"):
        base = Path(os.environ["XDG_DATA_HOME"])
    else:
        base = Path.home() / ".local" / "share"
    directory = base / "sysidwb"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def runs_path() -> Path:
    """Path of the JSONL file holding one record per identification run."""
    return app_data_dir() / "identification_runs.jsonl"


def setup_logging(verbose: bool = False) -> None:
    """Configure root logging: console + rotating file in the app data dir."""
    level = logging.DEBUG if verbose else logging.INFO
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        file_handler = logging.FileHandler(app_data_dir() / "sysidwb.log")
        handlers.append(file_handler)
    except OSError:  # pragma: no cover - unwritable data dir
        pass
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


def record_run(record: dict[str, Any]) -> Path:
    """Append one identification-run record to the JSONL log; return the path."""
    path = runs_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, default=_json_default, sort_keys=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    LOG.info("identification run logged to %s", path)
    return path


def _json_default(obj: Any) -> Any:
    if isinstance(obj, dt.datetime):
        return obj.isoformat()
    import numpy as np

    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    raise TypeError(f"not JSON serializable: {type(obj)}")
