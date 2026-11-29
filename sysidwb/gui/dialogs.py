"""Settings and export dialogs (small forms, shared helpers)."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from sysidwb.gui.format import fmt_time, human_duration
from sysidwb.gui.window_manager import GWindow
from sysidwb.identify.registry import available_methods
from sysidwb.identify.settings import IdentifySettings
from sysidwb.preprocess.settings import NanPolicy, PreprocessSettings, parse_duration

__all__ = ["SettingsDialog", "ExportChunksDialog"]

TIMEZONES = ["UTC", "Europe/Paris", "Europe/London", "America/New_York", "Asia/Tokyo"]
TIMESTEPS = ["1min", "5min", "10min", "15min", "30min", "1h"]


def _form(*rows: tuple[str, QWidget]) -> QFormLayout:
    layout = QFormLayout()
    for label, widget in rows:
        layout.addRow(label, widget)
    return layout


class _Tab(QWidget):
    """One settings tab with a form layout."""

    def __init__(self) -> None:
        super().__init__()
        self.setLayout(QVBoxLayout())

    def add_form(self, layout: QFormLayout) -> None:
        self.layout().addLayout(layout)
        self.layout().addStretch(1)


class SettingsDialog(QDialog):
    """Settings → pre-processing and identification (edits copies)."""

    def __init__(
        self,
        pre: PreprocessSettings,
        ident: IdentifySettings,
        windows: list[GWindow],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self._pre_in, self._ident_in = pre, ident
        tabs = QTabWidget()

        # ---------------------------------------------------------- preprocess
        pp = _Tab()
        self.timestep = QComboBox()
        self.timestep.setEditable(True)
        self.timestep.addItems(TIMESTEPS)
        label = pre.timestep_label
        self.timestep.setCurrentText(label if label in TIMESTEPS else label)
        self.nan_policy = QComboBox()
        self.nan_policy.addItem("Trim leading rows with missing data", NanPolicy.TRIM_LEADING)
        self.nan_policy.addItem("Keep NaN values (identification refuses them)", NanPolicy.KEEP)
        self.nan_policy.setCurrentIndex(0 if pre.nan_policy is NanPolicy.TRIM_LEADING else 1)
        self.tz = QComboBox()
        self.tz.setEditable(True)
        self.tz.addItems(TIMEZONES)
        self.tz.setCurrentText(pre.timezone)
        pp.add_form(
            _form(
                ("Target timestep", self.timestep),
                ("Missing values", self.nan_policy),
                ("Time zone (display/export)", self.tz),
            )
        )
        pp.setToolTip("Resampling uses zero-order hold: no interpolation, ever.")

        # -------------------------------------------------------- identification
        idt = _Tab()
        self.method = QComboBox()
        for spec in available_methods():
            self.method.addItem(f"{spec.name} — {spec.description}", spec.name)
        if ident.method in [self.method.itemData(i) for i in range(self.method.count())]:
            self.method.setCurrentText(ident.method)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2**31 - 1)
        self.seed.setValue(ident.seed)
        self.n_starts = QSpinBox()
        self.n_starts.setRange(1, 20)
        self.n_starts.setValue(ident.greybox.n_starts)
        self.max_nfev = QSpinBox()
        self.max_nfev.setRange(10, 10_000)
        self.max_nfev.setSingleStep(50)
        self.max_nfev.setValue(ident.greybox.max_nfev)
        self.solver = QComboBox()
        self.solver.addItems(["trf", "dogbox"])
        self.solver.setCurrentText(ident.greybox.solver)
        self.fix_gains = QCheckBox("Fix input gains (eta = 1, resistive heaters)")
        self.fix_gains.setChecked(ident.greybox.fix_input_gains)
        self.fix_gains.setToolTip(
            "Physically sound for resistive radiators; also makes C, U and H "
            "identifiable (breaks the scale degeneracy of RC models)."
        )
        self.use_all_windows = QCheckBox("Use all windows")
        self.use_all_windows.setChecked(ident.windows is None)
        self.window_list = QListWidget()
        self.window_list.setEnabled(ident.windows is not None)
        for w in sorted(windows, key=lambda x: x.start):
            item = QListWidgetItem(
                f"#{w.id}  {fmt_time(w.start)} → {fmt_time(w.end)} ({human_duration(w.duration)})"
            )
            item.setData(Qt.ItemDataRole.UserRole, w.id)
            item.setCheckState(
                Qt.CheckState.Checked
                if ident.windows and w.id in [x.id for x in ident.windows]
                else Qt.CheckState.Unchecked
            )
            self.window_list.addItem(item)
        self.use_all_windows.toggled.connect(self.window_list.setEnabled)
        self.window_list.setToolTip("Which windows the fit uses (needs at least one)")
        idt.add_form(
            _form(
                ("Method", self.method),
                ("Random seed (reproducible fits)", self.seed),
                ("Multi-start count", self.n_starts),
                ("Max function evaluations", self.max_nfev),
                ("Least-squares solver", self.solver),
                ("Input gains", self.fix_gains),
                ("Windows", self.use_all_windows),
                ("", self.window_list),
            )
        )
        idt.setToolTip("State initialized at the start of each window (measured values).")

        tabs.addTab(pp, "Pre-processing")
        tabs.addTab(idt, "Identification")
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(buttons)

    # ------------------------------------------------------------------- result
    def pre_settings(self) -> PreprocessSettings:
        """Pre-processing settings as edited."""
        return PreprocessSettings(
            timestep_s=parse_duration(self.timestep.currentText()),
            nan_policy=self.nan_policy.currentData(),
            timezone=self.tz.currentText(),
        )

    def identify_settings(self) -> IdentifySettings:
        """Identification settings as edited."""
        windows: list[int] | None = None
        if not self.use_all_windows.isChecked():
            windows = [
                self.window_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.window_list.count())
                if self.window_list.item(i).checkState() == Qt.CheckState.Checked
            ]
        gb = self._ident_in.greybox
        gb.n_starts, gb.max_nfev = self.n_starts.value(), self.max_nfev.value()
        gb.solver, gb.fix_input_gains = self.solver.currentText(), self.fix_gains.isChecked()
        return IdentifySettings(
            method=self.method.currentData(),
            windows=windows,
            seed=self.seed.value(),
            greybox=gb,
        )


class ExportChunksDialog(QDialog):
    """File → Export pre-processed chunks: directory + format."""

    def __init__(self, pre: PreprocessSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export pre-processed chunks")
        self.directory = QLineEdit(str(Path.home()))
        self.fmt = QComboBox()
        self.fmt.addItems(["csv", "h5"])
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.directory, 1)
        row.addWidget(browse)
        info = QLabel(
            f"One file per window at {pre.timestep_label}, ZOH (no interpolation), "
            "wide format + chunks_manifest.json"
        )
        info.setWordWrap(True)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(info)
        layout.addLayout(_form(("Directory", row), ("Format", self.fmt)))
        layout.addWidget(buttons)

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Export directory", self.directory.text())
        if path:
            self.directory.setText(path)

    def config(self) -> tuple[str, str]:
        """(directory, format) as edited."""
        return self.directory.text(), self.fmt.currentText()


