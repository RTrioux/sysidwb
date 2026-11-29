"""Pre-processing settings shared by pipeline 2 and the GUI."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace
from enum import Enum

__all__ = ["NanPolicy", "PreprocessSettings", "parse_duration", "to_dict", "from_dict"]


class NanPolicy(str, Enum):
    """What to do with NaNs in resampled chunks.

    With ZOH resampling NaNs only appear at the start of a window, before a
    signal's first sample.  ``TRIM_LEADING`` (default) drops leading rows of
    the window until every signal has a value; ``KEEP`` leaves NaNs in place
    (identification then refuses windows with NaN data).
    """

    TRIM_LEADING = "trim-leading"
    KEEP = "keep"


_UNITS = {"s": 1, "min": 60, "h": 3600, "d": 86400}


def parse_duration(text: str) -> float:
    """Parse a human duration like ``5min`` / ``30s`` / ``1h`` into seconds."""
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(s|min|h|d|w)?\s*", text.strip().lower())
    if not m:
        raise ValueError(f"invalid duration: {text!r} (use e.g. '5min', '30s', '1h')")
    value, unit = float(m.group(1)), m.group(2) or "s"
    if unit == "w":
        return value * 7 * _UNITS["d"]
    return value * _UNITS[unit]


@dataclass
class PreprocessSettings:
    """User settings for pipeline 2."""

    timestep_s: float = 300.0  # default 5 min
    nan_policy: NanPolicy = NanPolicy.TRIM_LEADING
    timezone: str = "UTC"  # display/export timezone (IANA name)

    @property
    def timestep_label(self) -> str:
        """Human form of the timestep, e.g. ``5min``."""
        seconds = self.timestep_s
        for unit, factor in (("d", _UNITS["d"]), ("h", 3600), ("min", 60)):
            if seconds >= factor and seconds % factor == 0:
                return f"{int(seconds // factor)}{unit}"
        return f"{int(seconds)}s"

    @staticmethod
    def from_timestep(text: str, **kwargs: object) -> PreprocessSettings:
        """Build settings from a duration string like ``'5min'``."""
        return PreprocessSettings(timestep_s=parse_duration(text), **kwargs)  # type: ignore[arg-type]


def to_dict(settings: PreprocessSettings) -> dict:
    """Serializable form of the settings."""
    out = asdict(settings)
    out["nan_policy"] = settings.nan_policy.value
    return out


def from_dict(data: dict) -> PreprocessSettings:
    """Rebuild settings from :func:`to_dict` output (unknown keys ignored)."""
    known = set(PreprocessSettings.__dataclass_fields__)
    cleaned = {k: v for k, v in data.items() if k in known}
    if "nan_policy" in cleaned:
        cleaned["nan_policy"] = NanPolicy(cleaned["nan_policy"])
    return replace(PreprocessSettings(**cleaned)) if cleaned else PreprocessSettings()
