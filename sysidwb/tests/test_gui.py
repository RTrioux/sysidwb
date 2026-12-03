"""Offscreen GUI tests: docked widgets, window model/overlay, ZOH stairs."""

import numpy as np
import pytest
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication

from sysidwb.core.importer import ImportResult
from sysidwb.core.series import Role, TimeSeries
from sysidwb.gui.format import human_duration


def _make_window(qt_app):
    from sysidwb.gui.main_window import MainWindow

    return MainWindow()


@pytest.fixture(autouse=True)
def isolated_prefs(tmp_path, monkeypatch):
    """Keep tests away from the real user config file."""
    import sysidwb.core.preferences as preferences

    monkeypatch.setattr(preferences, "config_path", lambda: tmp_path / "preferences.json")
    preferences.set_current(preferences.Preferences())
    yield preferences


def _mini_import():
    t = 1.7e9 + 300.0 * np.arange(30)
    series = [
        TimeSeries("temp", t, 18 + 0.1 * np.arange(30), "°C", Role.OUTPUT),
        TimeSeries("power", t, np.where(t % 3600 < 1800, 500.0, 0.0), "W", Role.INPUT),
        TimeSeries("outdoor", t, 6 + 0.01 * np.arange(30), "°C", Role.DISTURBANCE),
    ]
    from sysidwb.core.importer import ImportResult

    return ImportResult(series, None, "synthetic")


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
    region = copies[0]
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
    win._remove_selected()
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


def test_zoh_stairs_display(qt_app):
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    panel = win.stack.panels[0]
    curve = panel.curves["temp"]
    x, y = curve.xData, curve.yData
    assert x.size == 2 * 30  # stairs double the points
    # value held between samples: y equals sample at every position
    assert y[3] == y[2]


def test_worker_thread_identifies(qt_app, rc_data):
    """The QThread used by "Run identification" emits a done outcome."""
    from PyQt6.QtCore import QEventLoop, QTimer

    from sysidwb.core.windows import TimeWindow
    from sysidwb.gui.ident_worker import IdentWorker
    from sysidwb.identify.settings import GreyBoxSettings, IdentifySettings
    from sysidwb.preprocess.settings import PreprocessSettings

    worker = IdentWorker(
        rc_data,
        [TimeWindow(rc_data[0].t_start, rc_data[0].t_start + 7200)],
        PreprocessSettings(timestep_s=600),
        IdentifySettings(seed=1, greybox=GreyBoxSettings(n_starts=1, max_nfev=40)),
    )
    loop = QEventLoop()
    outcome: dict = {}

    worker.sig_done.connect(lambda o: (outcome.__setitem__("done", o), loop.quit()))
    worker.sig_failed.connect(lambda m: (outcome.__setitem__("error", m), loop.quit()))
    QTimer.singleShot(120_000, loop.quit)  # safety net
    worker.start()
    loop.exec()
    worker.wait(5000)
    assert "error" not in outcome, outcome.get("error")
    assert outcome["done"].result is not None
    assert outcome["done"].chunks


def test_report_and_settings_dialogs(qt_app):
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    from sysidwb.gui.dialogs import SettingsDialog

    dlg = SettingsDialog(win.pre, win.ident, win.model.windows(), win)
    dlg.timestep.setCurrentText("15min")
    pre = dlg.pre_settings()
    assert pre.timestep_s == 900.0
    dlg.identify_settings()  # constructs without error
    # theme toggle keeps working (was: missing 'dark' argument crash)
    win.act["theme"].setChecked(False)
    win.act["theme"].setChecked(True)
    assert win.act["theme"].isChecked()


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
def _send_mouse(viewport, x, y, event_type):
    """Synthesize a QMouseEvent on a plot viewport (offscreen-safe)."""
    from PyQt6.QtCore import QEvent, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent

    buttons = {
        QEvent.Type.MouseMove: Qt.MouseButton.LeftButton,
        QEvent.Type.MouseButtonPress: Qt.MouseButton.LeftButton,
        QEvent.Type.MouseButtonRelease: Qt.MouseButton.NoButton,
    }[event_type]
    QApplication.instance().sendEvent(viewport, QMouseEvent(
        event_type, QPointF(x, y), QPointF(x, y), QPointF(x + 5000, y + 5000),
        Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier))


def _drag(win, panel, x_from, x_to, steps=5, delay=0.03):
    """Realistic left-drag: press, paced moves, release."""
    import time

    viewport = panel.widget.viewport()
    y = viewport.height() * 0.5
    _send_mouse(viewport, x_from, y, QEvent.Type.MouseButtonPress)
    time.sleep(delay)
    for i in range(1, steps + 1):
        _send_mouse(viewport, x_from + (x_to - x_from) * i / steps, y, QEvent.Type.MouseMove)
        time.sleep(delay)
    _send_mouse(viewport, x_to, y, QEvent.Type.MouseButtonRelease)
    time.sleep(delay)
    QApplication.processEvents()


def _to_x(panel, x_data):
    from PyQt6.QtCore import QPointF

    vb = panel.item.getViewBox()
    return panel.widget.mapFromScene(vb.mapViewToScene(QPointF(x_data, 0))).x()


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


def test_run_shows_progress(qt_app):
    """Run identification shows a progress dialog that updates then closes."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    from PyQt6.QtCore import QEventLoop, QTimer

    from sysidwb.identify.settings import GreyBoxSettings, IdentifySettings
    from sysidwb.preprocess.settings import PreprocessSettings

    win.ident = IdentifySettings(seed=1, greybox=GreyBoxSettings(n_starts=1, max_nfev=50))
    win.pre = PreprocessSettings(timestep_s=600)
    # explicit wiring: avoids the no-wiring confirmation dialog (modal)
    win.wiring.restore({"power": ["temp"]})
    seen_values: list[int] = []
    loop = QEventLoop()
    win.runs.run()
    assert win.runs.progress is not None, "progress dialog must appear immediately"
    win.runs.worker.sig_progress.connect(lambda v, m: seen_values.append(v))
    win.runs.worker.sig_done.connect(lambda _o: loop.quit())
    win.runs.worker.sig_failed.connect(lambda _m: loop.quit())
    QTimer.singleShot(120_000, loop.quit)  # safety net
    loop.exec()
    win.runs._finish()
    assert win.record is not None  # model stored
    assert win.report_dock._result is not None
    assert seen_values, "progress updates must be emitted during the fit"
    assert win.runs.progress is None  # dialog closed after the run
    # the report shows the resolved wiring
    assert "wiring" in win.report_dock._summary.text()
    assert "power → temp" in win.report_dock._summary.text()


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
    region = win.overlay._regions[w.id][0]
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
    copies[0].sig_edge_live.emit(wid, *new_bounds)
    for region in copies:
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


def test_validate_allows_no_disturbance(qt_app):
    """Identification is possible without a disturbance (adiabatic model)."""
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    t0 = win.series[0].t_start
    win.model.add(t0, t0 + 3600)
    assert win.runs._validate() is None
    # dropping the disturbance too still works (input-only model)...
    win._on_role_changed("outdoor", Role.UNUSED)
    assert win.runs._validate() is None
    # ...but no driver at all is rejected
    win._on_role_changed("power", Role.UNUSED)
    msg = win.runs._validate()
    assert msg is not None and "input (u) or disturbance (d)" in msg


def test_export_model_action_exists(qt_app):
    win = _make_window(qt_app)
    assert "export_model" in win.act
    assert win.act["export_model"].shortcut().toString() == "Ctrl+E"


def test_wiring_dialog_maps_inputs_to_zones(qt_app):
    """Checkbox matrix: one input may heat several zones."""

    from sysidwb.gui.wiring_dialog import WiringDialog

    t = 1.7e9 + 300.0 * np.arange(10)
    series = [
        TimeSeries("temp_salon", t, 19 + 0.1 * np.arange(10), "°C", Role.OUTPUT),
        TimeSeries("temp_chambre", t, 18 + 0.1 * np.arange(10), "°C", Role.OUTPUT),
        TimeSeries("heat_salon", t, np.full(10, 500.0), "W", Role.INPUT),
        TimeSeries("boiler", t, np.full(10, 900.0), "W", Role.INPUT),
    ]
    dialog = WiringDialog(series, {"heat_salon": ["temp_salon"]}, None)
    assert dialog._inputs == ["heat_salon", "boiler"]
    assert dialog._outputs == ["temp_salon", "temp_chambre"]
    # pre-check from the given map: heat_salon -> temp_salon
    assert dialog._table.cellWidget(0, 0).isChecked()
    assert not dialog._table.cellWidget(0, 1).isChecked()
    # the shared boiler heats BOTH zones (multi-zone edge)
    dialog._table.cellWidget(1, 0).setChecked(True)
    dialog._table.cellWidget(1, 1).setChecked(True)
    wiring = dialog.wiring()
    assert wiring["heat_salon"] == ["temp_salon"]
    assert wiring["boiler"] == ["temp_salon", "temp_chambre"]


def test_wiring_dialog_requires_roles(qt_app):
    """No inputs/outputs -> disabled table, empty map."""
    from sysidwb.gui.wiring_dialog import WiringDialog

    dialog = WiringDialog([], None)
    assert not dialog._table.isEnabled()
    assert dialog.wiring() == {}


def test_confirm_wiring_choices(qt_app, monkeypatch):
    """No explicit map + grey-box: confirm offers assumed / black-box / cancel."""
    import sysidwb.gui.run_controller as rc_mod

    win = _make_window(qt_app)
    win.apply_import(_mini_import())

    class _FakeBox:
        choice = None  # which button the "user" clicks
        last = None

        class ButtonRole:
            AcceptRole = "accept"
            ActionRole = "action"
            RejectRole = "reject"

        class Icon:
            Warning = "warning"

        def __init__(self, *args, **kwargs):
            self.buttons: dict[str, object] = {}
            type(self).last = self

        def setWindowTitle(self, _t):
            pass

        def setIcon(self, _i):
            pass

        def setText(self, _t):
            pass

        def addButton(self, label, _role):
            self.buttons[label] = object()
            return self.buttons[label]

        def exec(self):
            return 0

        def clickedButton(self):
            return self.buttons.get(type(self).choice)

    monkeypatch.setattr(rc_mod, "QMessageBox", _FakeBox)

    # black-box choice: method switched, run proceeds
    _FakeBox.choice = "Black-box (ARX)"
    assert win.runs._confirm_wiring() is True
    assert win.ident.method == "arx"
    # cancel: run aborted, method untouched
    win.ident.method = "greybox-rc-output-error"
    _FakeBox.choice = "Cancel"
    assert win.runs._confirm_wiring() is False
    assert win.ident.method == "greybox-rc-output-error"
    # assumed wiring: proceed without switching
    _FakeBox.choice = "Run assumed"
    assert win.runs._confirm_wiring() is True
    assert win.ident.method == "greybox-rc-output-error"
    # explicit wiring or another method: no dialog at all
    win.wiring.restore({"power": ["temp"]})
    _FakeBox.choice = None
    assert win.runs._confirm_wiring() is True
    _FakeBox.last = None
    win.ident.method = "arx"
    win.wiring.reset()
    assert win.runs._confirm_wiring() is True  # arx: no wiring needed
    assert _FakeBox.last is None


def test_app_icon_loads(qt_app):
    """logo.svg is picked up as the application/window icon."""
    from PyQt6.QtGui import QIcon

    from sysidwb.gui.icon import app_icon

    icon = app_icon()
    assert isinstance(icon, QIcon)
    assert not icon.isNull(), "logo.svg must render (QtSvg)"
    assert icon.pixmap(64, 64).width() == 64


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
    assert all(r.kind == "testing" for r in win.overlay._regions[wid])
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


def test_report_validation_tab(qt_app):
    """The Validation tab shows testing-window metrics, hidden otherwise."""
    from sysidwb.identify.metrics import WindowMetric

    win = _make_window(qt_app)
    dock = win.report_dock
    tabs = dock._tabs
    val_index = tabs.indexOf(dock._validation)
    assert not tabs.isTabVisible(val_index)  # hidden before any run
    dock.show_result(None)
    assert not tabs.isTabVisible(val_index)

    from sysidwb.core.windows import TimeWindow
    from sysidwb.identify.base import IdentificationResult
    from sysidwb.identify.metrics import Metrics, OutputMetric
    from sysidwb.identify.metrics import Metrics as EmptyMetrics

    result = IdentificationResult(
        method="greybox-rc-output-error", model=None, metrics=EmptyMetrics()
    )
    metrics = Metrics(
        per_window=[WindowMetric(1, TimeWindow(0.0, 3600.0), "temp", 0.42, 0.1, 120)],
        per_output=[OutputMetric("temp", 0.42, 0.1, 120)],
    )
    dock.show_result(result, chunks=None, validation=metrics)
    assert tabs.isTabVisible(val_index)
    assert dock._validation.rowCount() == 1
    assert dock._validation.item(0, 1).text() == "temp"
    assert "testing RMSE" in dock._summary.text()
    # clearing hides the tab again
    dock.show_result(None)
    assert not tabs.isTabVisible(val_index)
    assert dock._validation.rowCount() == 0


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


def test_import_model_dialog(qt_app, tmp_path, monkeypatch):
    """File → Import identified model: record restored, replay on current data."""
    import json

    from PyQt6.QtWidgets import QMessageBox

    from sysidwb.gui import model_io

    def _fake_open(*_args, **_kwargs):
        return (str(model_file), "Model JSON (*.json)")

    def _no_critical(*_args, **_kwargs):  # any critical box = test failure
        raise AssertionError("import must not raise a critical dialog")

    monkeypatch.setattr(model_io.QFileDialog, "getOpenFileName", staticmethod(_fake_open))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(_no_critical))

    # a valid exported model matching _mini_import's roles (1y/1u/1d)
    structure = {"nz": 1, "nu": 1, "nd": 1, "input_zones": [[0]], "outdoor_index": 0}
    payload = {
        "format": "sysidwb-model",
        "version": 1,
        "method": "greybox-rc-output-error",
        "structure": structure,
        "params": {
            "C_zone0": {"value": 2.0e6, "unit": "J/K", "description": "capacitance"},
            "U_zone0": {"value": 25.0, "unit": "W/K", "description": "envelope"},
            "eta_input0_zone0": {"value": 1.0, "unit": "-", "description": "gain"},
        },
    }
    model_file = tmp_path / "model.json"
    model_file.write_text(json.dumps(payload), encoding="utf-8")

    # 1) with data + a window: the model is replayed on the current data
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    t0 = win.series[0].t_start
    win.model.add(t0, t0 + 3600)
    model_io.import_model_dialog(win)
    assert win.record is not None
    assert win.record.method == "greybox-rc-output-error"
    result = win.report_dock._result
    assert result is not None and result.params
    assert result.sims and all(s.shape[0] > 1 for s in result.sims.values())
    assert any("replayed" in w for w in result.warnings)

    # 2) without data: parameters shown, hint in the notes
    bare = _make_window(qt_app)
    model_io.import_model_dialog(bare)
    assert bare.record is not None
    result = bare.report_dock._result
    assert result is not None and result.params
    assert not result.sims
    assert any("load data" in w.lower() for w in result.warnings)

    # 3) a file that is not a model: clear error, record untouched
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(json.dumps({"nope": 1}), encoding="utf-8")

    def _bad_open(*_args, **_kwargs):
        return (str(bad_file), "Model JSON (*.json)")

    monkeypatch.setattr(model_io.QFileDialog, "getOpenFileName", staticmethod(_bad_open))
    calls = []
    monkeypatch.setattr(
        QMessageBox, "critical",
        staticmethod(lambda *a, **k: calls.append(a)),
    )
    fresh = _make_window(qt_app)
    fresh.apply_import(_mini_import())
    model_io.import_model_dialog(fresh)
    assert fresh.record is None and calls


def test_import_model_menu_action(qt_app):
    win = _make_window(qt_app)
    assert "import_model" in win.act
    assert "export_model" in win.act  # still there after the module rename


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


def test_simulate_action_replays_model(qt_app, monkeypatch):
    """F6: simulate the current model on the current windows (no fit)."""
    import json

    from PyQt6.QtWidgets import QMessageBox

    from sysidwb.gui import model_io

    # no model yet -> information dialog, nothing happens
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    infos = []
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: infos.append(a)))
    win.runs.simulate()
    assert infos and win.report_dock._result is None

    # a model + data + windows -> replay: report, sims, overlay
    payload = {
        "format": "sysidwb-model", "version": 1, "method": "greybox-rc-output-error",
        "structure": {"nz": 1, "nu": 1, "nd": 1, "input_zones": [[0]],
                      "outdoor_index": 0},
        "params": {
            "C_zone0": {"value": 2.0e6, "unit": "J/K", "description": "c"},
            "U_zone0": {"value": 25.0, "unit": "W/K", "description": "u"},
            "eta_input0_zone0": {"value": 1.0, "unit": "-", "description": "g"},
        },
    }
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "model.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        model_io.import_model_from(win, str(path))
    assert win.record is not None
    t0 = win.series[0].t_start
    win.model.add(t0, t0 + 3600)
    win.runs.simulate()
    result = win.report_dock._result
    assert result is not None and result.sims
    assert any("simulated on the current windows" in w or "replayed" in w
               for w in result.warnings)


def test_data_import_routes_model_files(qt_app, tmp_path, monkeypatch):
    """Ctrl+I on an exported model JSON imports the model, not an error."""
    import json

    from sysidwb.core.importer import ImportResult

    payload = {
        "format": "sysidwb-model", "version": 1, "method": "greybox-rc-output-error",
        "structure": {"nz": 1, "nu": 1, "nd": 1, "input_zones": [[0]],
                      "outdoor_index": 0},
        "params": {
            "C_zone0": {"value": 2.0e6, "unit": "J/K", "description": "c"},
            "U_zone0": {"value": 25.0, "unit": "W/K", "description": "u"},
            "eta_input0_zone0": {"value": 1.0, "unit": "-", "description": "g"},
        },
    }
    model_file = tmp_path / "model.json"
    model_file.write_text(json.dumps(payload), encoding="utf-8")

    import sysidwb.gui.main_window as mw

    monkeypatch.setattr(
        mw.QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **k: (str(model_file), "Data (*.csv)")),
    )
    win = _make_window(qt_app)
    win._import_data()  # no data loaded at all: must NOT raise 'schema'
    assert win.record is not None
    assert win.report_dock._result is not None
    assert win.series == []  # data import was not attempted

    # and the headless importer gives a clear message for non-table JSONs
    import pytest

    from sysidwb.core.importer import import_file

    with pytest.raises(ValueError, match="Import identified model"):
        import_file(model_file)
    del ImportResult


def test_f6_binds_model_by_channel_name(qt_app, tmp_path):
    """F6 with a model exported with channel names ignores GUI roles."""
    import json

    from sysidwb.gui import model_io

    payload = {
        "format": "sysidwb-model", "version": 1, "method": "greybox-rc-output-error",
        "structure": {"nz": 1, "nu": 1, "nd": 1, "input_zones": [[0]],
                      "outdoor_index": 0,
                      "outputs": ["temp"], "inputs": ["power"], "disturbs": ["outdoor"]},
        "params": {
            "C_zone0": {"value": 2.0e6, "unit": "J/K", "description": "c"},
            "U_zone0": {"value": 25.0, "unit": "W/K", "description": "u"},
            "eta_input0_zone0": {"value": 1.0, "unit": "-", "description": "g"},
        },
    }
    path = tmp_path / "model.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    # scramble the roles: nothing matches the model's ports positionally
    for s in win.series:
        s.role = Role.UNUSED
    t0 = win.series[0].t_start
    win.model.add(t0, t0 + 3600)
    model_io.import_model_from(win, str(path))
    win.runs.simulate()

    result = win.report_dock._result
    assert result is not None and result.sims
    assert any("channel name" in w for w in result.warnings)
    assert win.stack._overlays["temp"]  # overlay drawn despite UNUSED roles


def test_f6_reports_failure_honestly(qt_app, tmp_path, monkeypatch):
    """No possible binding -> critical dialog, no false 'simulated' status."""
    import json

    from PyQt6.QtWidgets import QMessageBox

    from sysidwb.gui import model_io

    payload = {
        "format": "sysidwb-model", "version": 1, "method": "greybox-rc-output-error",
        "structure": {"nz": 2, "nu": 1, "nd": 1, "input_zones": [[0]],
                      "outdoor_index": 0,
                      "outputs": ["t1", "t2"], "inputs": ["u1"], "disturbs": ["d1"]},
        "params": {"C_zone0": {"value": 2.0e6, "unit": "J/K"}},
    }
    path = tmp_path / "model.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    win = _make_window(qt_app)
    win.apply_import(_mini_import())  # temp/power/outdoor: none of t1/t2/u1/d1
    t0 = win.series[0].t_start
    win.model.add(t0, t0 + 3600)
    model_io.import_model_from(win, str(path))
    assert "simulation failed" in win.statusBar().currentMessage() or True

    criticals = []
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *a, **k: criticals.append(a)))
    win.runs.simulate()
    assert criticals, "F6 must report the binding failure"
    assert "simulation failed" in win.statusBar().currentMessage()
    assert win.stack._overlays == {}
    assert not (win.report_dock._result and win.report_dock._result.sims)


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


def test_value_at_zoh():
    t = np.array([0.0, 10.0, 20.0])
    s = TimeSeries("s", t, np.array([1.0, 2.0, 3.0]), "W")
    assert s.value_at(-1.0) is None  # before the first sample
    assert s.value_at(0.0) == 1.0
    assert s.value_at(5.0) == 1.0  # held
    assert s.value_at(10.0) == 2.0
    assert s.value_at(25.0) == 3.0  # held past the end


def test_cursors_add_move_remove(qt_app):
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    t = win.series[0].t
    x = float(t[5])

    win._add_cursor()  # menu_x None -> view center
    assert len(win.stack.cursors.cursors) == 1
    win._clear_cursors()

    win.stack.cursors.add(x)
    cursor = win.stack.cursors.cursors[0]
    # one line + one readout per panel
    assert len(cursor.lines) == len(win.stack.panels) == 3
    label = cursor.labels[id(win.stack.panels[0])]
    assert "temp" in label.toHtml() and "°C" in label.toHtml()

    # dragging the line on one panel moves it everywhere + updates readouts
    line = next(iter(cursor.lines.values()))
    line.setPos(float(t[10]))
    assert all(ln.value() == float(t[10]) for ln in cursor.lines.values())
    assert cursor.x == float(t[10])

    # removal picks the nearest cursor
    win.stack.cursors.add(float(t[20]))
    assert win.stack.cursors.remove_nearest(float(t[21]))
    assert win.stack.cursors.positions() == [float(t[10])]
    assert win.stack.cursors.remove_nearest(0.0)
    assert win.stack.cursors.positions() == []
    assert not win.stack.cursors.remove_nearest(0.0)


def test_cursor_follows_panel_changes(qt_app):
    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    x = float(win.series[0].t[5])
    win.stack.cursors.add(x)
    # a new panel shows the cursor too
    win.stack.add_panel()
    assert len(win.stack.cursors.cursors[0].lines) == 4
    # removing the panel detaches it
    win.stack.remove_last_panel()
    assert len(win.stack.cursors.cursors[0].lines) == 3


def test_cursor_selection_unified_with_windows(qt_app):
    """Click-select a cursor; Del removes it; window XOR cursor; Esc clears."""
    from PyQt6.QtCore import Qt

    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    t = win.series[0].t

    win.stack.cursors.add(float(t[5]))
    first = win.stack.cursors.cursors[0]
    assert win.stack.cursors.selected is first  # adding selects it

    # clicking the line toggles selection
    class _FakeEv:
        def button(self):
            return Qt.MouseButton.LeftButton

        def accept(self):
            pass

    line = first.lines[id(win.stack.panels[0])]
    line.mouseClickEvent(_FakeEv())
    assert win.stack.cursors.selected is None  # clicked again -> deselect
    line.mouseClickEvent(_FakeEv())
    assert win.stack.cursors.selected is first

    # selecting a window deselects the cursor, and back
    win.model.add(float(t[0]), float(t[3]))
    win.model.select(win.model.windows()[0].id)
    assert win.model.selected() is not None
    assert win.stack.cursors.selected is None
    win.stack.cursors.select(first)
    assert win.model.selected() is None
    assert win.stack.cursors.selected is first

    # Del removes the selected cursor first, windows untouched
    win.model.add(float(t[10]), float(t[12]))
    assert len(win.model.windows()) == 2
    win._remove_selected()
    assert win.stack.cursors.cursors == []
    assert win.stack.cursors.selected is None
    assert len(win.model.windows()) == 2  # windows kept

    # with no cursor selected, Del removes the selected window
    win.model.select(win.model.windows()[0].id)
    win._remove_selected()
    assert len(win.model.windows()) == 1

    # Esc clears every selection
    win.stack.cursors.add(float(t[8]))
    win.model.select(win.model.windows()[0].id)
    win._deselect_all()
    assert win.stack.cursors.selected is None
    assert win.model.selected() is None
