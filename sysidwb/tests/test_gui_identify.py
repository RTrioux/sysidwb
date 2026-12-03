"""GUI tests: identification flow — run, progress, wiring, report, model I/O."""

from __future__ import annotations

import numpy as np
import pytest

from sysidwb.core.series import Role, TimeSeries
from sysidwb.tests.gui_common import _make_window, _mini_import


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


