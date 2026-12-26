from __future__ import annotations
from dataclasses import dataclass
from .models import SubtitleTrack


def _track_order(track: SubtitleTrack) -> int:
    if track.track_order is not None:
        return track.track_order
    return track.stream_index if track.stream_index is not None else 0


@dataclass(slots=True)
class Filters:
    languages: list[str] | None = None
    include_forced: bool = True
    include_sdh: bool = True
    exclude_image: bool = False
    exclude_commentary: bool = True
    exclude_signs: bool = True
    unknown_language: str = "ignore"

def select_tracks(tracks: list[SubtitleTrack], filters: Filters) -> list[SubtitleTrack]:
    eligible: list[SubtitleTrack] = []
    for track in tracks:
        track.selected = False
        if not track.codec or track.codec.strip().lower() in {"", "unknown"}:
            track.decision = "skipped: unknown subtitle codec"
            continue
        if track.language is None:
            if filters.unknown_language == "ignore":
                track.decision = "skipped: unknown language"
                continue
            track.language = "und"
        if track.forced and not filters.include_forced:
            track.decision = "skipped: forced tracks are disabled"; continue
        if track.sdh and not filters.include_sdh:
            track.decision = "skipped: SDH/HOH tracks are disabled"; continue
        if filters.exclude_image and track.image_based:
            track.decision = "skipped: image-based subtitles are disabled"; continue
        if filters.exclude_commentary and track.commentary:
            track.decision = "skipped: commentary track"; continue
        if filters.exclude_signs and track.signs:
            track.decision = "skipped: signs/songs/lyrics/karaoke track"; continue
        eligible.append(track)

    if filters.languages:
        requested = set(filters.languages)
        available = {track.language for track in eligible}
        fallback_bases = {
            language.split("-", 1)[0]
            for language in requested
            if "-" in language and language not in available
        }
        matching = []
        for track in eligible:
            language = track.language or "und"
            base = language.split("-", 1)[0]
            if (language in requested
                    or ("-" in language and base in requested)
                    or (language == base and base in fallback_bases)):
                matching.append(track)
            else:
                track.decision = f"skipped: language {language} does not match the filter"
        eligible = matching

    # Keep regional languages distinct. Generic language tracks are separate from region-specific ones.
    groups: dict[str, list[SubtitleTrack]] = {}
    for track in eligible:
        groups.setdefault(track.language or "und", []).append(track)
    chosen: list[SubtitleTrack] = []
    for language, candidates in groups.items():
        candidates.sort(key=lambda t: (t.sdh, t.forced, not t.default, t.image_based,
                                       t.commentary or t.signs, _track_order(t)))
        winner = candidates[0]
        winner.selected = True
        winner.decision = "selected: highest-priority track for " + language
        chosen.append(winner)
        for loser in candidates[1:]:
            preferred_track = winner.stream_index if winner.stream_index is not None else _track_order(winner)
            loser.decision = f"skipped: duplicate language; track preferred: {preferred_track}"
    return sorted(chosen, key=_track_order)
