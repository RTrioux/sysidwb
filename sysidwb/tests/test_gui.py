"""Offscreen GUI tests: docked widgets, window model/overlay, ZOH stairs."""

import numpy as np
import pytest

from sysidwb.core.series import Role, TimeSeries
from sysidwb.gui.format import human_duration


def _make_window(qt_app):
    from sysidwb.gui.main_window import MainWindow

    return MainWindow()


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
    from sysidwb.gui.theme import MODEL_COLOR

    win = _make_window(qt_app)
    win.apply_import(_mini_import())
    t = win.series[0].t  # 30 samples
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
    assert MODEL_COLOR != win.stack.panels[0].color_of("temp")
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
    # theme toggle keeps working
    win._toggle_theme(False)
    win._toggle_theme(True)
