"""Preferences dialog: theme, line thickness, colors — with reset."""

from __future__ import annotations

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sysidwb.core import preferences as prefs_mod
from sysidwb.core.preferences import Preferences, current

__all__ = ["PreferencesDialog"]


def _color_button(color: str, on_pick) -> QPushButton:
    """A small swatch button opening a color dialog."""
    button = QPushButton()
    button.setFixedSize(64, 24)
    button.setStyleSheet(f"background-color: {color}; border: 1px solid #888;")
    button.clicked.connect(lambda: on_pick(button))
    return button


class PreferencesDialog(QDialog):
    """Edit the persisted appearance preferences.

    OK applies (and saves) them to the running app; Reset restores the
    factory defaults in the dialog; Cancel discards changes.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self._prefs: Preferences = current()  # edited copy
        self.setModal(True)

        self.theme = QComboBox()
        self.theme.addItems(["dark", "light"])
        self.theme.setCurrentText(self._prefs.theme)
        self.line_width = QDoubleSpinBox()
        self.line_width.setRange(0.5, 8.0)
        self.line_width.setSingleStep(0.5)
        self.line_width.setValue(self._prefs.line_width)
        self.edge_width = QDoubleSpinBox()
        self.edge_width.setRange(0.5, 8.0)
        self.edge_width.setSingleStep(0.5)
        self.edge_width.setValue(self._prefs.region_edge_width)
        self.show_grid = QCheckBox("Show grid")
        self.show_grid.setChecked(True)
        self.show_grid.setEnabled(False)  # placeholder for a future preference
        self.show_grid.setToolTip("Grid visibility will be configurable in a next release")

        self.palette_buttons: list[QPushButton] = []
        self._palette_row()

        self.model_color_btn = _color_button(self._prefs.model_color, self._pick_model_color)
        self.region_color_btn = _color_button(self._prefs.region_color, self._pick_region_color)

        grid = QGridLayout()
        grid.addWidget(QLabel("Theme"), 0, 0)
        grid.addWidget(self.theme, 0, 1)
        grid.addWidget(QLabel("Curve line width"), 1, 0)
        grid.addWidget(self.line_width, 1, 1)
        grid.addWidget(QLabel("Window edge width"), 2, 0)
        grid.addWidget(self.edge_width, 2, 1)
        grid.addWidget(QLabel("Model overlay color"), 3, 0)
        grid.addWidget(self.model_color_btn, 3, 1)
        grid.addWidget(QLabel("Window color"), 4, 0)
        grid.addWidget(self.region_color_btn, 4, 1)
        grid.addWidget(QLabel("Curve colors"), 5, 0)
        grid.addWidget(self._palette_widget, 5, 1)

        reset = QPushButton("Reset to defaults")
        reset.setToolTip("Restore the factory preferences (saved on OK)")
        reset.clicked.connect(self._reset)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(grid)
        layout.addWidget(self.show_grid)
        layout.addWidget(reset)
        layout.addWidget(buttons)

    # -------------------------------------------------------------- palette
    def _palette_row(self) -> None:
        self._palette_widget = QWidget()
        row = QHBoxLayout(self._palette_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        for i, color in enumerate(self._prefs.curve_colors):
            btn = _color_button(
                color, lambda b, idx=i: self._pick_palette(b, idx)
            )
            self.palette_buttons.append(btn)
            row.addWidget(btn)

    def _pick_palette(self, button: QPushButton, index: int) -> None:
        color = QColorDialog.getColor(QColor(self._prefs.curve_colors[index]), self)
        if color.isValid():
            self._prefs.curve_colors[index] = color.name()
            button.setStyleSheet(f"background-color: {color.name()}; border: 1px solid #888;")

    def _pick_model_color(self, button: QPushButton) -> None:
        color = QColorDialog.getColor(QColor(self._prefs.model_color), self)
        if color.isValid():
            self._prefs.model_color = color.name()
            button.setStyleSheet(f"background-color: {color.name()}; border: 1px solid #888;")

    def _pick_region_color(self, button: QPushButton) -> None:
        color = QColorDialog.getColor(QColor(self._prefs.region_color), self)
        if color.isValid():
            self._prefs.region_color = color.name()
            button.setStyleSheet(f"background-color: {color.name()}; border: 1px solid #888;")

    # ----------------------------------------------------------------- result
    def _reset(self) -> None:
        """Load the factory defaults into the dialog (without applying yet)."""
        self._prefs = prefs_mod.defaults()
        self.theme.setCurrentText(self._prefs.theme)
        self.line_width.setValue(self._prefs.line_width)
        self.edge_width.setValue(self._prefs.region_edge_width)
        self.model_color_btn.setStyleSheet(
            f"background-color: {self._prefs.model_color}; border: 1px solid #888;"
        )
        self.region_color_btn.setStyleSheet(
            f"background-color: {self._prefs.region_color}; border: 1px solid #888;"
        )
        for btn, color in zip(self.palette_buttons, self._prefs.curve_colors, strict=False):
            btn.setStyleSheet(f"background-color: {color}; border: 1px solid #888;")

    def result_prefs(self) -> Preferences:
        """The edited preferences (theme/widths merged from the widgets)."""
        self._prefs.theme = self.theme.currentText()
        self._prefs.line_width = float(self.line_width.value())
        self._prefs.region_edge_width = float(self.edge_width.value())
        return self._prefs
