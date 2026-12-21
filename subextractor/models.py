from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

@dataclass(slots=True)
class SubtitleTrack:
    stream_index: int | None
    codec: str
    language_raw: str | None = None
    title: str = ""
    disposition: dict[str, Any] = field(default_factory=dict)
    language: str | None = None
    forced: bool = False
    sdh: bool = False
    image_based: bool = False
    commentary: bool = False
    signs: bool = False
    default: bool = False
    selected: bool = False
    decision: str = ""
    mkv_track_id: int | None = None
    classification_sources: dict[str, str | None] = field(default_factory=dict)
    language_ietf: str | None = None
    track_order: int | None = None

@dataclass(slots=True)
class ExtractionResult:
    video: Path
    track: SubtitleTrack
    output: Path | None
    status: str
    message: str = ""

@dataclass(slots=True)
class RunSummary:
    videos: int = 0
    selected: int = 0
    succeeded: int = 0
    skipped: int = 0
    failed: int = 0
    results: list[ExtractionResult] = field(default_factory=list)
