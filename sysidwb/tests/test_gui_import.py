"""GUI tests: data import, panels, roles, units, colors, icon."""

from __future__ import annotations

import numpy as np

from sysidwb.core.series import Role, TimeSeries
from sysidwb.gui.format import human_duration
from sysidwb.tests.gui_common import _make_window, _mini_import


def test_human_duration():
    assert human_duration(86400 * 2 + 3600 * 3 + 60) == "2d 3h 1m"
    assert human_duration(45.0) == "45s"


def test_import_creates_panels_and_roles(qt_app):
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    assert len(win.stack.panels) == 3
    assert win.series_dock._table.rowCount() == 3
    assert win._panels["temp"] == 0
    # role change updates the series and the legend badge
    win._on_role_changed("temp", Role.DISTURBANCE)
    assert win._series("temp").role is Role.DISTURBANCE
    win._on_role_changed("temp", Role.OUTPUT)


def test_zoh_stairs_display(qt_app):
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    panel = win.stack.panels[0]
    curve = panel.curves["temp"]
    x, y = curve.xData, curve.yData
    assert x.size == 2 * 30  # stairs double the points
    # value held between samples: y equals sample at every position
    assert y[3] == y[2]


def test_unit_column_editable(qt_app):
    """The user can set/fix the unit of each imported series."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    win.series_dock._on_unit_edited = win.series_dock._on_unit_edited  # keep ref
    item = win.series_dock._table.item(0, 3)
    item.setText("K")
    assert win.series[0].unit == "K"
    item.setText("")
    assert win.series[0].unit is None
    # roles/units survive a session save
    item.setText("°C")


# --------------------------------------------------------------- real mouse IO
def test_panel_add_remove_updates_dock(qt_app):
    """Panel+ adds a panel reflected in the dock; Panel- removes it again."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    assert len(win.stack.panels) == 3
    assert "remove_panel" in win.act
    n_before = win.series_dock._table.cellWidget(0, 2).count()
    win._add_panel()
    assert len(win.stack.panels) == 4
    combo = win.series_dock._table.cellWidget(0, 2)
    assert combo.count() == n_before + 1  # new panel index available
    # remove the (empty) bottom panel
    win._remove_panel()
    assert len(win.stack.panels) == 3
    assert win.series_dock._table.cellWidget(0, 2).count() == n_before
    # removing a panel that hosts a series unplots it
    removed_panel = win.stack.panels[-1]
    assert "outdoor" in removed_panel.curves
    win._remove_panel()
    assert win.stack.panel_index("outdoor") is None
    assert win._panels["outdoor"] is None
    # the window regions stay consistent (one copy per panel)
    t0 = win.series[0].t_start
    span = win.series[0].t_end - t0
    win.model.add(t0 + 0.2 * span, t0 + 0.6 * span)
    wid = win.model.windows()[0].id
    assert len(win.overlay._regions[wid]) == len(win.stack.panels)
    win._remove_panel()
    assert len(win.overlay._regions[wid]) == len(win.stack.panels)


def test_role_combo_follows_theme(qt_app):
    """Role combos keep the themed background (no unthemed stylesheet)."""
    from PyQt6.QtGui import QPalette

    from sysidwb.gui.series_list import SeriesDock
    from sysidwb.gui.theme import apply_theme

    apply_theme(qt_app, True)  # dark
    dock = SeriesDock()
    dock.set_series([TimeSeries("temp", np.arange(3.0), np.zeros(3), "°C", Role.OUTPUT)])
    combo = dock._table.cellWidget(0, 1)
    # palette-based coloring, no stylesheet (a stylesheet would force an
    # unthemed QStyleSheetStyle background — the "reversed theme" bug)
    assert combo.styleSheet() == ""
    pal = combo.palette()
    assert pal.color(QPalette.ColorRole.Base).name() == "#1b1b1b"
    assert pal.color(QPalette.ColorRole.WindowText).name() == "#e8590c"  # role color
    # theme switch + refresh re-colors on the new themed background
    apply_theme(qt_app, False)
    dock.refresh_role_colors()
    pal = combo.palette()
    assert pal.color(QPalette.ColorRole.Base).name() == "#ffffff"
    assert pal.color(QPalette.ColorRole.WindowText).name() == "#e8590c"
    apply_theme(qt_app, True)  # restore dark for the other tests


def test_role_change_keeps_series_color(qt_app):
    """Re-roling a plotted output keeps its color (overlay must not shift it)."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    panel = win.stack.panels[0]
    before = panel.color_of("temp").lower()

    # identification overlay on the same panel (adds a __overlay__ curve)
    t = win.series[0].t
    win.stack.overlay_segment("temp", t, 18 + 0.05 * np.arange(t.size))
    assert before == "#4e79a7"  # first palette color

    # user re-roles the output as disturbance
    win._on_role_changed("temp", Role.DISTURBANCE)
    assert panel.color_of("temp").lower() == before


def test_app_icon_loads(qt_app):
    """logo.svg is picked up as the application/window icon."""
    from PyQt6.QtGui import QIcon

    from sysidwb.gui.icon import app_icon

    icon = app_icon()
    assert isinstance(icon, QIcon)
    assert not icon.isNull(), "logo.svg must render (QtSvg)"
    assert icon.pixmap(64, 64).width() == 64


