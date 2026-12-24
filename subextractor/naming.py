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

def existing_sidecar(
    video: Path,
    language: str,
    sdh: bool,
    forced: bool,
    generic_languages: set[str] | None = None,
) -> Path | None:
    generic_languages = {item.casefold() for item in generic_languages or set()}
    language_base = language.split("-", 1)[0].casefold()
    for candidate in video.parent.iterdir():
        if not candidate.is_file() or candidate == video:
            continue
        identity = sidecar_identity(candidate, video.stem)
        if not identity or identity[1:] != (sdh, forced):
            continue
        candidate_language = identity[0].casefold()
        same_language = candidate_language == language.casefold()
        generic_match = (
            language_base in generic_languages
            and candidate_language.split("-", 1)[0] == language_base
        )
        if same_language or generic_match:
            return candidate
    return None
