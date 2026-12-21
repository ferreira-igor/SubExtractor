"""Heuristic classification of subtitle tracks from flags and track titles.

Explicit positive container flags are authoritative. When a flag is absent or
false, title hints are still checked because Matroska metadata is often wrong.
"""
from __future__ import annotations

import re
from collections.abc import Mapping

# Match complete tokens/phrases, not arbitrary substrings (e.g. "high" != "HI").
_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "forced": (
        re.compile(r"\bforced(?:\s+only)?\b", re.I),
        re.compile(r"\bforeign\s+(?:parts?|dialog(?:ue|s)?)\s+only\b", re.I),
        re.compile(r"\bforeign\s+(?:parts?|dialog(?:ue|s)?)\b", re.I),
    ),
    "sdh": (
        re.compile(r"\bSDH\b", re.I),
        re.compile(r"\bHOH\b", re.I),
        re.compile(r"\bHI\b", re.I),
        re.compile(r"\bhearing[\s_-]*impaired\b", re.I),
        re.compile(r"\bhear[\s_-]*impaired\b", re.I),
        re.compile(r"\bhard[\s_-]*of[\s_-]*hearing\b", re.I),
        re.compile(r"\bclosed[\s_-]*captions?\b", re.I),
        re.compile(r"\bCC\b", re.I),
    ),
    "commentary": (
        re.compile(r"\bcomment(?:ary)?\b", re.I),
        re.compile(r"\bdirector(?:'s)?\s+commentary\b", re.I),
        re.compile(r"\bcast\s+commentary\b", re.I),
        re.compile(r"\bcrew\s+commentary\b", re.I),
    ),
    "signs": (
        re.compile(r"\bsigns?\b", re.I),
        re.compile(r"\bsongs?\b", re.I),
        re.compile(r"\blyrics?\b", re.I),
        re.compile(r"\bkaraoke\b", re.I),
        re.compile(r"\bmusic(?:\s+and\s+effects)?\b", re.I),
    ),
}


def _flag_value(properties: Mapping, disposition: Mapping, *names: str) -> bool:
    """Read a positive flag from MKVToolNix first, then FFprobe."""
    for name in names:
        if name in properties and properties[name] is not None:
            return _as_bool(properties[name])
    for name in names:
        if name in disposition and disposition[name] is not None:
            return _as_bool(disposition[name])
    return False


def _as_bool(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "sim"}
    return bool(value)


def _title_has(title: str, kind: str) -> str | None:
    for pattern in _PATTERNS[kind]:
        match = pattern.search(title)
        if match:
            return match.group(0)
    return None


def classify_track(title: str, properties: Mapping | None = None,
                    disposition: Mapping | None = None) -> dict[str, tuple[bool, str | None]]:
    """Return classifications and a human-readable reason for each one.

    A true metadata flag wins. A false/missing flag does not suppress a clear
    title hint; this is intentional to handle incorrectly tagged media.
    """
    props = properties or {}
    disp = disposition or {}
    result: dict[str, tuple[bool, str | None]] = {}

    for kind, flag_names in {
        "forced": ("forced_track", "forced"),
        "sdh": ("hearing_impaired", "hearing_impaired_track"),
        "commentary": ("commentary",),
        "signs": (),
    }.items():
        flagged = _flag_value(props, disp, *flag_names) if flag_names else False
        if flagged:
            result[kind] = (True, "metadata flag")
            continue
        hint = _title_has(title, kind)
        result[kind] = (hint is not None, f"title contains '{hint}'" if hint else None)

    return result
