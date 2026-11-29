"""Menu bar and toolbar construction: all QActions of the main window."""

from __future__ import annotations

from PyQt6.QtGui import QAction, QActionGroup, QKeySequence, QShortcut
from PyQt6.QtWidgets import QMenuBar, QToolBar

from sysidwb.gui.widgets import add_menu, make_action

__all__ = ["build_actions"]


def build_actions(win) -> dict[str, QAction]:
    """Create every action of the main window, wire menus + toolbar."""
    act: dict[str, QAction] = {}
    bar: QMenuBar = win.menuBar()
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
    act["quit"] = make_action(win, "E&xit", win.close)
    act["undo"] = win.model.undo_stack.createUndoAction(win, "&Undo")
    act["undo"].setShortcut(QKeySequence("Ctrl+Z"))
    act["redo"] = win.model.undo_stack.createRedoAction(win, "&Redo")
    act["redo"].setShortcut(QKeySequence("Ctrl+Y"))
    act["run"] = make_action(
        win, "&Run identification", win.runs.run, shortcut="F5",
        tooltip="Fit the model on the selected windows",
    )
    act["settings"] = make_action(
        win, "S&ettings…", win._edit_settings,
        tooltip="Pre-processing and identification settings",
    )

    # view / interaction tools ----------------------------------------------
    act["add_panel"] = make_action(
        win, "Add &plot panel", win._add_panel, shortcut="Ctrl+P",
        tooltip="Append a stacked plot panel",
    )
    act["reset_zoom"] = make_action(
        win, "&Reset zoom", win._reset_zoom, shortcut="Ctrl+0",
        tooltip="Fit all series horizontally",
    )
    act["select_window"] = make_action(
        win, "Select &window", None, checkable=True,
        tooltip="Tool: drag on the plots to select a time window (W). "
                "Esc or click again to return to pan.",
    )
    act["select_window"].setShortcut(QKeySequence("W"))
    act["select_window"].toggled.connect(win.stack.set_select_mode)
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
    act["theme"] = make_action(
        win, "&Dark theme", None, checkable=True,
        tooltip="Toggle dark/light theme",
    )
    act["theme"].setChecked(True)
    act["theme"].toggled.connect(win._toggle_theme)
    QShortcut(QKeySequence("Del"), win).activated.connect(win._remove_selected)
    # the two tools are mutually exclusive; Esc always returns to pan
    group = QActionGroup(win)
    group.setExclusive(True)
    group.addAction(act["select_window"])
    group.addAction(act["zoom_in"])

    def _esc_to_pan() -> None:
        act["select_window"].setChecked(False)
        act["zoom_in"].setChecked(False)

    QShortcut(QKeySequence("Esc"), win).activated.connect(_esc_to_pan)

    # menus ------------------------------------------------------------------
    add_menu(
        bar, "&File",
        [act["import"], act["open"], act["save"], "-", act["export"], "-", act["quit"]],
    )
    add_menu(bar, "&Edit", [act["undo"], act["redo"]])
    add_menu(bar, "&Identification", [act["run"], act["settings"], act["export"]])
    add_menu(
        bar, "&View",
        [
            act["select_window"], act["zoom_in"], act["zoom_out"], act["reset_zoom"],
            act["add_panel"], act["theme"], "-",
            *[win.docks[name].toggleViewAction() for name in win.docks],
        ],
    )

    # toolbar ------------------------------------------------------------------
    toolbar = QToolBar("Tools")
    toolbar.setObjectName("tools_toolbar")
    toolbar.setMovable(False)
    for action in (
        act["run"],
        None,
        act["select_window"], act["zoom_in"], act["zoom_out"], act["reset_zoom"],
        None,
        act["add_panel"], act["theme"],
    ):
        if action is None:
            toolbar.addSeparator()
        else:
            toolbar.addAction(action)
    win.addToolBar(toolbar)
    return act
