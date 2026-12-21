from __future__ import annotations
import re
from pathlib import Path

INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

def safe_stem(stem: str) -> str:
    cleaned = INVALID.sub("_", stem).rstrip(" .")
    return cleaned or "video"

def output_path(video: Path, language: str, sdh: bool, forced: bool, extension: str) -> Path:
    parts = [safe_stem(video.stem), language]
    if sdh: parts.append("sdh")
    if forced: parts.append("forced")
    return video.with_name(".".join(parts) + "." + extension.lstrip("."))

def sidecar_identity(path: Path, video_stem: str) -> tuple[str, bool, bool] | None:
    """Return (language, sdh, forced) from a matching sidecar filename."""
    stem = path.stem
    prefix = safe_stem(video_stem) + "."
    if not stem.casefold().startswith(prefix.casefold()):
        return None
    tokens = stem[len(prefix):].split(".")
    if not tokens: return None
    language = tokens[0]
    return language, "sdh" in [x.lower() for x in tokens[1:]], "forced" in [x.lower() for x in tokens[1:]]

def existing_sidecar(video: Path, language: str, sdh: bool, forced: bool) -> Path | None:
    for candidate in video.parent.iterdir():
        if not candidate.is_file() or candidate == video:
            continue
        identity = sidecar_identity(candidate, video.stem)
        if identity and identity[0].casefold() == language.casefold() and identity[1:] == (sdh, forced):
            return candidate
    return None
