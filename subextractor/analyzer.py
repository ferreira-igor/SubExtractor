import json
import subprocess
from pathlib import Path

TEXT_CODECS = {
    "S_TEXT/UTF8": "srt", "S_TEXT/ASCII": "srt", "S_TEXT/ASS": "ass",
    "S_TEXT/SSA": "ssa", "S_TEXT/WEBVTT": "vtt", "S_TEXT/USF": "usf",
    "S_HDMV/PGS": "srt", "S_VOBSUB": "srt",
}
IMAGE_CODECS = {"S_HDMV/PGS", "S_VOBSUB"}

class ToolError(RuntimeError):
    """An external media tool failed or returned unusable output."""


def run_json(command: list[str], stage: str) -> dict:
    try:
        proc = subprocess.run(
            command, text=True, errors="replace",
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
    except OSError as exc:
        raise ToolError(
            f"{stage} failed: unable to execute '{command[0]}': {exc}"
        ) from exc
    if proc.returncode:
        details = proc.stderr.strip() or proc.stdout.strip() or "<no output>"
        raise ToolError(
            f"{stage} failed: '{command[0]}' exited with code "
            f"{proc.returncode}: {details}"
        )
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        details = proc.stdout.strip()[:1000] or "<empty output>"
        raise ToolError(
            f"{stage} failed: '{command[0]}' returned invalid JSON: "
            f"{exc}; output: {details}"
        ) from exc
    if not isinstance(result, dict):
        raise ToolError(
            f"{stage} failed: '{command[0]}' returned a JSON "
            f"{type(result).__name__}; expected an object"
        )
    return result

def probe_mkvmerge(path: Path) -> dict:
    return run_json(["mkvmerge", "-J", str(path)], "MKVToolNix analysis (mkvmerge)")

def probe_ffprobe(path: Path) -> dict:
    return run_json([
        "ffprobe", "-v", "error", "-show_streams", "-show_format",
        "-of", "json", str(path)
    ], "FFmpeg analysis (ffprobe)")

def mkv_tracks(probe: dict) -> list[dict]:
    result = []
    for raw in probe.get("tracks", []):
        if raw.get("type") != "subtitles":
            continue
        props = raw.get("properties") or {}
        try:
            track_id = int(raw["id"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ToolError(
                "MKVToolNix analysis (mkvmerge) returned a subtitle track "
                "with an invalid track ID"
            ) from exc
        result.append({
            "id": track_id, "codec": props.get("codec_id", ""),
            "language": props.get("language", "und"),
            "ietf": props.get("language_ietf", ""),
            "title": props.get("track_name", ""),
            "forced_flag": props.get("forced_track", props.get("flag_forced", False)),
            "sdh_flag": props.get("flag_hearing_impaired", False),
            "commentary_flag": props.get("flag_commentary", False),
            "source": "mkvmerge",
        })
    return result

def ffprobe_tracks(probe: dict) -> list[dict]:
    result = []
    for raw in probe.get("streams", []):
        if raw.get("codec_type") != "subtitle":
            continue
        tags = raw.get("tags", {}) or {}
        disposition = raw.get("disposition", {}) or {}
        codec = raw.get("codec_name", "")
        try:
            stream_id = int(raw["index"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ToolError(
                "FFmpeg analysis (ffprobe) returned a subtitle stream "
                "with an invalid stream index"
            ) from exc
        result.append({
            "id": stream_id, "codec": codec,
            "language": tags.get("language", "und"),
            "ietf": tags.get("language_ietf", ""),
            "title": tags.get("title", tags.get("handler_name", "")),
            "forced_flag": bool(disposition.get("forced", 0)),
            "sdh_flag": bool(disposition.get("hearing_impaired", 0)),
            "commentary_flag": bool(disposition.get("comment", 0)),
            "source": "ffmpeg",
        })
    return result

def ffmpeg_codec_to_mkv(codec: str) -> str:
    return {
        # Text subtitle codecs commonly reported by FFprobe.
        "subrip": "S_TEXT/UTF8", "srt": "S_TEXT/UTF8",
        "mov_text": "S_TEXT/UTF8", "text": "S_TEXT/UTF8",
        "tx3g": "S_TEXT/UTF8",
        "ass": "S_TEXT/ASS", "ssa": "S_TEXT/SSA",
        "webvtt": "S_TEXT/WEBVTT",
        # Image-based subtitle codecs.
        "hdmv_pgs_subtitle": "S_HDMV/PGS",
        "dvd_subtitle": "S_VOBSUB",
    }.get(str(codec or "").lower(), "")
