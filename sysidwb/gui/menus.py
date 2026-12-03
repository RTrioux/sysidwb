"""Menu bar, plot context menu and tool strip: assembly of the actions.

The actions themselves are defined in :mod:`sysidwb.gui.actions`; this
module puts them into menus and wires the context menu (which owns a
few menu-local actions of its own).
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMenu, QMenuBar, QToolBar, QToolButton

from sysidwb.gui.widgets import add_menu, make_action

__all__ = ["install_menus"]


def install_menus(win) -> None:
    """Build the menu bar, the plot context menu and the tool strip."""
    act = win.act
    bar: QMenuBar = win.menuBar()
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
    win.centralWidget().layout().insertWidget(0, strip)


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
        win, "&Remove selected window", win.selection.remove_selected,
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
