"""Session open/save, and model replay after loading a session."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QFileDialog, QMessageBox

from sysidwb.core.binding import resolve_playback_series
from sysidwb.core.importer import ImportResult
from sysidwb.core.runlog import LOG
from sysidwb.core.session import (
    ModelRecord,
    SessionData,
    load_session,
    save_session,
    session_from_series,
)
from sysidwb.identify.base import IdentificationResult, ParamInfo
from sysidwb.identify.metrics import Metrics, compute_metrics
from sysidwb.identify.registry import get_method
from sysidwb.identify.settings import settings_from_dict, settings_to_dict
from sysidwb.preprocess.chunk import build_chunks
from sysidwb.preprocess.settings import from_dict as pre_from_dict
from sysidwb.preprocess.settings import to_dict as pre_to_dict

__all__ = ["SessionIO"]


class SessionIO:
    """Reads/writes identification sessions on behalf of the main window."""

    def __init__(self, window) -> None:
        self.win = window

    # -------------------------------------------------------------------- save
    def data(self) -> SessionData:
        """Build a SessionData snapshot of the current GUI state."""
        session = session_from_series(
            self.win.series, self.win.panel_assignment(), self.win.input_zone_map()
        )
        session.source = str(self.win.source.path) if self.win.source else None
        session.source_format = self.win.source.format if self.win.source else None
        session.windows = [w.as_window for w in self.win.model.windows()]
        session.preprocess = pre_to_dict(self.win.pre)
        session.identify = settings_to_dict(self.win.ident)
        session.model = self.win.record
        return session

    def save(self) -> None:
        """File → Save session: JSON (+ optional embedded raw data)."""
        if not self.win.series:
            QMessageBox.information(self.win, "Session", "Nothing to save yet.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self.win, "Save identification session", "session.sysid.json", "Session (*.json)"
        )
        if not path:
            return
        box = QMessageBox(
            QMessageBox.Icon.Question,
            "Embed data",
            "Embed the raw data in the session (recommended for portability)?",
        )
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        embed = box.exec() == QMessageBox.StandardButton.Yes.value
        try:
            save_session(path, self.data(), self.win.series, embed=embed)
        except Exception as exc:  # noqa: BLE001 - user-facing
            QMessageBox.critical(self.win, "Save failed", str(exc))
            return
        self.win.status(f"session saved to {path}")

    # -------------------------------------------------------------------- open
    def open(self) -> None:
        """File → Open session: restore data, roles, panels, windows, settings."""
        path, _ = QFileDialog.getOpenFileName(
            self.win, "Open identification session", "", "Session (*.json);;All files (*)"
        )
        if not path:
            return
        try:
            session, series, warnings = load_session(path)
        except Exception as exc:  # noqa: BLE001 - user-facing
            QMessageBox.critical(self.win, "Open failed", str(exc))
            return
        self.win.pre = pre_from_dict(session.preprocess)
        self.win.ident = settings_from_dict(session.identify)
        self.win.record = session.model
        if series is not None:
            source = (
                Path(session.source)
                if session.source and Path(session.source).exists()
                else Path(path)
            )
            self.win.apply_import(
                ImportResult(series, source, session.source_format or "embedded")
            )
            self.win.restore_input_map(
                {m.name: (m.zones or []) for m in session.series}
            )
            for w in session.windows:
                self.win.model.add(w.start, w.end, w.kind)
            if session.model is not None:
                error = self.replay_model(session.model)
                if error:
                    warnings = warnings + [f"model replay failed: {error}"]
        self.win.status("session loaded" + (" | " + "; ".join(warnings) if warnings else ""))

    # ------------------------------------------------------------------ replay
    def replay_model(self, record: ModelRecord) -> str | None:
        """Re-simulate the stored model on the current windows.

        The model's recorded channel names bind it to the loaded series
        (roles ignored); legacy exports fall back to the current roles.
        Returns an error message, or ``None`` on success.  On failure the
        parameters are still shown in the report (partial result).
        """
        stack = self.win.stack
        try:
            spec = get_method(record.method)
            model = spec.rebuild(record.structure, record.params)
            playback_series, notes = resolve_playback_series(
                record.structure, self.win.series
            )
            build = build_chunks(
                playback_series, self.win.model.effective(), self.win.pre,
                input_map=self.win.input_zone_map(),
            )
            sims = {
                c.index: model.simulate(c.y_matrix()[0], c.u_matrix(), c.d_matrix(), c.t)
                for c in build.chunks
            }
            result = IdentificationResult(
                method=record.method,
                model=model,
                metrics=compute_metrics(build.chunks, sims),
                sims=sims,
                params=model.params,
                structure=record.structure,
                warnings=list(build.warnings) + notes + [
                    f"model replayed on {len(build.chunks)} window(s) of the "
                    "current data — metrics recomputed, not from the original fit"
                ],
            )
            self.win.last_chunks = build.chunks
            self.win.report_dock.show_result(result, build.chunks)
            stack.clear_overlays()
            for chunk in build.chunks:
                sim = sims.get(chunk.index)
                if sim is None:
                    continue
                for j, out in enumerate(chunk.outputs):
                    stack.overlay_segment(out, chunk.t, sim[:, j])
            return None
        except Exception as exc:  # noqa: BLE001 - partial session is still useful
            LOG.warning("model replay failed: %s", exc)
            self.win.status(f"model replay failed ({exc}) — parameters shown in report only")
            partial = IdentificationResult(
                method=record.method,
                model=None,
                metrics=Metrics(),
                params={
                    k: ParamInfo(v, m.get("unit", ""), m.get("description", ""))
                    for k, v in record.params.items()
                    for m in [record.param_meta.get(k, {})]
                },
                structure=record.structure,
            )
            self.win.report_dock.show_result(partial)
            return str(exc)
