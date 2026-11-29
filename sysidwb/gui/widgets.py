"""Tiny Qt factory helpers: actions, menus, docks, tables (no boilerplate)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (
    QDockWidget,
    QMenu,
    QMenuBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

__all__ = ["make_action", "add_menu", "make_dock", "make_table", "fill_table_row"]


def make_action(
    parent: QWidget,
    text: str,
    slot: Callable[[], None] | None = None,
    *,
    shortcut: str | None = None,
    tooltip: str | None = None,
    checkable: bool = False,
    icon: Any = None,
) -> QAction:
    """Create a QAction with optional shortcut/tooltip/icon wired to ``slot``."""
    action = QAction(text, parent)
    if shortcut:
        action.setShortcut(QKeySequence(shortcut))
    if tooltip:
        action.setToolTip(tooltip)
        action.setStatusTip(tooltip)
    if checkable:
        action.setCheckable(True)
    if icon is not None:
        from PyQt6.QtWidgets import QStyle

        if isinstance(icon, QStyle.StandardPixmap):
            action.setIcon(parent.style().standardIcon(icon))
    if slot is not None:
        action.triggered.connect(lambda checked=False: slot())
    return action


def add_menu(bar: QMenuBar, title: str, entries: list[QAction | str]) -> QMenu:
    """Add a menu; strings in ``entries`` become separators."""
    menu = bar.addMenu(title)
    for entry in entries:
        if isinstance(entry, str):
            menu.addSeparator()
        else:
            menu.addAction(entry)
    return menu


def make_dock(title: str, widget: QWidget) -> QDockWidget:
    """Wrap a widget in a titled, closable, floatable dock."""
    dock = QDockWidget(title)
    dock.setWidget(widget)
    dock.setFeatures(
        QDockWidget.DockWidgetFeature.DockWidgetMovable
        | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        | QDockWidget.DockWidgetFeature.DockWidgetClosable
    )
    return dock


def make_table(headers: list[str], stretch: int | None = None) -> QTableWidget:
    """Read-only-ish table with headers; column ``stretch`` expands."""
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    if stretch is not None:
        table.horizontalHeader().setStretchLastSection(stretch == len(headers) - 1)
    return table


def fill_table_row(table: QTableWidget, row: int, cells: list[Any]) -> None:
    """Set the whole ``row`` from stringifiable cells."""
    if table.rowCount() <= row:
        table.insertRow(row)
    for col, value in enumerate(cells):
        item = QTableWidgetItem(str(value))
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        table.setItem(row, col, item)


def vwidget(*children: QWidget, spacing: int = 4) -> QWidget:
    """Vertical container widget."""
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(4, 4, 4, 4)
    layout.setSpacing(spacing)
    for child in children:
        layout.addWidget(child)
    return box
