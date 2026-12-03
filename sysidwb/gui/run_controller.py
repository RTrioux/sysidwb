""""Run identification" flow: validation, worker thread, overlay, report."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from sysidwb.core.series import Role
from sysidwb.core.session import ModelRecord
from sysidwb.gui.ident_worker import IdentWorker
from sysidwb.identify.base import IdentificationResult

__all__ = ["RunController"]


class RunController:
    """Owns the identification worker lifecycle (one run at a time)."""

    def __init__(self, window) -> None:
        self.win = window
        self.worker: IdentWorker | None = None
        self.progress: QProgressDialog | None = None

    # ------------------------------------------------------------------ checks
    def _validate(self) -> str | None:
        if not self.win.series:
            return "Import data first."
        if not [s for s in self.win.series if s.role is Role.OUTPUT]:
            return "Assign at least one output (y) series."
        used = [s.role for s in self.win.series if s.role is not Role.UNUSED]
        if not any(r in (Role.INPUT, Role.DISTURBANCE) for r in used):
            return "Assign at least one input (u) or disturbance (d) series."
        effective = self.win.model.effective()
        if not effective:
            return "No usable time window."
        if all(getattr(w, "kind", "identification") == "testing" for w in effective):
            return "All windows are marked 'testing' — mark at least one 'identification'."
        return None

    def _confirm_wiring(self) -> bool:
        """Grey-box run without an explicit wiring: warn, offer black-box.

        - explicit wiring or no input at all: proceed silently;
        - otherwise the user picks: assumed positional wiring / switch to
          the black-box ``arx`` method (which needs no wiring) / cancel.
        """
        if self.win.ident.method != "greybox-rc-output-error":
            return True
        inputs = [s.name for s in self.win.series if s.role is Role.INPUT]
        if not inputs or self.win.has_explicit_wiring():
            return True
        box = QMessageBox(self.win)
        box.setWindowTitle("No model wiring defined")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(
            "No input→zone wiring is defined. The grey-box RC model will "
            "assume the k-th input heats the k-th output (k % n_zones) — "
            "wrong for irregular declarations.\n\n"
            "Define the wiring (Identification → Model wiring…) or let the "
            "black-box method learn the input→output relations from data."
        )
        assume = box.addButton("Run assumed", QMessageBox.ButtonRole.AcceptRole)
        blackbox = box.addButton("Black-box (ARX)", QMessageBox.ButtonRole.ActionRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is blackbox:
            self.win.ident.method = "arx"
            self.win.status("method switched to arx (black-box) for this run")
            return True
        return box.clickedButton() is assume

    # ---------------------------------------------------------------- simulate
    def simulate(self) -> None:
        """Simulate the current/imported model on the current windows (no fit)."""
        if self.win.record is None:
            QMessageBox.information(
                self.win, "Simulate",
                "No model yet — run an identification (F5) or import one "
                "(File → Import identified model).",
            )
            return
        if not self.win.series:
            QMessageBox.information(
                self.win, "Simulate",
                "Import data first — the model is simulated on the loaded signals.",
            )
            return
        error = self.win.sessions.replay_model(self.win.record)
        if error:
            QMessageBox.critical(self.win, "Simulate failed", error)
            self.win.status(f"simulation failed — {error}")
            return
        self.win.status("model simulated on the current windows (no identification run)")

    # -------------------------------------------------------------------- run
    def run(self) -> None:
        """Start identification in a worker thread with visible progress."""
        if self.worker is not None:
            return
        if (error := self._validate()) is not None:
            QMessageBox.information(self.win, "Identification", error)
            return
        if not self._confirm_wiring():
            return
        self.win.act["run"].setEnabled(False)
        self.win.status("identification running…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.worker = IdentWorker(
            self.win.series,
            self.win.model.effective(),
            self.win.pre,
            self.win.ident,
            source=str(self.win.source.path) if self.win.source else "",
            input_map=self.win.input_zone_map(),
        )
        self.worker.sig_progress.connect(self._on_progress)
        self.worker.sig_done.connect(self._on_done)
        self.worker.sig_failed.connect(self._on_failed)
        self.progress = QProgressDialog("Resampling windows…", "Cancel", 0, 100, self.win)
        self.progress.setWindowTitle("Identification")
        self.progress.setWindowModality(Qt.WindowModality.WindowModal)
        self.progress.setMinimumDuration(0)  # show immediately: visible feedback
        self.progress.setAutoClose(False)
        self.progress.setValue(0)
        self.progress.show()
        self.progress.canceled.connect(self.worker.cancel)
        self.worker.start()

    def cancel_and_wait(self) -> None:
        """Called on close: request cancellation and wait for the thread."""
        if self.worker is not None:
            self.worker.cancel()
            self.worker.wait(5000)

    # ----------------------------------------------------------------- results
    def _on_progress(self, value: int, msg: str) -> None:
        if self.progress:
            self.progress.setLabelText(msg)
            self.progress.setValue(value)

    def _on_failed(self, msg: str) -> None:
        self._finish()
        QMessageBox.critical(self.win, "Identification failed", msg)

    def _on_done(self, outcome) -> None:
        self._finish()
        if outcome.cancelled:
            self.win.status("identification cancelled")
            return
        result: IdentificationResult = outcome.result
        record = ModelRecord(
            method=result.method,
            structure=result.structure,
            params={k: p.value for k, p in result.params.items()},
            param_meta={
                k: {"unit": p.unit, "description": p.description}
                for k, p in result.params.items()
            },
        )
        self.win.record = record
        self.win.last_chunks = outcome.chunks
        # overlay the testing-window simulations too (the model is only
        # evaluated there, never fitted)
        for idx, sim in outcome.validation_sims.items():
            result.sims.setdefault(idx, sim)
        self.win.report_dock.show_result(result, outcome.chunks, outcome.validation)
        self.overlay(result, outcome.chunks)
        if outcome.validation is not None and outcome.validation.per_output:
            tested = len({m.chunk_index for m in outcome.validation.per_window})
            message = (
                f"identification RMSE {result.metrics.global_rmse:.3g} | "
                f"testing RMSE {outcome.validation.global_rmse:.3g} "
                f"({tested} window(s) never trained on)"
            )
            self.win.status(message)
        elif outcome.warnings:
            self.win.status(" | ".join(outcome.warnings))
        else:
            self.win.status(
                f"identification done in {result.elapsed_s:.1f} s — "
                f"global RMSE {result.metrics.global_rmse:.3g}"
            )

    def overlay(self, result: IdentificationResult, chunks: list) -> None:
        """Overlay simulated outputs (dashed) on each output's panel.

        One segment per window: every window shows its own simulation.
        """
        self.win.stack.clear_overlays()
        for chunk in chunks:
            sim = result.sims.get(chunk.index)
            if sim is None:
                continue
            for j, out in enumerate(chunk.outputs):
                if not self.win.stack.overlay_segment(out, chunk.t, sim[:, j]):
                    result.warnings.append(f"output '{out}' is not plotted — overlay skipped")

    def _finish(self) -> None:
        self.win.act["run"].setEnabled(True)
        QApplication.restoreOverrideCursor()
        if self.progress:
            self.progress.close()
            self.progress = None
        if self.worker:
            self.worker.wait(3000)
            self.worker.deleteLater()
            self.worker = None
