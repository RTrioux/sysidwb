"""Main window: menus, docks, plots, actions — the pipeline-1 conductor."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import QFileDialog, QHBoxLayout, QMainWindow, QMessageBox, QWidget

from sysidwb.core.importer import ImportResult, import_file
from sysidwb.core.series import Role, TimeSeries
from sysidwb.core.session import ModelRecord
from sysidwb.gui.dialogs import ExportChunksDialog, SettingsDialog
from sysidwb.gui.icon import app_icon
from sysidwb.gui.plot_stack import PlotStack
from sysidwb.gui.report_dock import ReportDock
from sysidwb.gui.run_controller import RunController
from sysidwb.gui.series_list import NEW_PANEL, SeriesDock
from sysidwb.gui.session_io import SessionIO
from sysidwb.gui.theme import apply_theme
from sysidwb.gui.widgets import make_dock
from sysidwb.gui.window_dock import WindowDock
from sysidwb.gui.window_manager import WindowsModel
from sysidwb.gui.window_view import WindowOverlay
from sysidwb.gui.wiring import Wiring
from sysidwb.identify.settings import IdentifySettings
from sysidwb.preprocess.chunk import build_chunks
from sysidwb.preprocess.settings import PreprocessSettings

__all__ = ["MainWindow"]


class MainWindow(QMainWindow):
    """SysID Workbench main window (menus, docks, stacked plots)."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("SysID Workbench")
        self.setWindowIcon(app_icon())
        self.resize(1400, 900)

        # state -----------------------------------------------------------
        self.series: list[TimeSeries] = []
        self.source: ImportResult | None = None
        self._panels: dict[str, int | None] = {}
        self.wiring = Wiring()  # input -> heated output zone(s)
        self.pre = PreprocessSettings()
        self.ident = IdentifySettings()
        self.record: ModelRecord | None = None
        self.last_chunks: list = []

        # gui -----------------------------------------------------------
        self.stack = PlotStack()
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.stack)
        self.setCentralWidget(container)
        self.model = WindowsModel(self)
        self.overlay = WindowOverlay(self.stack, self.model, self)
        self.series_dock = SeriesDock()
        self.window_dock = WindowDock(self.model, self.pre.timezone)
        self.report_dock = ReportDock()
        self.runs = RunController(self)
        self.sessions = SessionIO(self)
        self.docks = {}
        for title, dock, area in (
            ("Signals & roles", self.series_dock, Qt.DockWidgetArea.LeftDockWidgetArea),
            ("Time windows", self.window_dock, Qt.DockWidgetArea.BottomDockWidgetArea),
            ("Identification report", self.report_dock, Qt.DockWidgetArea.BottomDockWidgetArea),
        ):
            qdock = make_dock(title, dock)
            self.addDockWidget(area, qdock)
            self.docks[dock.__class__.__name__] = qdock

        self._build_actions()
        self.window_dock.attach_tool_action(self.act["select_window"])
        self.window_dock.attach_tool_action(self.act["select_test_window"])
        self._connect()
        self.status("Import data (Ctrl+I) to get started.")

    # -------------------------------------------------------------- attributes
    def status(self, msg: str) -> None:
        """Status bar + log."""
        self.statusBar().showMessage(msg, 15000)

    def panel_assignment(self) -> dict[str, int | None]:
        """Series -> panel index (None = not plotted)."""
        return dict(self._panels)

    # ------------------------------------------------------------------ wiring
    def _connect(self) -> None:
        self.series_dock.sig_role_changed.connect(self._on_role_changed)
        self.series_dock.sig_panel_changed.connect(self._on_panel_changed)
        self.window_dock.sig_add_from_view.connect(self._add_window_from_view)
        self.window_dock.sig_toggle_kind.connect(self.model.toggle_kind)
        self.window_dock.sig_remove_selected.connect(self._remove_selected)
        self.window_dock.sig_clear_all.connect(self.model.clear)
        self.window_dock.sig_zoom_to.connect(self.stack.set_x_range)
        # one selection at a time: window XOR cursor; empty click clears both
        self.stack.sig_deselect.connect(self._deselect_all)
        self.stack.cursors.sig_selection_changed.connect(self._on_cursor_selected)
        self.model.sig_selection_changed.connect(self._on_window_selected)
        # after drawing a window, leave the window-add mode (back to pan)
        self.stack.sig_draw_finished.connect(self._on_window_drawn)

    # -------------------------------------------------------------- selection
    def _deselect_all(self) -> None:
        """Clear every selection (windows and cursors)."""
        self.model.select(None)
        self.stack.cursors.select(None)

    def _on_cursor_selected(self, cursor) -> None:
        if cursor is not None:
            self.model.select(None)

    def _on_window_selected(self, window) -> None:
        if window is not None:
            self.stack.cursors.select(None)

    def _build_actions(self) -> None:
        from sysidwb.gui.menus import build_actions

        self.act = build_actions(self)

    # ------------------------------------------------------------------ import
    def _import_data(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import data", "", "Data (*.csv *.h5 *.hdf5 *.json);;All files (*)"
        )
        if not path:
            return
        # a model export picked in the data import becomes a model import
        from sysidwb.gui.model_io import import_model_from, is_model_file

        if is_model_file(path):
            import_model_from(self, path)
            return
        try:
            result = import_file(path)
        except Exception as exc:  # noqa: BLE001 - user-facing
            QMessageBox.critical(self, "Import failed", str(exc))
            return
        if self.series and QMessageBox.question(
            self, "Replace data", "Replace the current dataset?"
        ) != QMessageBox.StandardButton.Yes:
            return
        self.apply_import(result)

    def apply_import(self, result: ImportResult) -> None:
        """Replace the dataset, plot each series in a new panel, reset state."""
        self.source = result
        self.series = result.series
        self._panels = {}
        self.wiring.reset()
        self.record = None
        self.last_chunks = []
        self.stack.remove_all_panels()
        for s in self.series:
            index = len(self.stack.panels)
            self.stack.add_panel(self.pre.timezone)
            self.stack.add_series(index, s)
            self._panels[s.name] = index
        self.series_dock.set_series(self.series)
        self.series_dock.set_panel_options(len(self.stack.panels), self._panels)
        if self.series:
            self.model.set_data_range(min(s.t_start for s in self.series),
                                      max(s.t_end for s in self.series))
        self.model.clear()
        self.model.undo_stack.clear()
        self.report_dock.show_result(None)
        self._reset_zoom()
        msg = f"imported {len(self.series)} series ({result.format}) — assign roles in the dock"
        if result.warnings:
            msg += " | " + "; ".join(result.warnings)
        self.status(msg)

    # -------------------------------------------------------- roles and panels
    def _on_role_changed(self, name: str, role: Role) -> None:
        s = self._series(name)
        if s is not None:
            s.role = role
            self.stack.rename_series(s)

    def _on_panel_changed(self, name: str, spec: object) -> None:
        s = self._series(name)
        if s is None:
            return
        if spec is NEW_PANEL:
            self._panels[name] = len(self.stack.panels)
            self.stack.add_panel(self.pre.timezone)
        elif spec is None:
            self.stack.remove_series(name)
            self._panels[name] = None
        else:
            self._panels[name] = int(spec)
            self.stack.move_series(name, self._panels[name], s)
        self.series_dock.set_panel_options(len(self.stack.panels), self._panels)

    def _series(self, name: str) -> TimeSeries | None:
        return next((s for s in self.series if s.name == name), None)

    def _on_window_drawn(self, x0: float, x1: float) -> None:
        """A window drawn with a select tool: return to pan right after."""
        if abs(x1 - x0) <= 0:
            return  # degenerate drag: no window was added
        for key in ("select_window", "select_test_window"):
            self.act[key].setChecked(False)

    # ------------------------------------------------------------- model wiring
    def _edit_wiring(self) -> None:
        """Identification → Model wiring…: map each input to the zone(s) it heats."""
        if self.wiring.edit(self.series, self):
            mapped = sum(1 for v in self.wiring.mapping().values() if v)
            self.status(
                f"wiring updated: {mapped} input(s) mapped — "
                "unmapped inputs use positional wiring (k-th input → k-th output)"
            )

    def input_zone_map(self) -> dict[str, list[str]]:
        """Explicit wiring: input name -> output names it heats (non-empty)."""
        return self.wiring.mapping()

    def has_explicit_wiring(self) -> bool:
        """True when at least one input has a user-defined zone map."""
        return self.wiring.has_explicit(self.series)

    def restore_input_map(self, mapping: dict[str, list[str]]) -> None:
        """Restore the wiring from a loaded session."""
        self.wiring.restore(mapping)

    # ------------------------------------------------------------------ windows
    def _add_window_from_view(self, kind: str = "identification") -> None:
        """Window-dock buttons: add an identification or testing window."""
        if self.stack.panels and self.series:
            start, end = self.stack.panels[0].item.getViewBox().viewRange()[0]
            self.model.add(min(start, end), max(start, end), kind)
            if kind == "testing":
                self.status("testing window added — the model will be evaluated "
                            "there, never trained on it")

    def _remove_selected(self) -> None:
        """Del: remove the selected object — a cursor, or a window."""
        selected_cursor = self.stack.cursors.selected
        if selected_cursor is not None:
            self.stack.cursors.remove(selected_cursor)
            self.status("cursor removed")
            return
        sel = self.model.selected()
        if sel is not None:
            self.model.remove(sel.id)
        else:
            self.status("Select an object first — click a window or a cursor "
                        "(Del removes it).")

    # ----------------------------------------------------------------- cursors
    def _add_cursor(self) -> None:
        """Context menu / C: add a vertical data cursor (readouts on all panels)."""
        x = self.stack.menu_x() or self.stack.view_center_x()
        if x is None:
            self.status("Import data first — cursors read the plotted signals.")
            return
        self.stack.cursors.add(x)
        self.status(
            "cursor added (selected) — drag the line to move it everywhere; "
            "Del removes it, Esc or a click elsewhere deselects it"
        )

    def _remove_cursor(self) -> None:
        x = self.stack.menu_x() or self.stack.view_center_x()
        if x is None or not self.stack.cursors.remove_nearest(x):
            self.status("No cursor to remove — add one with C or the right-click menu.")
        else:
            self.status("cursor removed")

    def _clear_cursors(self) -> None:
        n = self.stack.cursors.clear()
        self.status("cursors cleared" if n else "no cursor to clear")

    def _toggle_selected_kind(self) -> None:
        """Context menu (plot/table): flip the selected window's kind."""
        sel = self.model.selected()
        if sel is not None:
            self.model.toggle_kind(sel.id)
        else:
            self.status("Select a window first (click a region or a table row).")

    # ------------------------------------------------------------ chunks export
    def _export_chunks(self) -> None:
        if not self.series:
            QMessageBox.information(self, "Export chunks", "Import data first.")
            return
        dlg = ExportChunksDialog(self.pre, self)
        if dlg.exec() != ExportChunksDialog.DialogCode.Accepted.value:
            return
        directory, fmt = dlg.config()
        build = build_chunks(self.series, self.model.effective(), self.pre)
        if not build.chunks:
            QMessageBox.warning(
                self, "Export chunks", "No usable chunk — check roles and windows."
            )
            return
        from sysidwb.pipeline import export_chunks

        paths = export_chunks(build.chunks, directory, fmt, self.pre.timezone)
        self.status(f"exported {len(paths)} chunk(s) to {directory}")

    def _export_model(self) -> None:
        """File → Export identified model (JSON or standalone Python script)."""
        from sysidwb.gui.model_io import export_model_dialog

        export_model_dialog(self)

    def _import_model(self) -> None:
        """File → Import identified model (previously exported JSON)."""
        from sysidwb.gui.model_io import import_model_dialog

        import_model_dialog(self)

    # ------------------------------------------------------------------ settings
    def _edit_settings(self) -> None:
        dlg = SettingsDialog(self.pre, self.ident, self.model.windows(), self)
        if dlg.exec() != SettingsDialog.DialogCode.Accepted.value:
            return
        self.pre = dlg.pre_settings()
        self.ident = dlg.identify_settings()
        self.stack.set_timezone(self.pre.timezone)
        self.window_dock.set_timezone(self.pre.timezone)
        self.report_dock.set_timezone(self.pre.timezone)
        self.status(f"settings: timestep {self.pre.timestep_label}, tz {self.pre.timezone}, "
                    f"method {self.ident.method}")

    # ------------------------------------------------------------------ settings
    def _edit_preferences(self) -> None:
        """Settings → Preferences: theme, line width, colors (persisted)."""
        from PyQt6.QtWidgets import QApplication

        from sysidwb.core import preferences as prefs_mod
        from sysidwb.gui.preferences_dialog import PreferencesDialog

        dialog = PreferencesDialog(self)
        if dialog.exec() != PreferencesDialog.DialogCode.Accepted.value:
            return
        prefs = dialog.result_prefs()
        prefs_mod.set_current(prefs)
        prefs_mod.save(prefs)
        apply_theme(QApplication.instance(), prefs.theme == "dark")
        self.act["theme"].setChecked(prefs.theme == "dark")
        self.series_dock.refresh_role_colors()
        self.stack.refresh_style()
        self.overlay.sync_windows(self.model.windows())  # restyle regions
        self.status(f"preferences saved to {prefs_mod.save(prefs)}")

    def _toggle_theme(self, dark: bool) -> None:
        from PyQt6.QtWidgets import QApplication

        from sysidwb.core import preferences as prefs_mod

        apply_theme(QApplication.instance(), dark)
        self.window_dock.refresh(self.model.windows())
        self.series_dock.refresh_role_colors()
        prefs = prefs_mod.current()
        prefs.theme = "dark" if dark else "light"
        prefs_mod.set_current(prefs)
        prefs_mod.save(prefs)

    # --------------------------------------------------------------------- view
    def _add_panel(self) -> None:
        self.stack.add_panel(self.pre.timezone)
        self.series_dock.set_panel_options(len(self.stack.panels), self._panels)

    def _remove_panel(self) -> None:
        """Remove the bottom panel; its series go back to "not plotted"."""
        if not self.stack.panels:
            self.status("No panel to remove.")
            return
        removed = self.stack.remove_last_panel()
        for name in removed:
            self._panels[name] = None
        self.series_dock.set_panel_options(len(self.stack.panels), self._panels)
        self.status(f"removed panel ({len(removed)} series unplotted — "
                    "re-assign them in the Panel column)")

    def _reset_zoom(self) -> None:
        if self.series:
            self.stack.reset_zoom((min(s.t_start for s in self.series),
                                   max(s.t_end for s in self.series)))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt API)
        self.runs.cancel_and_wait()
        super().closeEvent(event)
