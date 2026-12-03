"""One selection at a time: a time window XOR a data cursor; Del removes it.

Selection is the app-level concept shared by windows and cursors, kept
here so the main window stays a thin conductor: this controller wires
the signals (window model, cursor manager, dock buttons, keyboard) and
implements the unified behaviour — exclusive selection, honest
``Del`` dispatch, cursors lifecycle (add / remove / clear).
"""

from __future__ import annotations

__all__ = ["SelectionController"]


class SelectionController:
    """Owns selection and cursor actions on behalf of the main window."""

    def __init__(self, window) -> None:
        self.win = window
        win = window
        win.stack.sig_deselect.connect(self.deselect_all)
        win.stack.cursors.sig_selection_changed.connect(self._on_cursor_selected)
        win.model.sig_selection_changed.connect(self._on_window_selected)
        win.window_dock.sig_remove_selected.connect(self.remove_selected)

    # -------------------------------------------------------------- selection
    def deselect_all(self) -> None:
        """Clear every selection (windows and cursors)."""
        self.win.model.select(None)
        self.win.stack.cursors.select(None)

    def _on_cursor_selected(self, cursor) -> None:
        if cursor is not None:
            self.win.model.select(None)

    def _on_window_selected(self, window) -> None:
        if window is not None:
            self.win.stack.cursors.select(None)

    # -------------------------------------------------------------------- Del
    def remove_selected(self) -> None:
        """Del: remove the selected object — a cursor, or a window."""
        selected_cursor = self.win.stack.cursors.selected
        if selected_cursor is not None:
            self.win.stack.cursors.remove(selected_cursor)
            self.win.status("cursor removed")
            return
        sel = self.win.model.selected()
        if sel is not None:
            self.win.model.remove(sel.id)
        else:
            self.win.status("Select an object first — click a window or a cursor "
                            "(Del removes it).")

    # ----------------------------------------------------------------- cursors
    def add_cursor(self) -> None:
        """Context menu / C: add a vertical data cursor (readouts on all panels)."""
        x = self.win.stack.menu_x() or self.win.stack.view_center_x()
        if x is None:
            self.win.status("Import data first — cursors read the plotted signals.")
            return
        self.win.stack.cursors.add(x)
        self.win.status(
            "cursor added (selected) — drag the line to move it everywhere; "
            "Del removes it, Esc or a click elsewhere deselects it"
        )

    def remove_cursor(self) -> None:
        """Context menu: remove the cursor nearest to the right-click."""
        x = self.win.stack.menu_x() or self.win.stack.view_center_x()
        if x is None or not self.win.stack.cursors.remove_nearest(x):
            self.win.status("No cursor to remove — add one with C or the right-click menu.")
        else:
            self.win.status("cursor removed")

    def clear_cursors(self) -> None:
        n = self.win.stack.cursors.clear()
        self.win.status("cursors cleared" if n else "no cursor to clear")
