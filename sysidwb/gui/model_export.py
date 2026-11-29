"""File → Export identified model: JSON payload or standalone Python loader."""

from __future__ import annotations

from PyQt6.QtWidgets import QFileDialog, QMessageBox

__all__ = ["export_model_dialog"]


def export_model_dialog(win) -> None:
    """Ask for a destination and write the identified model.

    JSON is the recommended interchange format; the Python option writes a
    standalone loader script that rebuilds the model without the GUI.
    """
    if win.record is None:
        QMessageBox.information(win, "Export model", "Run an identification first (F5).")
        return
    path, fmt = QFileDialog.getSaveFileName(
        win,
        "Export identified model",
        "model.json",
        "Model JSON (*.json);;Python loader script (*.py)",
    )
    if not path:
        return
    from sysidwb.identify.export import export_model_json, export_model_python, model_payload

    payload = model_payload(
        record=win.record,
        settings=win.ident,
        pre=win.pre,
        windows=win.model.effective(),
        source=str(win.source.path) if win.source else "",
    )
    writer = export_model_python if fmt.startswith("Python") else export_model_json
    out = writer(path, payload)
    win.status(f"model exported to {out}")
