from __future__ import annotations
import json
import logging
import subprocess
from pathlib import Path
from .models import SubtitleTrack
from .languages import normalize_language
from .classification import classify_track

LOG = logging.getLogger("subextractor")
TEXT_CODECS = {"subrip", "srt", "ass", "ssa", "webvtt", "text", "mov_text", "ttml", "stl"}
IMAGE_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "xsub"}
MKV_CODEC_MAP = {
    "subrip/srt": "subrip", "subrip": "subrip", "ssa/ass": "ass", "ass": "ass",
    "ssa": "ssa", "webvtt": "webvtt", "hdmv pgs": "hdmv_pgs_subtitle",
    "hdmv pgs subtitles": "hdmv_pgs_subtitle", "vobsub": "dvd_subtitle",
    "dvd subtitles": "dvd_subtitle", "utf-8": "subrip", "utf8": "subrip",
}
MKV_CODEC_ID_MAP = {"s_text/ass": "ass", "s_text/ssa": "ssa"}


def _mkv_codec(mkv: dict) -> str:
    props = mkv.get("properties") or {}
    codec_id = str(props.get("codec_id") or "").strip().lower()
    name = str(mkv.get("codec") or "").strip().lower()
    return MKV_CODEC_ID_MAP.get(codec_id) or MKV_CODEC_MAP.get(name, "")


def _run_json(cmd: list[str]) -> dict:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(proc.stdout or "{}")


def _track_from_metadata(stream: dict, mkv: dict | None, ordinal: int) -> SubtitleTrack:
    props = (mkv or {}).get("properties") or {}
    tags = stream.get("tags") or {}
    disp = stream.get("disposition") or {}
    codec = str(_mkv_codec(mkv or {}) or stream.get("codec_name") or "unknown").lower()
    title = str(props.get("track_name") or tags.get("title") or "")
    # Preserve both the container language code (e.g. por) and BCP 47 tag
    # (e.g. pt-BR). The latter is preferred for normalization when present.
    lang_raw = (props.get("language") or tags.get("language") or tags.get("LANGUAGE"))
    lang_ietf = props.get("language_ietf")
    language_for_normalization = lang_ietf or lang_raw
    classifications = classify_track(title, props, disp)
    forced, forced_source = classifications["forced"]
    sdh, sdh_source = classifications["sdh"]
    commentary, commentary_source = classifications["commentary"]
    signs, signs_source = classifications["signs"]
    return SubtitleTrack(
        stream_index=int(stream["index"]) if stream.get("index") is not None else None,
        track_order=ordinal, codec=codec,
        language_raw=str(lang_raw) if lang_raw else None,
        language_ietf=str(lang_ietf) if lang_ietf else None, title=title,
        disposition=disp, language=normalize_language(str(language_for_normalization) if language_for_normalization else None, title),
        forced=forced, sdh=sdh,
        image_based=codec in IMAGE_CODECS or codec not in TEXT_CODECS,
        commentary=commentary,
        signs=signs,
        default=bool(props.get("default_track", disp.get("default"))),
        mkv_track_id=int(mkv["id"]) if mkv and mkv.get("id") is not None else None,
        classification_sources={
            "forced": forced_source, "sdh": sdh_source,
            "commentary": commentary_source, "signs": signs_source,
        },
    )


def _metadata_matches(mkv: dict, stream: dict) -> bool:
    """Match only when shared metadata gives a unique, non-conflicting identity."""
    props = mkv.get("properties") or {}
    tags = stream.get("tags") or {}

    mkv_codec = _mkv_codec(mkv) or str(mkv.get("codec") or "").strip().lower()
    stream_codec = str(stream.get("codec_name", "")).strip().lower()
    if mkv_codec and stream_codec and mkv_codec != stream_codec:
        return False

    mkv_language = normalize_language(str(props.get("language_ietf") or props.get("language") or ""))
    stream_language = normalize_language(str(tags.get("language") or tags.get("LANGUAGE") or ""))
    if mkv_language and stream_language and mkv_language.split("-", 1)[0] != stream_language.split("-", 1)[0]:
        return False

    mkv_title = str(props.get("track_name") or "").strip().casefold()
    stream_title = str(tags.get("title") or "").strip().casefold()
    if mkv_title and stream_title and mkv_title != stream_title:
        return False

    language_matches = bool(mkv_language and stream_language)
    title_matches = bool(mkv_title and stream_title)
    codec_matches = bool(mkv_codec and stream_codec)
    return (codec_matches and (language_matches or title_matches)) or (language_matches and title_matches)


def probe_video(path: Path, ffprobe: str = "ffprobe", mkvmerge: str = "mkvmerge") -> list[SubtitleTrack]:
    """Prefer MKVToolNix for Matroska track discovery; FFprobe enriches stream indexes and is fallback."""
    is_matroska = path.suffix.lower() in {".mkv", ".mks"}
    mkv_tracks: list[dict] = []
    if is_matroska:
        try:
            payload = _run_json([mkvmerge, "-J", str(path)])
            mkv_tracks = [t for t in payload.get("tracks", []) if t.get("type") == "subtitles"]
        except (FileNotFoundError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
            LOG.warning("MKVToolNix could not analyze %s; falling back to FFprobe: %s", path.name, exc)

    # FFprobe is secondary for Matroska: it supplies global stream indexes for FFmpeg fallback.
    try:
        ff_payload = _run_json([ffprobe, "-v", "error", "-show_streams", "-of", "json", str(path)])
        ff_subs = [s for s in ff_payload.get("streams", []) if s.get("codec_type") == "subtitle"]
    except (FileNotFoundError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        if not mkv_tracks:
            raise
        LOG.warning("FFprobe unavailable for %s; FFmpeg stream indexes cannot be mapped safely: %s", path.name, exc)
        ff_subs = []

    if mkv_tracks:
        unmatched_mkv = set(range(len(mkv_tracks)))
        unmatched_ff = set(range(len(ff_subs)))
        matches: dict[int, int] = {}

        while unmatched_mkv and unmatched_ff:
            candidates = {
                i: [j for j in unmatched_ff if _metadata_matches(mkv_tracks[i], ff_subs[j])]
                for i in unmatched_mkv
            }
            reverse_counts = {
                j: sum(j in candidate_indexes for candidate_indexes in candidates.values())
                for j in unmatched_ff
            }
            unique_pairs = [
                (i, candidate_indexes[0])
                for i, candidate_indexes in candidates.items()
                if len(candidate_indexes) == 1 and reverse_counts[candidate_indexes[0]] == 1
            ]
            if not unique_pairs:
                break
            for i, j in unique_pairs:
                matches[i] = j
                unmatched_mkv.remove(i)
                unmatched_ff.remove(j)

        if unmatched_mkv:
            LOG.warning(
                "%d Matroska subtitle track(s) could not be matched reliably to FFprobe; "
                "FFmpeg fallback is disabled for those tracks.",
                len(unmatched_mkv),
            )
        return [
            _track_from_metadata(
                ff_subs[matches[i]] if i in matches else {},
                mkv,
                i,
            )
            for i, mkv in enumerate(mkv_tracks)
        ]

    return [_track_from_metadata(stream, None, i) for i, stream in enumerate(ff_subs)]

