"""Bind an identified model's channels to the loaded series.

An exported model records its *channels* — the series names that fed each
output / input / disturbance port during identification.  Playback (F6,
session load, model import) uses them as the model's contract with the
data: bind by **name** first (roles do not matter), fall back to the
current GUI roles only for legacy exports without names, and refuse with
a precise message when neither works.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from sysidwb.core.series import Role, TimeSeries

__all__ = ["BindingError", "ChannelBinding", "bind_channels", "resolve_playback_series"]


class BindingError(Exception):
    """Raised when a model cannot be bound to the loaded series."""


@dataclass(frozen=True)
class ChannelBinding:
    """Role-assigned series copies, in the model's own channel order."""

    series: list[TimeSeries]
    note: str


def _names(structure: dict) -> tuple[list[str], list[str], list[str]]:
    return (
        [str(n) for n in structure.get("outputs") or []],
        [str(n) for n in structure.get("inputs") or []],
        [str(n) for n in structure.get("disturbs") or []],
    )


def _check_consistency(structure: dict, ny: list, nu: list, nd: list) -> None:
    """Channel lists must match the recorded port widths, when present."""
    for key, names in (("nz", ny), ("nu", nu), ("nd", nd)):
        width = structure.get(key)
        if width is not None and len(names) != int(width):
            raise BindingError(
                f"model structure is inconsistent: {len(names)} channel name(s) "
                f"for a port of width {width} ({key})"
            )


def bind_channels(structure: dict, series: list[TimeSeries]) -> ChannelBinding | None:
    """Bind the model's recorded channel names to ``series``.

    Returns ``None`` for legacy structures that record no channel names.
    Raises :class:`BindingError` when a recorded channel is absent from
    the loaded data.  The returned copies carry roles ``OUTPUT`` /
    ``INPUT`` / ``DISTURBANCE`` in the model's channel order (the order
    positional wiring relies on); every other series is left UNUSED.
    """
    names_y, names_u, names_d = _names(structure)
    if not (names_y or names_u or names_d):
        return None
    _check_consistency(structure, names_y, names_u, names_d)
    by_name = {s.name: s for s in series}
    missing = [n for n in (*names_y, *names_u, *names_d) if n not in by_name]
    if missing:
        raise BindingError(
            "model channel(s) not in the loaded data: " + ", ".join(missing)
        )
    role_of = {
        **{n: Role.OUTPUT for n in names_y},
        **{n: Role.INPUT for n in names_u},
        **{n: Role.DISTURBANCE for n in names_d},
    }
    ordered = [*(by_name[n] for n in names_y), *(by_name[n] for n in names_u),
               *(by_name[n] for n in names_d)]
    bound = [replace(s, role=role_of[s.name]) for s in ordered]
    bound += [replace(s, role=Role.UNUSED) for s in series if s.name not in role_of]
    note = (
        "model bound to series by channel name "
        f"(y: {', '.join(names_y) or '—'}; u: {', '.join(names_u) or '—'}; "
        f"d: {', '.join(names_d) or '—'}) — GUI roles ignored"
    )
    return ChannelBinding(bound, note)


def _widths(structure: dict) -> tuple[int | None, int | None, int | None]:
    return (
        structure.get("nz"),
        structure.get("nu"),
        structure.get("nd"),
    )


def _role_counts(series: list[TimeSeries]) -> tuple[int, int, int]:
    return (
        sum(s.role is Role.OUTPUT for s in series),
        sum(s.role is Role.INPUT for s in series),
        sum(s.role is Role.DISTURBANCE for s in series),
    )


def _widths_error(structure: dict, series: list[TimeSeries]) -> str | None:
    """Human message when the current roles cannot feed the model."""
    (nz, nu, nd), (ny, nus, ndis) = _widths(structure), _role_counts(series)
    expected = [w for w in (nz, nu, nd) if w is not None]
    if not expected or [nz, nu, nd] == [ny, nus, ndis]:
        return None
    return (
        "the model expects "
        f"{nz} output(s) / {nu} input(s) / {nd} disturbance(s), "
        f"current roles give {ny}/{nus}/{ndis} "
        "— fix the roles in the Signals & roles dock or load the data "
        "the model was identified on"
    )


def resolve_playback_series(
    structure: dict, series: list[TimeSeries]
) -> tuple[list[TimeSeries], list[str]]:
    """Pick the series a stored model should be replayed on.

    Precedence: channel names recorded in the structure (exact labels,
    roles ignored) → current GUI roles (positional, legacy exports).
    Raises :class:`BindingError` when neither can feed the model.
    """
    notes: list[str] = []
    names_error: str | None = None
    try:
        binding = bind_channels(structure, series)
    except BindingError as exc:
        binding, names_error = None, str(exc)
    if binding is not None:
        return binding.series, [binding.note]
    widths_error = _widths_error(structure, series)
    if widths_error is not None:
        raise BindingError(
            "; ".join(e for e in (names_error, widths_error) if e)
        )
    if names_error is not None:
        notes.append(names_error + " — using the current roles positionally")
    return series, notes
