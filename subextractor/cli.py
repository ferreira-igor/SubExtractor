import argparse
import logging
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from . import __version__
from .analyzer import (
    IMAGE_CODECS, TEXT_CODECS, ToolError, ffmpeg_codec_to_mkv,
    ffprobe_tracks, mkv_tracks, probe_ffprobe, probe_mkvmerge,
)
from .classifier import classify_track, skip_reasons
from .extractor import (
    publish_subtitle, remux_alternative_with_ffmpeg,
    remux_alternative_with_mkvmerge,
)
from .language import identify_language, select_language_candidates
from .telegram import send_extraction_notifications

LOG = logging.getLogger("subextractor")

NATIVE_MEDIA_SUFFIXES = {".mkv", ".webm"}
ALTERNATIVE_MEDIA_SUFFIXES = NATIVE_MEDIA_SUFFIXES | {
    ".3g2", ".3gp", ".asf", ".avi", ".dv", ".dvr-ms", ".f4v",
    ".flv", ".m2t", ".m2ts", ".m2v", ".m4v", ".mjpeg", ".mjpg",
    ".mod", ".mov", ".mp4", ".mpg", ".mpeg", ".mts", ".mxf", ".nut",
    ".ogm", ".ogg", ".ogv", ".rm", ".rmvb", ".ts", ".vob",
    ".vro", ".webm", ".wmv", ".wtv", ".y4m",
}

def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="subextractor",
        description="Extract subtitle tracks from Matroska/WebM and optionally alternative containers."
    )
    p.add_argument("path", type=Path, help="Input media file or directory")
    p.add_argument("--langs", help="Comma-separated languages (e.g. en-US,pt-BR). Omit to extract all.")
    p.add_argument("--no-sdh", action="store_true", help="Ignore SDH / hearing-impaired subtitles.")
    p.add_argument("--no-forced", action="store_true", help="Ignore forced subtitles.")
    p.add_argument("--no-commentary", action="store_true", help="Ignore commentary subtitles.")
    p.add_argument("--no-ocr", action="store_true", help="Ignore image-based subtitles (PGS / VobSub).")
    p.add_argument("--support-alternative-formats", action="store_true",
                   help="Enable FFmpeg fallback when MKVToolNix cannot analyze or identify subtitle streams.")
    p.add_argument("--dry-run", action="store_true", help="Show planned extraction without writing files.")
    p.add_argument("--overwrite", action="store_true", help="Replace existing subtitle files.")
    p.add_argument(
        "--telegram-bot-token", default=os.getenv("TELEGRAM_BOT_TOKEN"),
        help="Telegram bot token (or set TELEGRAM_BOT_TOKEN). Optional.",
    )
    p.add_argument(
        "--telegram-chat-id", dest="telegram_chat_id",
        default=os.getenv("TELEGRAM_CHAT_ID"),
        help="Telegram destination chat ID (or set TELEGRAM_CHAT_ID). Optional.",
    )
    p.add_argument("--version", action="version", version=__version__)
    return p



def yes_no(value: bool) -> str:
    return "yes" if value else "no"


def source_language_tag(track: dict) -> str:
    language = track.get("language_source") or "und"
    ietf = track.get("ietf") or "not set"
    return f"{language} / {ietf}"


def log_track(track: dict, decision: str, *, include_flags: bool = True) -> None:
    """Print one subtitle track using the original Bash multi-line layout."""
    LOG.info("  TRACK #%s", track.get("id", "?"))
    LOG.info("    Codec:       %s", track.get("codec", "unknown"))
    language = track.get("language", "und")
    if include_flags:
        LOG.info("    Language:    %s (source tag: %s)", language, source_language_tag(track))
    else:
        LOG.info("    Language:    %s", language)
    LOG.info("    Title:       %s", track.get("title") or "<no title>")
    if include_flags:
        LOG.info("    Forced:      %s", yes_no(track.get("forced", False)))
        LOG.info("    SDH:         %s", yes_no(track.get("sdh", False)))
        LOG.info("    Commentary:  %s", yes_no(track.get("commentary", False)))
    LOG.info("    DECISION:    %s", decision)

def ensure_ocr_available(plans: list[tuple[dict, Path]]) -> bool:
    """Check pgsrip only when an actual OCR extraction is planned."""
    needs_ocr = any(track.get("mkv_codec") in IMAGE_CODECS for track, _ in plans)
    if not needs_ocr:
        return True
    if shutil.which("pgsrip"):
        return True
    LOG.error(
        "OCR dependency missing: 'pgsrip' is required to extract PGS/VobSub "
        "subtitles. Install pgsrip and ensure the 'pgsrip' command is in PATH."
    )
    return False


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(message)s", stream=sys.stdout)

def validate_languages(raw: str | None) -> list[str]:
    if not raw:
        return []
    langs = [x.strip().lower() for x in raw.split(",") if x.strip()]
    if not langs:
        raise ValueError("No languages provided.")
    for lang in langs:
        if not re.fullmatch(
            r"[a-z]{2,3}(?:-[a-z]{4})?(?:-(?:[a-z]{2}|[0-9]{3}))?", lang
        ):
            raise ValueError(f"Invalid language code: {lang}")
    return langs

def discover(path: Path, alternatives: bool) -> list[Path]:
    if path.is_file():
        return [path]
    suffixes = ALTERNATIVE_MEDIA_SUFFIXES if alternatives else NATIVE_MEDIA_SUFFIXES
    files = [
        item for item in path.rglob("*")
        if item.is_file() and item.suffix.lower() in suffixes
    ]
    return sorted(files, key=lambda item: str(item).casefold())

def probe_file(path: Path, alternatives: bool):
    try:
        probe = probe_mkvmerge(path)
        container = str((probe.get("container", {}) or {}).get("type") or "unknown")
        native = "Matroska" in container or "WebM" in container
        if not native and not alternatives:
            return container, native, [], "alternative format support is disabled"
        tracks = mkv_tracks(probe)
        # MKVToolNix can recognize MP4 containers while omitting codec_id for
        # mov_text streams. Use FFprobe's codec and stream index in that case.
        if alternatives and (
            not tracks or any(not track.get("codec") for track in tracks)
        ):
            try:
                ff_probe = probe_ffprobe(path)
                ff_tracks = ffprobe_tracks(ff_probe)
            except ToolError as ff_error:
                return container, native, [], (
                    "mkvmerge omitted subtitle codec metadata or found no subtitle "
                    f"tracks, and FFprobe failed: {ff_error}"
                )
            if tracks and len(ff_tracks) < len(tracks):
                return container, native, [], (
                    "mkvmerge omitted subtitle codec metadata; FFprobe reported "
                    "fewer subtitle tracks than MKVToolNix, refusing an incomplete fallback"
                )
            if ff_tracks and all(track.get("codec") for track in ff_tracks):
                return container, native, ff_tracks, "ffmpeg"
            if not ff_tracks and not tracks:
                return container, native, [], "ffmpeg"
            return container, native, [], (
                "mkvmerge omitted subtitle codec metadata and FFprobe did not "
                "identify usable subtitle streams"
            )
        return container, native, tracks, "mkvmerge"
    except (ToolError, FileNotFoundError) as mkv_error:
        if not alternatives:
            return "unknown", False, [], f"mkvmerge could not analyze file: {mkv_error}"
        try:
            probe = probe_ffprobe(path)
            fmt = (probe.get("format", {}) or {}).get("format_name", "unknown")
            return fmt, False, ffprobe_tracks(probe), "ffmpeg"
        except (ToolError, FileNotFoundError) as ff_error:
            return "unknown", False, [], f"both MKVToolNix and FFmpeg failed: {ff_error}"

def main(argv: list[str] | None = None) -> int:
    setup_logging()
    args = parser().parse_args(argv)
    try:
        requested = validate_languages(args.langs)
    except ValueError as exc:
        LOG.error("%s", exc); return 2
    if not args.path.exists():
        LOG.error("Input does not exist: %s", args.path); return 2
    if not args.path.is_file() and not args.path.is_dir():
        LOG.error("Input must be a regular media file or directory: %s", args.path)
        return 2
    missing = [
        command for command in ("mkvmerge", "mkvextract")
        if not shutil.which(command)
    ]
    if missing:
        LOG.error(
            "Required dependency missing: %s. Install MKVToolNix and ensure "
            "the command(s) are in PATH.", ", ".join(missing)
        )
        return 127
    if args.support_alternative_formats:
        missing_ffmpeg = [
            command for command in ("ffprobe", "ffmpeg")
            if not shutil.which(command)
        ]
        if missing_ffmpeg:
            LOG.error(
                "Optional-format support requires FFmpeg tools: %s. Install "
                "FFmpeg and ensure the command(s) are in PATH.",
                ", ".join(missing_ffmpeg),
            )
            return 127

    files = discover(args.path, args.support_alternative_formats)
    if not files:
        LOG.info("No candidate files found."); return 0

    counts = dict(
        analyzed=0, found=0, extracted=0, filtered=0, existing=0,
        unsupported=0, ocr_unavailable=0, failed=0,
    )
    missing_ocr_dependency = False
    with tempfile.TemporaryDirectory(prefix="subextractor-") as work:
        workdir = Path(work)
        for number, media in enumerate(files, 1):
            counts["analyzed"] += 1
            print("\n" + "=" * 60)
            LOG.info("ANALYZING FILE (%d/%d): %s", number, len(files), media)
            container, native, tracks, probe_method = probe_file(media, args.support_alternative_formats)
            if not tracks:
                if probe_method == "alternative format support is disabled":
                    LOG.info("CONTAINER: %s", container)
                    LOG.info("RESULT: ignored — %s (use --support-alternative-formats).", probe_method)
                elif probe_method not in {"mkvmerge", "ffmpeg"}:
                    counts["failed"] += 1
                    LOG.error("RESULT: subtitle analysis failed — %s", probe_method)
                elif container == "unknown":
                    counts["unsupported"] += 1
                    LOG.warning("RESULT: ignored — %s", probe_method)
                else:
                    LOG.info("CONTAINER: %s", container)
                    LOG.info("SUBTITLES: none found.")
                continue

            LOG.info("CONTAINER: %s (%s; probe=%s)", container, "native" if native else "alternative", probe_method)
            LOG.info("SUBTITLES: %d stream(s) found.", len(tracks))
            counts["found"] += len(tracks)
            candidates = []
            for raw in tracks:
                codec = raw["codec"]
                mkv_codec = codec if codec in TEXT_CODECS else ffmpeg_codec_to_mkv(codec)
                if not mkv_codec or mkv_codec not in TEXT_CODECS:
                    counts["unsupported"] += 1
                    LOG.warning("Unsupported subtitle codec '%s' in: %s", codec, media)
                    continue
                lang = identify_language(raw["language"], raw["ietf"], raw["title"])
                flags = classify_track(raw["title"], raw["forced_flag"], raw["sdh_flag"], raw["commentary_flag"])
                track = {
                    **raw,
                    "language_source": raw.get("language") or "und",
                    "mkv_codec": mkv_codec,
                    "language": lang,
                    **flags,
                }
                reasons = skip_reasons(track, args, mkv_codec)
                if reasons:
                    log_track(track, f"SKIP — {'; '.join(reasons)}")
                    counts["filtered"] += 1
                    continue
                candidates.append(track)

            selected = select_language_candidates(candidates, requested)
            selected_ids = {id(x) for x in selected}
            for c in candidates:
                if id(c) not in selected_ids:
                    requested_text = args.langs or ""
                    log_track(
                        c,
                        f"SKIP — language '{c['language']}' does not match --langs '{requested_text}'.",
                    )
                    counts["filtered"] += 1

            # Prefer text > PGS > VobSub within the same language and classification group.
            rank = {"S_TEXT/UTF8": 0, "S_TEXT/ASCII": 0, "S_TEXT/ASS": 0,
                    "S_TEXT/SSA": 0, "S_TEXT/WEBVTT": 0, "S_TEXT/USF": 0,
                    "S_HDMV/PGS": 1, "S_VOBSUB": 2}
            best = {}
            for t in selected:
                group = (t["language"].lower(), t["forced"], t["sdh"], t["commentary"], t["lyrics"])
                best[group] = min(best.get(group, 99), rank[t["mkv_codec"]])
            prioritized = []
            for t in selected:
                group = (t["language"].lower(), t["forced"], t["sdh"], t["commentary"], t["lyrics"])
                if rank[t["mkv_codec"]] == best[group]:
                    prioritized.append(t)
                else:
                    log_track(
                        t,
                        "SKIP — lower-priority format; a preferred format exists for the same language and track type.",
                        include_flags=False,
                    )
                    counts["filtered"] += 1

            name_counts = {}
            plans = []
            for t in prioritized:
                suffix = ""
                if t["sdh"]: suffix += ".sdh"
                if t["forced"]: suffix += ".forced"
                if t["commentary"]: suffix += ".commentary"
                if t["lyrics"]: suffix += ".lyrics"
                key = f'{t["language"]}{suffix}.srt' if t["mkv_codec"] in IMAGE_CODECS else f'{t["language"]}{suffix}.{TEXT_CODECS[t["mkv_codec"]]}'
                index = name_counts.get(key, 0); name_counts[key] = index + 1
                numbered = f"_{index}" if index else ""
                ext = TEXT_CODECS[t["mkv_codec"]]
                output = media.with_name(f"{media.stem}.{t['language']}{suffix}{numbered}.{ext}")
                if (output.exists() or output.is_symlink()) and not args.overwrite:
                    counts["existing"] += 1
                    log_track(
                        t,
                        f"SKIP — output already exists: {output} (use --overwrite to replace).",
                    )
                    continue
                log_track(t, f"SELECT — output: {output}")
                plans.append((t, output))

            if not plans:
                LOG.info("RESULT: no subtitle tracks matched the requested filters.")
                continue
            LOG.info("EXTRACTION PLAN: %d subtitle(s) selected.", len(plans))
            if args.dry_run:
                LOG.info("DRY RUN: no extraction performed.")
                continue
            if not ensure_ocr_available(plans):
                missing_ocr_dependency = True
                text_plans = []
                for track, output in plans:
                    if track.get("mkv_codec") in IMAGE_CODECS:
                        counts["ocr_unavailable"] += 1
                        log_track(
                            track,
                            "SKIP — OCR dependency 'pgsrip' is unavailable.",
                        )
                    else:
                        text_plans.append((track, output))
                plans = text_plans
                if not plans:
                    continue

            extraction_source = media
            extracted_subtitles: list[tuple[str, str]] = []
            try:
                if native and probe_method == "mkvmerge":
                    mapped = [(t["id"], t["mkv_codec"], out, t) for t, out in plans]
                else:
                    temp_mkv = workdir / f"alternative-{number}.mkv"
                    selected_tracks = [track for track, _ in plans]
                    if probe_method == "mkvmerge":
                        track_id_map = remux_alternative_with_mkvmerge(
                            media, selected_tracks, temp_mkv
                        )
                    else:
                        track_id_map = remux_alternative_with_ffmpeg(
                            media, selected_tracks, temp_mkv
                        )
                    missing_mappings = [
                        int(track["id"]) for track in selected_tracks
                        if int(track["id"]) not in track_id_map
                    ]
                    if missing_mappings:
                        raise RuntimeError(
                            "Subtitle track mapping incomplete after remux; "
                            f"missing original track IDs: {missing_mappings}. "
                            "No extraction was attempted."
                        )
                    extraction_source = temp_mkv
                    mapped = [
                        (
                            track_id_map[int(track["id"])],
                            track["mkv_codec"],
                            output,
                            track,
                        )
                        for track, output in plans
                    ]
                total_tracks = len(mapped)
                for position, (track_id, codec, output, track) in enumerate(mapped, start=1):
                    LOG.info("PROGRESS: subtitle %d/%d (%d%%) — track #%s",
                             position, total_tracks, round((position - 1) * 100 / total_tracks), track_id)
                    try:
                        LOG.info("EXTRACTING: source='%s' track=%s -> '%s'", extraction_source, track_id, output)
                        publish_subtitle(
                            extraction_source, track_id, output, codec, args.overwrite,
                            language=track["language"], forced=track["forced"],
                            sdh=track["sdh"], commentary=track["commentary"],
                        )
                        counts["extracted"] += 1
                        extracted_subtitles.append((media.name, output.name))
                        LOG.info("RESULT: extracted successfully -> %s", output)
                    except Exception as exc:
                        counts["failed"] += 1
                        LOG.error("RESULT: extraction failed for %s: %s", output, exc)
                    finally:
                        LOG.info("PROGRESS: subtitle %d/%d (%d%%) completed",
                                 position, total_tracks, round(position * 100 / total_tracks))
            except Exception as exc:
                counts["failed"] += len(plans)
                LOG.error("Alternative-container processing failed for %s: %s", media, exc)
            if extracted_subtitles:
                send_extraction_notifications(
                    args.telegram_bot_token, args.telegram_chat_id, extracted_subtitles
                )

    print("\n============================================================")
    print("========================== SUMMARY ========================")
    print(f"Files analyzed:             {counts['analyzed']}")
    print(f"Subtitle streams found:     {counts['found']}")
    print(f"Subtitles extracted:        {counts['extracted']}")
    print(f"Skipped by filters:         {counts['filtered']}")
    print(f"Skipped (already exist):    {counts['existing']}")
    print(f"Unsupported/unreadable:     {counts['unsupported']}")
    print(f"Skipped (OCR unavailable):  {counts['ocr_unavailable']}")
    print(f"Analysis/extraction failures: {counts['failed']}")
    if args.dry_run: print("Mode:                       DRY RUN (no files written)")
    if counts["failed"]:
        return 1
    return 127 if missing_ocr_dependency else 0
