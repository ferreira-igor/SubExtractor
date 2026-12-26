from __future__ import annotations

import argparse
from contextlib import contextmanager
import errno
import logging
import os
import shutil
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

from . import __version__
from .extract import extract_track
from .languages import parse_language_list
from .models import ExtractionResult, RunSummary, SubtitleTrack
from .naming import existing_sidecar, output_path
from .probe import probe_video
from .selection import Filters, select_tracks

VIDEO_EXTENSIONS = {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".webm", ".ts", ".m2ts"}
LOG = logging.getLogger("subextractor")
SEPARATOR = "─" * 76
HEADER = "═" * 76
LOCK_PATH = Path("/tmp/subextractor.lock") if os.name == "posix" else Path(tempfile.gettempdir()) / "subextractor.lock"


@contextmanager
def _scan_lock() -> Iterator[bool]:
    flags = os.O_CREAT | (os.O_RDONLY if os.name == "posix" else os.O_RDWR)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(LOCK_PATH, flags, 0o666)
    try:
        try:
            if os.name == "posix":
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "sim"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="subextractor",
        description="Finds and extracts embedded subtitles from video files.",
        epilog=(
            "Examples:\n"
            "  subextractor '/media/Filmes' --languages en,pt,pt-BR\n"
            "  subextractor filme.mkv --no-forced --no-sdh\n"
            "  subextractor ./videos --exclude-image --dry-run -v"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", type=Path, help="video file or directory (recursive search)")
    parser.add_argument("--languages", default=os.getenv("SUBEXTRACTOR_LANGUAGES"), help="comma-separated languages (e.g. en,pt,pt-BR)")
    parser.add_argument("--include-forced", dest="include_forced", action="store_true", default=_env_bool("SUBEXTRACTOR_INCLUDE_FORCED", True))
    parser.add_argument("--no-forced", dest="include_forced", action="store_false", help="exclude forced tracks")
    parser.add_argument("--include-sdh", dest="include_sdh", action="store_true", default=_env_bool("SUBEXTRACTOR_INCLUDE_SDH", True))
    parser.add_argument("--no-sdh", dest="include_sdh", action="store_false", help="exclude SDH/HOH tracks")
    parser.add_argument("--exclude-image", action="store_true", default=_env_bool("SUBEXTRACTOR_EXCLUDE_IMAGE", False), help="exclude PGS/VobSub and other image-based subtitles")
    parser.add_argument("--include-commentary", dest="exclude_commentary", action="store_false", default=_env_bool("SUBEXTRACTOR_EXCLUDE_COMMENTARY", True), help="include commentary tracks")
    parser.add_argument("--include-signs", dest="exclude_signs", action="store_false", default=_env_bool("SUBEXTRACTOR_EXCLUDE_SIGNS", True), help="include signs, songs, lyrics, and karaoke tracks")
    parser.add_argument("--unknown-language", choices=("ignore", "extract"), default=os.getenv("SUBEXTRACTOR_UNKNOWN_LANGUAGE", "ignore"), help="how to handle unknown languages")
    parser.add_argument("--overwrite", action="store_true", default=_env_bool("SUBEXTRACTOR_OVERWRITE", False), help="overwrite existing output files")
    parser.add_argument("--dry-run", action="store_true", default=_env_bool("SUBEXTRACTOR_DRY_RUN", False), help="analyze and report decisions without creating files")
    env_log_level = os.getenv("SUBEXTRACTOR_LOG_LEVEL", "INFO").upper()
    log_level = env_log_level if env_log_level in {"DEBUG", "INFO", "WARNING", "ERROR"} else "INFO"
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default=log_level)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--mkvextract", default="mkvextract")
    parser.add_argument("--mkvmerge", default="mkvmerge")
    return parser


def discover(input_path: Path) -> list[Path]:
    if input_path.is_file():
        if input_path.suffix.lower() not in VIDEO_EXTENSIONS:
            raise ValueError(f"unsupported file extension: {input_path.suffix}")
        return [input_path]
    if input_path.is_dir():
        return sorted(path for path in input_path.rglob("*") if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS)
    raise FileNotFoundError(input_path)


def _configure_logging(level: str) -> None:
    class MultilineFormatter(logging.Formatter):
        def format(self, record: logging.LogRecord) -> str:
            timestamp = self.formatTime(record, "%H:%M:%S")
            level_name = record.levelname
            message = record.getMessage()
            lines = message.splitlines() or [""]
            return "\n".join(f"{timestamp} | {level_name:<7} | {line}" for line in lines)

    handler = logging.StreamHandler()
    handler.setFormatter(MultilineFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level))
    logging.getLogger("pgsrip").setLevel(getattr(logging, level))


def _section(title: str) -> None:
    LOG.info(SEPARATOR)
    LOG.info(" %s", title)
    LOG.info(SEPARATOR)


def _track_description(track: SubtitleTrack) -> str:
    language = track.language or "unknown language"
    title = track.title.strip() if track.title else ""
    return f"{language} — {title}" if title else language


def _track_details(track: SubtitleTrack) -> None:
    LOG.info("  Media track      : %s", track.stream_index if track.stream_index is not None else "unavailable")
    LOG.info("  Matroska ID      : %s", track.mkv_track_id if track.mkv_track_id is not None else "n/a")
    LOG.info("  Container language : %s", track.language_raw or "n/a")
    LOG.info("  IETF language      : %s", track.language_ietf or "n/a")
    LOG.info("  Language used   : %s", track.language or "unknown")
    LOG.info("  Title            : %s", repr(track.title) if track.title else "(no title)")
    LOG.info("  Codec            : %s", track.codec)
    LOG.info("  Type           : %s", "image/OCR" if track.image_based else "text")
    LOG.info("  Forced         : %s (%s)", "yes" if track.forced else "no", track.classification_sources.get("forced") or "no indication")
    LOG.info("  SDH/HOH        : %s (%s)", "yes" if track.sdh else "no", track.classification_sources.get("sdh") or "no indication")
    LOG.info("  Commentary    : %s (%s)", "yes" if track.commentary else "no", track.classification_sources.get("commentary") or "no indication")
    LOG.info("  Signs/songs    : %s (%s)", "yes" if track.signs else "no", track.classification_sources.get("signs") or "no indication")


def run(args: argparse.Namespace) -> RunSummary:
    summary = RunSummary()
    videos = discover(args.input)
    filters = Filters(
        languages=parse_language_list(args.languages),
        include_forced=args.include_forced,
        include_sdh=args.include_sdh,
        exclude_image=args.exclude_image,
        exclude_commentary=args.exclude_commentary,
        exclude_signs=args.exclude_signs,
        unknown_language=args.unknown_language,
    )
    summary.videos = len(videos)

    LOG.info(HEADER)
    LOG.info(" SubExtractor %s", __version__)
    LOG.info(HEADER)
    LOG.info("Input             : %s", args.input)
    LOG.info("Videos found      : %d", len(videos))
    LOG.info("Languages         : %s", ", ".join(filters.languages) if filters.languages else "all (subject to filters)")
    LOG.info("Mode              : %s", "dry run" if args.dry_run else "extraction")
    LOG.info("Overwrite         : %s", "yes" if args.overwrite else "no")

    if not videos:
        LOG.warning("No videos found in %s", args.input)

    for video_number, video in enumerate(videos, start=1):
        started = time.monotonic()
        _section(f"VIDEO {video_number}/{len(videos)} — {video.name}")
        LOG.info("Path: %s", video)
        try:
            tracks = probe_video(video, args.ffprobe, args.mkvmerge)
        except Exception as exc:
            LOG.error("Failed to analyze video: %s", exc)
            summary.failed += 1
            continue

        chosen = select_tracks(tracks, filters)
        summary.selected += len(chosen)
        LOG.info("Subtitle tracks found: %d", len(tracks))
        LOG.info("Selected tracks             : %d", len(chosen))

        if LOG.isEnabledFor(logging.DEBUG):
            _section("TRACK INVENTORY")
            for track in tracks:
                LOG.debug(
                    "Track %s | codec=%s | container_language=%s | ietf_language=%s | normalized_language=%s | title=%r | decision=%s",
                    track.stream_index, track.codec, track.language_raw or "n/a",
                    track.language_ietf or "n/a", track.language or "unknown",
                    track.title or "(no title)", track.decision or "not selected",
                )

        if not chosen:
            LOG.info("No tracks match the configured filters.")
            continue

        requested = set(filters.languages or [])
        generic_languages = {language for language in requested if "-" not in language}
        available_languages = {track.language for track in chosen}
        existing_by_track: dict[int, Path | None] = {}
        if not args.overwrite:
            for track in chosen:
                language = track.language or "und"
                base = language.split("-", 1)[0]
                # An explicitly requested variant must match its own sidecar.
                generic_match = {base} if base in generic_languages and language not in requested else set()
                if language == base and base in generic_languages:
                    generic_match = {base}
                existing = existing_sidecar(video, language, track.sdh, track.forced, generic_match)
                if not existing and language == base and base not in generic_languages:
                    missing_variants = {
                        item for item in requested
                        if item.startswith(base + "-") and item not in available_languages
                    }
                    variant_sidecars = [
                        existing_sidecar(video, item, track.sdh, track.forced)
                        for item in missing_variants
                    ]
                    if variant_sidecars and all(variant_sidecars):
                        existing = variant_sidecars[0]
                existing_by_track[id(track)] = existing

        for track_number, track in enumerate(chosen, start=1):
            LOG.info(SEPARATOR)
            LOG.info(" SELECTED TRACK %d/%d — %s", track_number, len(chosen), _track_description(track))
            LOG.info(SEPARATOR)
            _track_details(track)
            language = track.language or "und"
            extension = "srt" if track.image_based else {
                "subrip": "srt", "srt": "srt", "ass": "ass", "ssa": "ssa",
                "webvtt": "vtt", "mov_text": "srt", "text": "srt", "ttml": "srt", "stl": "srt",
            }.get(track.codec, "srt")
            target = output_path(video, language, track.sdh, track.forced, extension)

            if not args.overwrite:
                existing = existing_by_track[id(track)]
                if existing:
                    LOG.info("SKIPPED — a matching subtitle already exists: %s", existing.name)
                    summary.skipped += 1
                    summary.results.append(ExtractionResult(video, track, existing, "skipped", "existing sidecar"))
                    continue

            if "-" not in language and language not in requested:
                fallback_for = sorted(
                    item for item in requested
                    if item.startswith(language + "-") and item not in available_languages
                )
                if fallback_for:
                    LOG.info("Using generic %s track as fallback for: %s", language, ", ".join(fallback_for))

            if args.dry_run:
                LOG.info("DRY RUN — would extract to: %s", target.name)
                summary.skipped += 1
                summary.results.append(ExtractionResult(video, track, target, "dry-run"))
                continue

            try:
                output = extract_track(
                    video, track, overwrite=args.overwrite,
                    ffmpeg=args.ffmpeg, ffprobe=args.ffprobe,
                    mkvextract=args.mkvextract,
                    reporter=lambda msg: LOG.debug("pgsrip: %s", msg),
                )
                LOG.info("SUCCESS — subtitle saved: %s", output.name)
                summary.succeeded += 1
                summary.results.append(ExtractionResult(video, track, output, "success"))
            except Exception as exc:
                detail = getattr(exc, "stderr", None) or getattr(exc, "stdout", None)
                LOG.error("FAILED — track %s (%s): %s", track.stream_index, track.codec, exc)
                if isinstance(detail, str) and detail.strip():
                    LOG.debug("Detalhes do processo externo:\n%s", detail.strip())
                summary.failed += 1
                summary.results.append(ExtractionResult(video, track, None, "failed", str(exc)))

        LOG.info("Video processing completed in %.1fs", time.monotonic() - started)

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.log_level)

    try:
        with _scan_lock() as acquired:
            if not acquired:
                LOG.info("Skipping scan: another SubExtractor scan is already running.")
                return 0
            return _run_locked(args)
    except OSError as exc:
        LOG.error("Unable to acquire the scan lock: %s", exc)
        return 2


def _run_locked(args: argparse.Namespace) -> int:
    required = [args.ffprobe] if args.dry_run else [args.ffmpeg, args.ffprobe]
    for binary in dict.fromkeys(required):
        if shutil.which(binary) is None:
            LOG.error("Required executable not found in PATH: %s", binary)
            return 2

    started = time.monotonic()
    try:
        summary = run(args)
    except Exception as exc:
        LOG.error("Execution error: %s", exc)
        return 2

    _section("FINAL SUMMARY")
    LOG.info("Videos scanned          : %d", summary.videos)
    LOG.info("Tracks selected         : %d", summary.selected)
    LOG.info("Successful extractions  : %d", summary.succeeded)
    LOG.info("Skipped/dry runs         : %d", summary.skipped)
    LOG.info("Failures                : %d", summary.failed)
    LOG.info("Total time              : %.1fs", time.monotonic() - started)
    LOG.info(HEADER)
    return 1 if summary.failed else 0


if __name__ == "__main__":
    sys.exit(main())
