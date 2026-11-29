"""Small Qt-free formatting helpers (time, duration) — headless-testable."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

__all__ = ["fmt_time", "human_duration", "safe_zone"]


def safe_zone(tz: str) -> ZoneInfo:
    """Return the IANA zone for ``tz`` (UTC fallback for typos)."""
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return dt.UTC


def fmt_time(epoch_s: float, tz: str = "UTC", date: bool = True) -> str:
    """Format epoch seconds for docks/tables, e.g. ``2026-11-23 15:05``."""
    t = dt.datetime.fromtimestamp(epoch_s, safe_zone(tz))
    return t.strftime("%Y-%m-%d %H:%M" if date else "%H:%M")


def human_duration(seconds: float) -> str:
    """Duration as ``2d 3h 15m`` / ``45m 30s`` (compact, human)."""
    total = int(round(max(seconds, 0)))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts += [f"{days}d", f"{hours}h", f"{minutes}m"]
    elif hours:
        parts += [f"{hours}h", f"{minutes}m"]
    elif minutes:
        parts += [f"{minutes}m", f"{secs}s"]
    else:
        parts.append(f"{secs}s")
    return " ".join(parts)
