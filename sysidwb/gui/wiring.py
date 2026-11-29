"""Input -> zone wiring: which output zone(s) each input series heats.

Owned by the main window, consumed by the grey-box structure (the black-box
ARX ignores it).  State: input series name -> list of output series names.
"""

from __future__ import annotations

from sysidwb.core.series import Role, TimeSeries

__all__ = ["Wiring"]


class Wiring:
    """The input->zone(s) map (one input may heat several zones)."""

    def __init__(self) -> None:
        self._map: dict[str, list[str]] = {}

    def reset(self) -> None:
        """Forget the wiring (new dataset imported)."""
        self._map = {}

    def restore(self, mapping: dict[str, list[str]]) -> None:
        """Restore from a loaded session (empty entries dropped)."""
        self._map = {k: list(v) for k, v in mapping.items() if v}

    def mapping(self) -> dict[str, list[str]]:
        """Explicit wiring: input name -> heated outputs (non-empty only)."""
        return {k: list(v) for k, v in self._map.items() if v}

    def has_explicit(self, series: list[TimeSeries]) -> bool:
        """True when at least one input has a user-defined zone map."""
        inputs = {s.name for s in series if s.role is Role.INPUT}
        return any(self._map.get(n) for n in inputs)

    def edit(self, series: list[TimeSeries], parent) -> bool:
        """Open the wiring dialog; True when the user accepted."""
        from PyQt6.QtWidgets import QDialog

        from sysidwb.gui.wiring_dialog import WiringDialog

        dialog = WiringDialog(series, self._map, parent)
        if dialog.exec() != QDialog.DialogCode.Accepted.value:
            return False
        self._map = dialog.wiring()
        return True
