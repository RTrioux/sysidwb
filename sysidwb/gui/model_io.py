"""File → Export / Import identified model (JSON payload, standalone .py)."""

from __future__ import annotations

from PyQt6.QtWidgets import QFileDialog, QMessageBox

__all__ = ["export_model_dialog", "import_model_dialog", "import_model_from", "is_model_file"]


def export_model_dialog(win) -> None:
    """Ask for a destination and write the identified model.

    JSON is the recommended interchange format; the Python option writes a
    standalone numpy-only script (no sysidwb import) embedding the model
    and the training data, with a comparison ``main()``.
    """
    if win.record is None:
        QMessageBox.information(win, "Export model", "Run an identification first (F5).")
        return
    path, fmt = QFileDialog.getSaveFileName(
        win,
        "Export identified model",
        "model.json",
        "Model JSON (*.json);;Standalone Python (*.py)",
    )
    if not path:
        return
    from sysidwb.identify.export import export_model_json, model_payload
    from sysidwb.identify.export_py import export_model_python
    from sysidwb.identify.registry import get_method

    payload = model_payload(
        record=win.record,
        settings=win.ident,
        pre=win.pre,
        windows=win.model.effective(),
        source=str(win.source.path) if win.source else "",
    )
    if fmt.startswith("Standalone"):
        model = get_method(win.record.method).rebuild(
            win.record.structure, win.record.params
        )
        out = export_model_python(
            path, payload, model, chunks=win.last_chunks, dt=win.pre.timestep_s
        )
    else:
        out = export_model_json(path, payload)
    win.status(f"model exported to {out}")


def is_model_file(path: str) -> bool:
    """True if ``path`` is an exported sysidwb model JSON (cheap sniff)."""
    import json as _json

    if not str(path).lower().endswith(".json"):
        return False
    try:
        with open(path, encoding="utf-8") as fh:
            return _json.load(fh).get("format") == "sysidwb-model"
    except (OSError, ValueError):
        return False


def import_model_dialog(win) -> None:
    """File → Import identified model: pick a file, then :func:`import_model_from`."""
    from PyQt6.QtWidgets import QFileDialog

    path, _ = QFileDialog.getOpenFileName(
        win, "Import identified model", "", "Model JSON (*.json);;All files (*)"
    )
    if path:
        import_model_from(win, path)


def import_model_from(win, path: str) -> None:
    """Load a previously exported model from ``path``.

    Restores the model (method, structure, parameters), shows it in the
    report and — when data and windows are available — re-simulates it on
    the *current* data (same path as session replay).  Identification and
    pre-processing settings are left untouched; a session load remains the
    way to restore the full context.
    """
    from PyQt6.QtWidgets import QMessageBox

    from sysidwb.identify.export import load_model_json
    from sysidwb.identify.registry import UnknownMethodError, available_methods, get_method

    try:
        record = load_model_json(path)
        get_method(record.method)  # unknown method fails here, with a clear message
    except UnknownMethodError as exc:
        QMessageBox.critical(
            win,
            "Import failed",
            f"{exc}.\nAvailable methods: "
            + ", ".join(m.name for m in available_methods()),
        )
        return
    except Exception as exc:  # noqa: BLE001 - user-facing
        QMessageBox.critical(win, "Import failed", str(exc))
        return

    win.record = record
    if not win.series:
        win.status(
            "model imported (parameters in the report) — import data "
            "to simulate and overlay it"
        )
        win.report_dock.show_result(_imported_result(record))
        return
    error = win.sessions.replay_model(record)
    if error:
        win.report_dock.show_result(_imported_result(record))
        win.status(f"model imported, but the simulation failed — {error}")
        return
    win.status(
        f"model imported: {record.method} ({len(record.params)} parameters) — "
        "simulated on the current windows (metrics recomputed)"
    )


def _imported_result(record) -> object:
    """Params-only report entry (no data loaded / no replay possible)."""
    from sysidwb.identify.base import IdentificationResult, ParamInfo
    from sysidwb.identify.metrics import Metrics

    return IdentificationResult(
        method=record.method,
        model=None,
        metrics=Metrics(),
        params={
            k: ParamInfo(v, m.get("unit", ""), m.get("description", ""))
            for k, v in record.params.items()
            for m in [record.param_meta.get(k, {})]
        },
        structure=record.structure,
        warnings=["model imported — load data to simulate and overlay it"],
    )
