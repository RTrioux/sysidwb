"""Every QAction of the main window: definitions, shortcuts, tool logic.

Pure definitions — the menu bar, context menu and tool strip that
*assemble* these actions live in :mod:`sysidwb.gui.menus`.
"""

from __future__ import annotations

from PyQt6.QtGui import QAction, QKeySequence, QShortcut
from PyQt6.QtWidgets import QWidget

from sysidwb.core import preferences
from sysidwb.gui.widgets import make_action

__all__ = ["build_actions"]


def build_actions(win: QWidget) -> dict[str, QAction]:
    """Create every action of the main window (menus wire them later)."""
    act: dict[str, QAction] = {}
    act["import"] = make_action(
        win, "&Import data…", win._import_data, shortcut="Ctrl+I",
        tooltip="Import CSV/HDF5/JSON series",
    )
    act["open"] = make_action(
        win, "&Open session…", win.sessions.open, shortcut="Ctrl+O",
        tooltip="Load an identification session",
    )
    act["save"] = make_action(
        win, "&Save session…", win.sessions.save, shortcut="Ctrl+S",
        tooltip="Save windows, roles, settings and model",
    )
    act["export"] = make_action(
        win, "E&xport chunks…", win._export_chunks,
        tooltip="Export pre-processed chunks (CSV/HDF5)",
    )
    act["export_model"] = make_action(
        win, "Export identified &model…", win._export_model, shortcut="Ctrl+E",
        tooltip="Export the identified model (JSON or standalone Python script)",
    )
    act["import_model"] = make_action(
        win, "Im&port identified model…", win._import_model,
        tooltip="Load a previously exported model: shown in the report and "
                "simulated on the current windows",
    )
    act["quit"] = make_action(win, "E&xit", win.close)
    act["undo"] = win.model.undo_stack.createUndoAction(win, "&Undo")
    act["undo"].setShortcut(QKeySequence("Ctrl+Z"))
    act["redo"] = win.model.undo_stack.createRedoAction(win, "&Redo")
    act["redo"].setShortcut(QKeySequence("Ctrl+Y"))
    act["run"] = make_action(
        win, "&Run identification", win.runs.run, shortcut="F5",
        tooltip="Fit the model on the identification windows",
    )
    act["simulate"] = make_action(
        win, "&Simulate model", win.runs.simulate, shortcut="F6",
        tooltip="Simulate the current/imported model on the current windows "
        "(no identification run)",
    )
    act["settings"] = make_action(
        win, "S&ettings…", win._edit_settings,
        tooltip="Pre-processing and identification settings",
    )
    act["wiring"] = make_action(
        win, "Model &wiring…", win._edit_wiring,
        tooltip="Map each input to the zone(s) it heats (grey-box)",
    )

    # view / interaction tools ----------------------------------------------
    act["add_panel"] = make_action(
        win, "Add &plot panel", win._add_panel, shortcut="Ctrl+P",
        tooltip="Append a stacked plot panel",
    )
    act["remove_panel"] = make_action(
        win, "Remove plot &panel", win._remove_panel,
        tooltip="Remove the bottom panel (its series are unplotted, "
                "available again in the Panel column)",
    )
    act["reset_zoom"] = make_action(
        win, "&Reset zoom", win._reset_zoom, shortcut="Ctrl+0",
        tooltip="Fit all series horizontally",
    )
    act["select_window"] = make_action(
        win, "Select &identification window", None, checkable=True,
        tooltip="Tool: drag on the plots to draw an identification window (I). "
                "Esc, click again, or draw a window to return to pan.",
    )
    act["select_window"].setShortcut(QKeySequence("I"))
    act["select_window"].toggled.connect(
        lambda checked: win.stack.set_select_mode(checked, "identification")
    )
    act["select_test_window"] = make_action(
        win, "Select &testing window", None, checkable=True,
        tooltip="Tool: drag on the plots to draw a testing window (T) — the "
                "model is evaluated there, never trained. Esc, click again, "
                "or draw a window to return to pan.",
    )
    act["select_test_window"].setShortcut(QKeySequence("T"))
    act["select_test_window"].toggled.connect(
        lambda checked: win.stack.set_select_mode(checked, "testing")
    )
    act["zoom_in"] = make_action(
        win, "Zoom in &X", None, checkable=True,
        tooltip="Tool: drag to rubber-band the zoom range; a single click "
                "zooms 2x around the click (Ctrl++). Esc or click again to "
                "return to pan.",
    )
    act["zoom_in"].setShortcut(QKeySequence("Ctrl++"))
    act["zoom_in"].toggled.connect(win.stack.set_zoom_mode)
    act["zoom_out"] = make_action(
        win, "Zoom &out X", lambda: win.stack.zoom_out(2.0), shortcut="Ctrl+-",
        tooltip="Zoom out 2x around the current view center",
    )
    act["zoom_in_y"] = make_action(
        win, "Zoom in &Y", lambda: win.stack.zoom_y(0.5),
        tooltip="Zoom in 2x around each panel's vertical center",
    )
    act["zoom_out_y"] = make_action(
        win, "Zoom ou&t Y", lambda: win.stack.zoom_y(2.0),
        tooltip="Zoom out 2x around each panel's vertical center",
    )
    act["fit_y"] = make_action(
        win, "Fit &Y (auto)", lambda: win.stack.fit_y(),
        tooltip="Auto-fit the vertical range of every panel",
    )
    act["preferences"] = make_action(
        win, "&Preferences…", win._edit_preferences,
        tooltip="Theme, line thickness, colors (saved in the user config file)",
    )
    act["theme"] = make_action(
        win, "&Dark theme", None, checkable=True,
        tooltip="Toggle dark/light theme (persisted in preferences)",
    )
    act["theme"].setChecked(preferences.current().theme == "dark")
    act["theme"].toggled.connect(win._toggle_theme)
    act["add_cursor"] = make_action(
        win, "Add &cursor", win.selection.add_cursor, shortcut="C",
        tooltip="Add a vertical cursor across all panels showing each "
                "signal's value there; drag the line to move it (C adds "
                "at the view center, right-click adds where you clicked).",
    )
    act["remove_cursor"] = make_action(
        win, "&Remove nearest cursor", win.selection.remove_cursor,
        tooltip="Remove the cursor closest to the right-click (or view center)",
    )
    act["clear_cursors"] = make_action(
        win, "Clear &all cursors", win.selection.clear_cursors,
        tooltip="Remove every vertical cursor",
    )
    QShortcut(QKeySequence("Del"), win).activated.connect(win.selection.remove_selected)

    # the tools are mutually exclusive but each stays independently
    # *uncheckable by clicking it again* (an exclusive QActionGroup would
    # forbid that — clicking the checked tool would do nothing).
    _tools = ("select_window", "select_test_window", "zoom_in")

    def _uncheck_others(name: str):
        def handler(checked: bool) -> None:
            if checked:
                for other in _tools:
                    if other != name:
                        act[other].setChecked(False)

        return handler

    for _name in _tools:
        act[_name].toggled.connect(_uncheck_others(_name))

    def _esc_to_pan() -> None:
        for _name in _tools:
            act[_name].setChecked(False)
        win.selection.deselect_all()

    QShortcut(QKeySequence("Esc"), win).activated.connect(_esc_to_pan)
    return act
