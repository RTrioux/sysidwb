"""QApplication wiring only (see sysidwb.app.main)."""

from __future__ import annotations

import sys

from PyQt6.QtWidgets import QApplication

from sysidwb import __version__
from sysidwb.core import preferences
from sysidwb.core.runlog import setup_logging
from sysidwb.gui.icon import app_icon
from sysidwb.gui.main_window import MainWindow
from sysidwb.gui.theme import apply_theme


def main(argv: list[str] | None = None) -> int:
    """Create the QApplication, apply the saved theme and run the main window."""
    setup_logging()
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("SysID Workbench")
    app.setOrganizationName("sysidwb")
    app.setWindowIcon(app_icon())
    prefs = preferences.current()
    apply_theme(app, dark=prefs.theme == "dark")
    window = MainWindow()
    window.setWindowTitle(f"SysID Workbench {__version__}")
    window.show()
    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
