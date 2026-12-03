"""Menu bar, context menu and tool strip: all QActions of the main window."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QKeySequence, QShortcut
from PyQt6.QtWidgets import QMenu, QMenuBar, QToolBar, QToolButton

from sysidwb.core import preferences
from sysidwb.gui.widgets import add_menu, make_action

__all__ = ["build_actions", "build_tool_strip", "build_context_menu"]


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
        win, "Add &cursor", win._add_cursor, shortcut="C",
        tooltip="Add a vertical cursor across all panels showing each "
                "signal's value there; drag the line to move it (C adds "
                "at the view center, right-click adds where you clicked).",
    )
    act["remove_cursor"] = make_action(
        win, "&Remove nearest cursor", win._remove_cursor,
        tooltip="Remove the cursor closest to the right-click (or view center)",
    )
    act["clear_cursors"] = make_action(
        win, "Clear &all cursors", win._clear_cursors,
        tooltip="Remove every vertical cursor",
    )
    QShortcut(QKeySequence("Del"), win).activated.connect(win._remove_selected)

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
        win._deselect_all()

    QShortcut(QKeySequence("Esc"), win).activated.connect(_esc_to_pan)

    # menus ------------------------------------------------------------------
    win.act = act  # context menu / tool strip helpers reference the actions
    add_menu(
        bar, "&File",
        [act["import"], act["open"], act["save"], "-",
         act["export"], act["export_model"], act["import_model"], "-", act["quit"]],
    )
    add_menu(bar, "&Edit", [act["undo"], act["redo"]])
    add_menu(
        bar, "&Identification",
        [act["run"], act["simulate"], act["wiring"], act["settings"],
         act["export"], act["export_model"]],
    )
    add_menu(
        bar, "&View",
        [
            act["select_window"], act["select_test_window"], act["zoom_in"],
            act["zoom_out"],
            act["zoom_in_y"], act["zoom_out_y"], act["fit_y"],
            act["reset_zoom"], act["add_panel"], act["remove_panel"], act["theme"],
            "-", act["add_cursor"], act["remove_cursor"], act["clear_cursors"], "-",
            *[win.docks[name].toggleViewAction() for name in win.docks],
        ],
    )
    add_menu(bar, "&Settings", [act["preferences"]])

    # context menu (right-click on any plot) ----------------------------------
    win.stack.set_context_menu(build_context_menu(win))

    # vertical tool strip, docked at the left of the plots ---------------------
    strip = build_tool_strip(win)
    layout = win.centralWidget().layout()
    layout.insertWidget(0, strip)
    return act


def build_tool_strip(win) -> QToolBar:
    """Narrow vertical strip of tool buttons next to the plots."""
    strip = QToolBar("Tools", win)
    strip.setObjectName("tools_strip")
    strip.setOrientation(Qt.Orientation.Vertical)
    strip.setMovable(False)
    strip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    strip.setFixedWidth(72)
    # (label, action) — buttons share the action state (checkable too)
    buttons = [
        ("Run", win.act["run"]),
        ("I", win.act["select_window"]),
        ("T", win.act["select_test_window"]),
        ("X+", win.act["zoom_in"]),
        ("X−", win.act["zoom_out"]),
        ("Y+", win.act["zoom_in_y"]),
        ("Y−", win.act["zoom_out_y"]),
        ("FitY", win.act["fit_y"]),
        ("Fit", win.act["reset_zoom"]),
        ("Panel+", win.act["add_panel"]),
        ("Panel−", win.act["remove_panel"]),
        ("Theme", win.act["theme"]),
    ]
    strip.addSeparator()
    for label, action in buttons:
        button = QToolButton(strip)
        button.setDefaultAction(action)
        button.setText(label)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        # Qt re-syncs the button text from the action on state changes;
        # re-apply the short strip label every time.
        action.changed.connect(lambda a=action, b=button, lbl=label: b.setText(lbl))
        strip.addWidget(button)
    return strip


def build_context_menu(win) -> QMenu:
    """Project-specific right-click menu for the plots."""
    menu = QMenu("Plot menu", win)

    def refresh_enabled() -> None:
        selected = win.model.selected() is not None
        win.act["remove_window"].setEnabled(selected)
        win.act["toggle_kind"].setEnabled(selected)
        window = win.model.selected()
        other = "testing" if (window and not window.is_testing) else "identification"
        win.act["toggle_kind"].setText(f"Mark as {other}")

    win.act["add_window"] = make_action(
        win, "&Add window (current view)", win._add_window_from_view,
        tooltip="Add a window covering the visible time range",
    )
    win.act["remove_window"] = make_action(
        win, "&Remove selected window", win._remove_selected,
        tooltip="Remove the selected window (or Del)",
    )
    win.act["toggle_kind"] = make_action(
        win, "Toggle identification / &testing", win._toggle_selected_kind,
        tooltip="Flip the selected window between identification and testing",
    )
    menu.aboutToShow.connect(refresh_enabled)
    menu.addAction(win.act["run"])
    menu.addSeparator()
    menu.addAction(win.act["add_window"])
    menu.addAction(win.act["remove_window"])
    menu.addAction(win.act["toggle_kind"])
    menu.addSeparator()
    menu.addAction(win.act["select_window"])
    menu.addAction(win.act["select_test_window"])
    menu.addAction(win.act["zoom_in"])
    menu.addAction(win.act["zoom_out"])
    menu.addAction(win.act["zoom_in_y"])
    menu.addAction(win.act["zoom_out_y"])
    menu.addAction(win.act["fit_y"])
    menu.addAction(win.act["reset_zoom"])
    menu.addSeparator()
    menu.addAction(win.act["add_cursor"])
    menu.addAction(win.act["remove_cursor"])
    menu.addAction(win.act["clear_cursors"])
    menu.addSeparator()
    menu.addAction(win.act["preferences"])
    return menu
