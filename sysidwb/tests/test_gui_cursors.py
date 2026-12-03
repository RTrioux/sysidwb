"""GUI tests: data cursors — readouts, panel sync, unified selection."""

from __future__ import annotations

import numpy as np
from PyQt6.QtCore import Qt

from sysidwb.core.series import TimeSeries
from sysidwb.tests.gui_common import _make_window, _mini_import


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

    win.selection.add_cursor()  # menu_x None -> view center
    assert len(win.stack.cursors.cursors) == 1
    win.selection.clear_cursors()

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
    win.selection.remove_selected()
    assert win.stack.cursors.cursors == []
    assert win.stack.cursors.selected is None
    assert len(win.model.windows()) == 2  # windows kept

    # with no cursor selected, Del removes the selected window
    win.model.select(win.model.windows()[0].id)
    win.selection.remove_selected()
    assert len(win.model.windows()) == 1

    # Esc clears every selection
    win.stack.cursors.add(float(t[8]))
    win.model.select(win.model.windows()[0].id)
    win.selection.deselect_all()
    assert win.stack.cursors.selected is None
    assert win.model.selected() is None
