"""File → Export identified model: JSON payload or standalone Python script."""

from __future__ import annotations

from PyQt6.QtWidgets import QFileDialog, QMessageBox

__all__ = ["export_model_dialog"]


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
