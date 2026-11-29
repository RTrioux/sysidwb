"""Session round-trip tests (lossless windows/roles/settings/model)."""


import pytest

from sysidwb.core.session import (
    ModelRecord,
    load_session,
    save_session,
    session_from_series,
)
from sysidwb.core.windows import TimeWindow
from sysidwb.identify.settings import (
    GreyBoxSettings,
    IdentifySettings,
    settings_from_dict,
    settings_to_dict,
)
from sysidwb.preprocess.settings import PreprocessSettings, from_dict, to_dict


def test_preprocess_settings_roundtrip():
    pre = PreprocessSettings(timestep_s=900.0)
    assert from_dict(to_dict(pre)) == pre
    assert pre.timestep_label == "15min"
    assert PreprocessSettings.from_timestep("2h").timestep_s == 7200.0


def test_identify_settings_roundtrip():
    ident = IdentifySettings(
        windows=[1, 3],
        seed=17,
        greybox=GreyBoxSettings(n_starts=5, fix_input_gains=True, priors={"C_zone0": (1e6, 1e5)}),
    )
    assert settings_from_dict(settings_to_dict(ident)) == ident


def test_session_roundtrip_embedded(tmp_path, rc_data):
    """Lossless round-trip: windows, roles, panels, settings, model params."""
    panels = {s.name: i for i, s in enumerate(rc_data)}
    session = session_from_series(rc_data, panels)
    session.source = "source.csv"
    session.source_format = "wide-csv"
    session.windows = [TimeWindow(rc_data[0].t_start + 60, rc_data[0].t_start + 3600)]
    session.preprocess = to_dict(PreprocessSettings(timestep_s=600.0, timezone="Europe/Paris"))
    ident = IdentifySettings(seed=9, greybox=GreyBoxSettings(n_starts=2))
    session.identify = settings_to_dict(ident)
    session.model = ModelRecord(
        method="greybox-rc-output-error",
        structure={"nz": 2, "nu": 2, "nd": 1},
        params={"C_zone0": 4.2e6, "U_zone0": 31.5},
        param_meta={"C_zone0": {"unit": "J/K", "description": "capacitance of zone 0"}},
    )
    path = tmp_path / "session.json"
    save_session(path, session, rc_data, embed=True)

    loaded, series, warnings = load_session(path)
    assert series is not None and not warnings
    assert loaded.windows == session.windows
    assert loaded.preprocess == session.preprocess
    assert settings_from_dict(loaded.identify) == ident
    assert loaded.model.params == session.model.params
    assert loaded.model.param_meta == session.model.param_meta
    assert [s.role for s in series] == [s.role for s in rc_data]
    assert [s.t.tolist() for s in series] == [s.t.tolist() for s in rc_data]
    assert [s.v.tolist() for s in series] == [s.v.tolist() for s in rc_data]
    assert [m.panel for m in loaded.series] == [panels[s.name] for s in rc_data]


def test_session_source_reference_reload(tmp_path, rc_data, wide_csv):
    """Session without embedded data reloads from the source file."""
    from sysidwb.core.importer import import_file

    imported = import_file(wide_csv)
    session = session_from_series(imported.series, {})
    session.source = str(wide_csv)
    session.windows = []
    path = tmp_path / "ref.json"
    save_session(path, session)
    loaded, series, warnings = load_session(path)
    assert series is not None
    assert [s.name for s in series] == [s.name for s in imported.series]
    assert loaded.windows == []


def test_session_missing_data_reports_warning(tmp_path, rc_data):
    session = session_from_series(rc_data, {})
    session.source = str(tmp_path / "does-not-exist.csv")
    path = tmp_path / "orphan.json"
    save_session(path, session)
    loaded, series, warnings = load_session(path)
    assert series is None
    assert any("not found" in w for w in warnings)
    assert loaded.series  # metadata survived


def test_invalid_session_file(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    from sysidwb.core.session import SessionError

    with pytest.raises(SessionError):
        load_session(bad)


def test_session_wiring_roundtrip(tmp_path, rc_data):
    """The input->zone map survives save/load."""
    input_map = {"power_salon": ["temp_chambre"], "power_chambre": ["temp_salon", "temp_chambre"]}
    panels = {s.name: i for i, s in enumerate(rc_data)}
    session = session_from_series(rc_data, panels, input_map)
    path = save_session(tmp_path / "session.json", session, rc_data, embed=True)
    loaded, _series, _warn = load_session(path)
    zones = {m.name: m.zones for m in loaded.series}
    assert zones["power_salon"] == ["temp_chambre"]
    assert zones["power_chambre"] == ["temp_salon", "temp_chambre"]
    assert zones["temp_salon"] is None  # outputs carry no wiring


def test_session_window_kind_roundtrip(tmp_path, rc_data):
    """Window kinds (identification/testing) survive save/load."""
    t0 = rc_data[0].t_start
    session = session_from_series(rc_data, {})
    session.windows = [
        TimeWindow(t0, t0 + 3600, "identification"),
        TimeWindow(t0 + 7200, t0 + 10800, "testing"),
    ]
    path = save_session(tmp_path / "kinds.json", session, rc_data, embed=True)
    loaded, _series, _warn = load_session(path)
    kinds = [w.kind for w in loaded.windows]
    assert kinds == ["identification", "testing"]
