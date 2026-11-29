"""Offscreen GUI tests: docked widgets, window model/overlay, ZOH stairs."""

import numpy as np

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
    # a new panel gets its region copy via panels_changed
    win._add_panel()
    assert len(win.overlay._regions[win.model.windows()[0].id]) == len(win.stack.panels)
    # deleting via keyboard path
    win.model.select(win.model.windows()[0].id)
    win._remove_selected()
    assert win.model.windows() == []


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
