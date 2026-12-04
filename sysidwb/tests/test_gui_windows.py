"""GUI tests: time windows, interaction tools, zoom, mouse, kinds, prefs."""

from __future__ import annotations

import numpy as np
import pytest
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication

from sysidwb.core.importer import ImportResult
from sysidwb.core.series import TimeSeries
from sysidwb.tests.gui_common import _drag, _make_window, _mini_import, _send_mouse, _to_x


def test_window_model_merge_edit_undo(qt_app):
    from sysidwb.gui.window_manager import WindowsModel

    model = WindowsModel()
    model.set_data_range(0.0, 1000.0)
    model.add(100.0, 200.0)
    model.add(150.0, 300.0)  # overlaps -> merged
    model.add(400.0, 500.0)
    windows = model.windows()
    assert [(w.start, w.end) for w in windows] == [(100.0, 300.0), (400.0, 500.0)]
    first = windows[0]
    model.edit(first.id, 100.0, 450.0)  # dragged over the second -> union merge
    windows = model.windows()
    assert len(windows) == 1 and windows[0].id == first.id
    assert (windows[0].start, windows[0].end) == (100.0, 500.0)
    model.undo_stack.undo()
    assert len(model.windows()) == 2
    model.undo_stack.redo()
    assert len(model.windows()) == 1
    model.undo_stack.setUndoLimit(100)
    model.remove(model.windows()[0].id)
    assert model.windows() == []
    # no windows -> effective = whole data range
    from sysidwb.core.windows import TimeWindow

    assert model.effective() == [TimeWindow(0.0, 1000.0)]


def test_overlay_regions_follow_windows(qt_app):
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    span = win.series[0].t_end - win.series[0].t_start
    t0 = win.series[0].t_start
    win.model.add(t0 + 0.1 * span, t0 + 0.4 * span)
    assert len(win.overlay._regions) == 1
    copies = next(iter(win.overlay._regions.values()))
    assert len(copies) == len(win.stack.panels)  # one per panel
    # regions are edge-resizable only: interior drags must pan the signals
    region = copies[0][1]  # (panel, region) pair
    assert region.movable is False
    start, end = region.getRegion()
    assert region.edge_at((start + end) / 2) is None  # interior
    assert region.edge_at(start) == 0  # left edge
    assert region.edge_at(end) == 1  # right edge
    # a new panel gets its region copy via panels_changed
    win._add_panel()
    assert len(win.overlay._regions[win.model.windows()[0].id]) == len(win.stack.panels)
    # deleting via keyboard path
    win.model.select(win.model.windows()[0].id)
    win.selection.remove_selected()
    assert win.model.windows() == []


def test_wheel_scrolls_the_stack(qt_app):
    """The mouse wheel scrolls the panel stack, never zooms the plots."""
    from PyQt6.QtCore import QPoint, QPointF, Qt
    from PyQt6.QtGui import QWheelEvent
    from PyQt6.QtWidgets import QScrollBar

    from sysidwb.gui.interactions import WheelToScrollFilter

    bar = QScrollBar()
    bar.setRange(0, 1000)
    bar.setValue(300)
    filt = WheelToScrollFilter(bar)
    event = QWheelEvent(
        QPointF(10, 10), QPointF(100, 100), QPoint(0, -120), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )
    assert filt.eventFilter(None, event) is True  # consumed, pyqtgraph never sees it
    assert bar.value() == 300 + 84  # scrolled down ~84 px per notch
    event_up = QWheelEvent(
        QPointF(10, 10), QPointF(100, 100), QPoint(0, 120), QPoint(0, 120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )
    assert filt.eventFilter(None, event_up) is True
    assert bar.value() == 300


def test_zoom_math_and_esc_back_to_default(qt_app):
    """Zoom buttons change the shared X range; Esc returns to the default mode."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    win._reset_zoom()
    (start, end) = win.stack.panels[0].item.getViewBox().viewRange()[0]
    # zoom out 2x around center
    win.stack.zoom_out(2.0)
    (start2, end2) = win.stack.panels[0].item.getViewBox().viewRange()[0]
    assert (end2 - start2) == pytest.approx(2 * (end - start), rel=0.05)
    # zoom around a quarter-point keeps its relative position
    quarter = start2 + 0.25 * (end2 - start2)
    win.stack.zoom_around(quarter, 0.5)
    (start3, end3) = win.stack.panels[0].item.getViewBox().viewRange()[0]
    assert (quarter - start3) / (end3 - start3) == pytest.approx(0.25, abs=0.02)
    # default mode = drawing windows; zoom toggle switches tool; Esc restores
    assert win.act["zoom_in"].isChecked() is False
    assert "draw" not in win.act  # drawing is the default, no button
    win.act["zoom_in"].setChecked(True)
    assert win.stack.panels[0].viewbox.zoom_mode is True
    win._add_panel()
    assert win.stack.panels[-1].viewbox.zoom_mode is True  # inherited
    win.act["zoom_in"].setChecked(False)  # clicking the button again
    assert win.stack.panels[0].viewbox.zoom_mode is False
    # Esc path: re-toggle then simulate the shortcut's slot
    win.act["zoom_in"].setChecked(True)
    from PyQt6.QtWidgets import QApplication

    QApplication.processEvents()
    win.act["zoom_in"].setChecked(False)
    assert win.stack.panels[0].viewbox.zoom_mode is False


def test_overlay_segments_accumulate(qt_app):
    """Every window's simulation shows as its own overlay segment."""
    from sysidwb.core.preferences import Preferences

    model_color = Preferences().model_color

    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    t = win.series[0].t
    seg1 = (t[:20], 18 + 0.1 * np.arange(20))
    seg2 = (t[25:], 17 + 0.1 * np.arange(t.size - 25))
    assert win.stack.overlay_segment("temp", *seg1)
    assert win.stack.overlay_segment("temp", *seg2)  # must not erase seg1
    curve = win.stack.panels[0].curves["__overlay__temp"]
    x, y = curve.xData, curve.yData
    assert x.size == 20 + 1 + (t.size - 25) + 1  # segments + NaN breaks
    assert np.count_nonzero(np.isnan(x)) == 2  # line breaks between windows
    # first segment values preserved after adding the second
    assert y[0] == pytest.approx(seg1[1][0])
    assert model_color != win.stack.panels[0].color_of("temp")
    # clearing removes everything
    win.stack.clear_overlays()
    assert "__overlay__temp" not in win.stack.panels[0].curves
    assert win.stack._overlays == {}


@pytest.mark.parametrize("mode", ["pan", "edges", "tools"])
def test_mouse_interactions(qt_app, mode):
    """Real mouse events: pan default, edge resize, tools create/zoom."""
    win = _make_window(qt_app)
    win.resize(1300, 900)
    win.show()
    t = 1.7e9 + 300.0 * np.arange(120)
    series = [
        TimeSeries("temp", t, 18 + 0.05 * np.arange(120), "°C"),
        TimeSeries("power", t, 500.0 + np.zeros(120), "W"),
    ]
    win.apply_import(ImportResult(series, None, "synthetic"))
    QApplication.processEvents()
    t0, t1 = t[0], t[-1]
    span = t1 - t0
    panel = win.stack.panels[0]
    vb = panel.item.getViewBox()

    def reset_view():
        win.stack.set_x_range(t0, t1)
        QApplication.processEvents()

    win.model.add(t0 + 0.3 * span, t0 + 0.7 * span)
    QApplication.processEvents()
    w = win.model.windows()[0]

    if mode == "pan":
        reset_view()
        r0 = vb.viewRange()[0]
        _drag(win, panel, _to_x(panel, t0 + 0.1 * span), _to_x(panel, t0 + 0.2 * span))
        assert abs(vb.viewRange()[0][0] - r0[0]) > 0.02 * span  # empty drag pans
        # interior drag pans and never moves the window
        reset_view()
        r0 = vb.viewRange()[0]
        _drag(win, panel, _to_x(panel, t0 + 0.45 * span), _to_x(panel, t0 + 0.55 * span))
        w2 = win.model.windows()[0]
        assert abs(vb.viewRange()[0][0] - r0[0]) > 0.02 * span
        assert (w2.start, w2.end) == (w.start, w.end)
    elif mode == "edges":
        reset_view()
        _drag(win, panel, _to_x(panel, w.end) - 4, _to_x(panel, w.end - 0.15 * span))
        w3 = win.model.windows()[0]
        assert w3.end < w.end - 0.1 * span  # shrink
        _drag(win, panel, _to_x(panel, w3.end) - 4, _to_x(panel, w3.end + 0.1 * span))
        w4 = win.model.windows()[0]
        assert w4.end > w3.end + 0.05 * span  # extend
    else:
        # select-window tool draws, then pan returns
        win.act["select_window"].setChecked(True)
        n = len(win.model.windows())
        _drag(win, panel, _to_x(panel, t0 + 0.8 * span), _to_x(panel, t0 + 0.95 * span))
        assert len(win.model.windows()) == n + 1
        win.act["select_window"].setChecked(False)
        reset_view()
        r0 = vb.viewRange()[0]
        _drag(win, panel, _to_x(panel, t0 + 0.05 * span), _to_x(panel, t0 + 0.15 * span))
        assert abs(vb.viewRange()[0][0] - r0[0]) > 0.01 * span  # pan is back
        # zoom tool narrows the view
        win.act["zoom_in"].setChecked(True)
        reset_view()
        _drag(win, panel, _to_x(panel, t0 + 0.3 * span), _to_x(panel, t0 + 0.6 * span))
        assert (vb.viewRange()[0][1] - vb.viewRange()[0][0]) < 0.75 * span
        win.act["zoom_in"].setChecked(False)


def test_edge_grab_from_outside(qt_app):
    """The <-> grab zone extends OUTSIDE the window edge too."""
    win = _make_window(qt_app)
    win.resize(1300, 900)
    win.show()
    t = 1.7e9 + 300.0 * np.arange(120)
    win.apply_import(ImportResult(
        [TimeSeries("temp", t, 18 + 0.05 * np.arange(120), "°C")], None, "synthetic"))
    QApplication.processEvents()
    t0, t1 = t[0], t[-1]
    span = t1 - t0
    win.stack.set_x_range(t0, t1)
    QApplication.processEvents()
    win.model.add(t0 + 0.3 * span, t0 + 0.7 * span)
    QApplication.processEvents()
    w = win.model.windows()[0]
    region = win.overlay._regions[w.id][0][1]
    # padded bounding rect extends past the edge by the grab pad
    pad = region._pad_data()
    assert pad > 0
    rect = region.boundingRect()
    assert rect.left() < w.start and rect.right() > w.end
    # edge_at works from inside and outside the window
    assert region.edge_at(w.start + pad / 2) == 0
    assert region.edge_at(w.start - pad / 2) == 0  # outside the window
    assert region.edge_at(w.end - pad / 2) == 1
    assert region.edge_at(w.end + pad / 2) == 1  # outside the window
    assert region.edge_at((w.start + w.end) / 2) is None


def test_live_resize_syncs_all_panels(qt_app):
    """While dragging an edge, every panel's region copy follows live."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    t0 = win.series[0].t_start
    span = win.series[0].t_end - t0
    win.model.add(t0 + 0.2 * span, t0 + 0.6 * span)
    wid = win.model.windows()[0].id
    copies = win.overlay._regions[wid]
    assert len(copies) == len(win.stack.panels)
    # simulate the live signal emitted during a drag
    new_bounds = (t0 + 0.1 * span, t0 + 0.7 * span)
    copies[0][1].sig_edge_live.emit(wid, *new_bounds)
    for _panel, region in copies:
        assert region.getRegion() == new_bounds
    # the live path must not touch the undo stack (commit happens on release)
    assert win.model.windows()[0].as_window.start != new_bounds[0]


def test_zoom_y_and_fit_y(qt_app):
    """Y zoom buttons change each panel's vertical range independently."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    ranges = [panel.item.getViewBox().viewRange()[1] for panel in win.stack.panels]
    win.stack.zoom_y(0.5)  # zoom in 2x
    after = [panel.item.getViewBox().viewRange()[1] for panel in win.stack.panels]
    for (y0, y1), (a0, a1) in zip(ranges, after, strict=True):
        assert (a1 - a0) == pytest.approx(0.5 * (y1 - y0), rel=0.01)
    win.stack.fit_y()
    for panel in win.stack.panels:
        vb = panel.item.getViewBox()
        assert vb.state["autoRange"][1]  # Y auto-range re-enabled


def test_preferences_apply_and_persist(qt_app, isolated_prefs):
    """Line width/colors from the dialog apply to plots and persist to disk."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    from sysidwb.gui.preferences_dialog import PreferencesDialog

    dlg = PreferencesDialog(win)
    dlg.line_width.setValue(3.0)
    dlg.theme.setCurrentText("light")
    prefs = dlg.result_prefs()
    assert prefs.line_width == 3.0 and prefs.theme == "light"
    isolated_prefs.set_current(prefs)
    isolated_prefs.save(prefs)
    path = isolated_prefs.config_path()
    assert path.exists()
    win.stack.refresh_style()
    curve = win.stack.panels[0].curves["temp"]
    assert curve.opts["pen"].widthF() == pytest.approx(3.0)
    # round-trip through load()
    loaded = isolated_prefs.load()
    assert loaded.line_width == 3.0 and loaded.theme == "light"
    # reset restores defaults
    defaults = isolated_prefs.reset()
    assert defaults.line_width == isolated_prefs.Preferences().line_width


def test_context_menu_and_tool_strip(qt_app):
    """Right-click shows project actions; the vertical strip exposes tools."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    # context menu installed on every panel's viewbox
    menu = win.stack.panels[0].viewbox.context_menu
    assert menu is not None
    labels = [action.text() for action in menu.actions() if action.text()]
    assert any("Add window" in text for text in labels)
    assert any("Remove selected" in text for text in labels)
    assert any("Zoom in &Y" in text for text in labels)
    # remove-window enabled only when a window is selected
    remove = win.act["remove_window"]
    menu.aboutToShow.emit()  # first show: nothing selected -> disabled
    assert remove.isEnabled() is False
    t0 = win.series[0].t_start
    span = win.series[0].t_end - t0
    win.model.add(t0 + 0.2 * span, t0 + 0.6 * span)
    win.model.select(win.model.windows()[0].id)
    menu.aboutToShow.emit()  # refresh enable state as Qt would
    assert remove.isEnabled() is True
    # vertical tool strip lives left of the plot stack, with the Y zoom tools
    from PyQt6.QtWidgets import QToolBar, QToolButton

    strip = win.centralWidget().findChild(QToolBar, "tools_strip")
    assert strip is not None
    texts = {b.text() for b in strip.findChildren(QToolButton)}
    assert {"X+", "X−", "Y+", "Y−", "FitY", "I", "T"} <= texts


def test_click_empty_area_deselects(qt_app):
    """Clicking anywhere outside a window clears the selection."""
    win = _make_window(qt_app)
    win.resize(1300, 900)
    win.show()
    t = 1.7e9 + 300.0 * np.arange(120)
    win.apply_import(ImportResult(
        [TimeSeries("temp", t, 18 + 0.05 * np.arange(120), "°C")], None, "synthetic"))
    QApplication.processEvents()
    t0, t1 = t[0], t[-1]
    span = t1 - t0
    panel = win.stack.panels[0]
    win.stack.set_x_range(t0, t1)
    QApplication.processEvents()
    win.model.add(t0 + 0.4 * span, t0 + 0.6 * span)
    win.model.select(win.model.windows()[0].id)
    assert win.model.selected() is not None
    # single click (press+release without drag) on empty area
    viewport = panel.widget.viewport()
    x = _to_x(panel, t0 + 0.1 * span)
    y = viewport.height() * 0.5
    _send_mouse(viewport, x, y, QEvent.Type.MouseButtonPress)
    _send_mouse(viewport, x, y, QEvent.Type.MouseButtonRelease)
    QApplication.processEvents()
    assert win.model.selected() is None


def test_select_tool_resizes_existing_window(qt_app):
    """With the select tool on, pressing near an existing edge edits it."""
    win = _make_window(qt_app)
    win.resize(1300, 900)
    win.show()
    t = 1.7e9 + 300.0 * np.arange(120)
    win.apply_import(ImportResult(
        [TimeSeries("temp", t, 18 + 0.05 * np.arange(120), "°C")], None, "synthetic"))
    QApplication.processEvents()
    t0, t1 = t[0], t[-1]
    span = t1 - t0
    panel = win.stack.panels[0]
    win.stack.set_x_range(t0, t1)
    QApplication.processEvents()
    win.model.add(t0 + 0.4 * span, t0 + 0.6 * span)
    QApplication.processEvents()
    w = win.model.windows()[0]
    win.act["select_window"].setChecked(True)
    # drag from just inside the right edge -> resize, not a new window
    _drag(win, panel, _to_x(panel, w.end) - 4, _to_x(panel, w.end + 0.1 * span))
    w2 = win.model.windows()[0]
    assert len(win.model.windows()) == 1  # no extra window drawn
    assert w2.end > w.end  # the edge was resized
    win.act["select_window"].setChecked(False)


def test_tool_button_stays_short_and_unchecks(qt_app):
    """Strip labels keep their short form; clicking a checked tool unchecks it."""
    from PyQt6.QtWidgets import QToolBar, QToolButton

    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    strip = win.centralWidget().findChild(QToolBar, "tools_strip")
    buttons = {b.text(): b for b in strip.findChildren(QToolButton)}
    zoom_btn = buttons["X+"]
    # check via the button (as a user click would): label must stay "X+"
    win.act["zoom_in"].setChecked(True)
    assert zoom_btn.text() == "X+"
    assert win.stack.panels[0].viewbox.zoom_mode is True
    # triggering the checked action unchecks it (no exclusive QActionGroup)
    win.act["zoom_in"].trigger()
    assert win.act["zoom_in"].isChecked() is False
    assert win.stack.panels[0].viewbox.zoom_mode is False
    # checking one tool unchecks the other
    win.act["select_window"].setChecked(True)
    win.act["zoom_in"].setChecked(True)
    assert win.act["select_window"].isChecked() is False
    assert win.act["zoom_in"].isChecked() is True


def test_select_tools_shortcuts_kinds_and_auto_exit(qt_app):
    """'I'/'T' draw tools: shortcuts, drawn kinds, exclusivity, auto-exit."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    assert win.act["select_window"].shortcut().toString() == "I"
    assert win.act["select_test_window"].shortcut().toString() == "T"

    # 'T' tool active: a drawn window becomes a TESTING window,
    # and the tool exits right after the draw (back to pan)
    win.act["select_test_window"].setChecked(True)
    assert win.stack.panels[0].viewbox.select_mode is True
    t0 = win.series[0].t_start
    win.stack.sig_draw_finished.emit(t0, t0 + 1500.0)
    QApplication.processEvents()
    windows = win.model.windows()
    assert len(windows) == 1 and windows[0].kind == "testing"
    assert win.act["select_test_window"].isChecked() is False  # auto-exit
    assert win.stack.panels[0].viewbox.select_mode is False

    # 'I' tool: drawn window is identification, also exits after the draw
    win.act["select_window"].setChecked(True)
    win.stack.sig_draw_finished.emit(t0 + 2000.0, t0 + 3500.0)
    QApplication.processEvents()
    kinds = sorted(w.kind for w in win.model.windows())
    assert kinds == ["identification", "testing"]
    assert win.act["select_window"].isChecked() is False

    # the three tools are mutually exclusive
    win.act["select_window"].setChecked(True)
    win.act["zoom_in"].setChecked(True)
    assert win.act["select_window"].isChecked() is False
    win.act["select_test_window"].setChecked(True)
    assert win.act["zoom_in"].isChecked() is False
    assert win.act["select_test_window"].isChecked() is True


def test_window_kinds_flow(qt_app):
    """Kind column, red cue, region styling, toggle and undo."""
    from PyQt6.QtGui import QColor

    from sysidwb.gui.window_dock import TESTING_COLOR

    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    t0 = win.series[0].t_start
    win.model.add(t0, t0 + 3000, "identification")
    wid = win.model.windows()[0].id
    assert win.model.windows()[0].kind == "identification"
    # mark as testing: dock shows it in red, region restyles
    win.model.set_kind(wid, "testing")
    QApplication.processEvents()
    kinds_col = 4
    assert win.window_dock._table.item(0, kinds_col).text() == "testing"
    assert win.window_dock._table.item(0, kinds_col).foreground().color() == QColor(
        TESTING_COLOR
    )
    assert all(r[1].kind == "testing" for r in win.overlay._regions[wid])
    # context-menu action flips the selected window back
    win.model.select(wid)
    win.act["toggle_kind"].setText("Mark as identification")  # as aboutToShow would
    win._toggle_selected_kind()
    assert win.model.windows()[0].kind == "identification"
    # undo restores the testing kind
    win.model.undo_stack.undo()
    assert win.model.windows()[0].kind == "testing"


def test_add_testing_window_button(qt_app):
    """The '＋ testing' dock button creates a testing window at the view."""
    from PyQt6.QtWidgets import QPushButton

    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    buttons = {
        b.text(): b for b in win.window_dock.findChildren(QPushButton)
    }
    buttons["＋ testing"].click()
    QApplication.processEvents()
    windows = win.model.windows()
    assert len(windows) == 1
    assert windows[0].kind == "testing"
    # a big identification window (same view span) must NOT swallow the
    # testing window: identification and testing never merge
    buttons["＋ identification"].click()
    QApplication.processEvents()
    kinds = sorted(w.kind for w in win.model.windows())
    assert kinds == ["identification", "testing"]


def test_kinds_survive_overlap_and_resize(qt_app):
    """Regression: testing windows survive overlapping adds and edge drags."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    t0 = win.series[0].t_start
    # small testing window first
    win.model.add(t0 + 600, t0 + 2400, "testing")
    wid = win.model.windows()[0].id
    # big identification window at the same start (the "＋ identification"
    # button on a zoomed-out view) must NOT merge it away
    win.model.add(t0, t0 + 8000, "identification")
    windows = win.model.windows()
    assert len(windows) == 2
    kinds = sorted(w.kind for w in windows)
    assert kinds == ["identification", "testing"]
    # resizing a testing window keeps it testing (edit used to reset kind)
    win.model.edit(wid, t0 + 1200, t0 + 3000)
    window = next(w for w in win.model.windows() if w.id == wid)
    assert window.kind == "testing"
    assert (window.start, window.end) == (t0 + 1200, t0 + 3000)




def test_reimport_prunes_dead_region_copies(qt_app):
    """Wholesale panel rebuild must not leave dead WindowRegion wrappers.

    Regression: apply_import() calls remove_all_panels(), which destroys
    the panels' Qt scenes and every WindowRegion in them; the overlay's
    index-based trim then kept one dead copy and crashed with
    "wrapped C/C++ object has been deleted" on the next sync.
    """
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    t0 = win.series[0].t_start
    span = win.series[0].t_end - t0
    win.model.add(t0 + 0.2 * span, t0 + 0.6 * span)
    wid = win.model.windows()[0].id
    assert len(win.overlay._regions[wid]) == 3  # one copy per panel

    # rebuild the panels while the window still exists (apply_import path)
    win.stack.remove_all_panels()
    win.stack.add_panel()  # panels_changed -> sync_windows with the old window
    copies = win.overlay._regions[wid]
    live = {id(p) for p in win.stack.panels}
    assert len(copies) == 1
    assert id(copies[0][0]) in live  # (panel, region) pair, panel alive

    # the previously-crashing call must now be safe
    win.overlay.sync_windows(win.model.windows())

    # and the full re-import flow leaves a clean overlay
    win.apply_import(_mini_import())
    assert win.overlay._regions == {}  # windows cleared, no stale copies
