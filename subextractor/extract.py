from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

from .models import SubtitleTrack
from .naming import output_path

LOG = logging.getLogger("subextractor")
TEXT_EXTENSIONS = {
    "subrip": "srt",
    "srt": "srt",
    "ass": "ass",
    "ssa": "ssa",
    "webvtt": "vtt",
    "mov_text": "srt",
    "text": "srt",
    "ttml": "srt",
    "stl": "srt",
}


def _run(command: list[str], *, capture: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, text=True, capture_output=capture, check=True)


def _language_for_babel(language: str):
    from babelfish import Language

    if language == "und":
        return Language("eng")
    parsed = Language.fromietf(language)
    if parsed is None:
        parsed = Language(language.split("-", 1)[0])
    return parsed


def _ocr_with_pgsrip(
    input_file: Path,
    output_dir: Path,
    language: str,
    reporter: Callable[[str], None] | None = None,
) -> Path:
    """Runs OCR on SUP/IDX files and returns the output path calculated by pgsrip."""
    try:
        from pgsrip import Options, pending, prepare, rip, scan
        from pgsrip.writers.srt import SrtWriter
    except ImportError as exc:
        raise RuntimeError("pgsrip==0.4.0 is not installed") from exc

    # The IDX header uses a two-letter ISO language code (e.g. pt), even
    # when the Matroska track is identified as pt-BR or pt-PT.
    ocr_language = language.split("-", 1)[0] if input_file.suffix.lower() == ".idx" else language
    options = Options(languages=frozenset({_language_for_babel(ocr_language)}), force=True)
    scanned = scan(str(input_file), options)
    subtitles = [
        subtitle
        for media in scanned.media
        for subtitle in pending(media.subtitles(options), options)
    ]
    if not subtitles:
        raise RuntimeError(f"pgsrip did not find an OCR track for language {ocr_language}")

    def report(message: str) -> None:
        LOG.debug("      pgsrip: %s", message)
        if reporter:
            reporter(str(message))

    prepare(subtitles, options, reporter=report)
    candidates: list[Path] = []

    for subtitle in subtitles:
        # rip() returns a boolean; the output path is calculated by the library.
        destination = Path(str(subtitle.output_path(SrtWriter)))
        LOG.debug("Destino calculado pelo pgsrip: %s", destination)
        result = rip(subtitle, options)
        if result and destination.is_file() and destination.stat().st_size > 0:
            candidates.append(destination)
            LOG.info("      OCR completed: %s", destination.name)
        else:
            LOG.warning("      pgsrip did not generate a valid SRT file at %s", destination)

    if not candidates:
        raise RuntimeError("pgsrip finished without producing a valid SRT file")
    if len(candidates) > 1:
        LOG.warning("pgsrip generated %d SRT files; using %s", len(candidates), candidates[0].name)
    return candidates[0]


def _ocr_in_subprocess(
    input_file: Path,
    output_dir: Path,
    language: str,
    reporter: Callable[[str], None] | None = None,
) -> Path:
    env = os.environ.copy()
    env["TMPDIR"] = str(output_dir)
    env["SUBEXTRACTOR_LOG_LEVEL"] = logging.getLevelName(LOG.getEffectiveLevel())
    process = subprocess.Popen(
        [sys.executable, "-m", "subextractor.ocr_worker", str(input_file), str(output_dir), language],
        env=env,
        start_new_session=(os.name == "posix"),
    )
    try:
        process.wait()
    except BaseException:
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            process.kill()
        process.wait()
        raise
    if process.returncode:
        raise RuntimeError(f"OCR process failed with exit code {process.returncode}")
    output = Path((output_dir / "ocr-result-path.txt").read_text(encoding="utf-8"))
    if reporter:
        reporter(f"OCR output: {output}")
    return output


def _ffmpeg_text_fallback(video: Path, track: SubtitleTrack, staged: Path, ffmpeg: str) -> None:
    stream_index = _ffmpeg_stream_index(track)
    codec_args = ["-c:s", "copy"] if track.codec in {"subrip", "srt", "ass", "ssa", "webvtt"} else ["-c:s", "srt"]
    command = [
        ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "warning",
        "-progress", "pipe:1", "-nostats", "-y", "-i", str(video),
        "-map", f"0:{stream_index}", *codec_args, str(staged),
    ]
    completed = _run(command)
    for line in (completed.stdout or "").splitlines():
        if line.startswith("out_time=") or line == "progress=end":
            LOG.debug("FFmpeg: %s", line)
    for line in (completed.stderr or "").splitlines():
        if line.strip():
            LOG.warning("FFmpeg: %s", line.strip())


def _ffmpeg_stream_index(track: SubtitleTrack) -> int:
    if track.stream_index is None:
        raise RuntimeError("FFprobe stream index unavailable; cannot safely map the track to FFmpeg")
    return track.stream_index


def _mkvextract_track(video: Path, track: SubtitleTrack, destination: Path, mkvextract: str) -> None:
    if track.mkv_track_id is None:
        raise RuntimeError("Matroska ID unavailable; cannot map the track to mkvextract")
    _run([mkvextract, "tracks", str(video), f"{track.mkv_track_id}:{destination}"])


def extract_track(
    video: Path,
    track: SubtitleTrack,
    *,
    overwrite: bool = False,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    mkvextract: str = "mkvextract",
    reporter: Callable[[str], None] | None = None,
) -> Path:
    if not track.codec or track.codec.strip().lower() in {"", "unknown"}:
        raise RuntimeError("subtitle codec is unknown and cannot be extracted safely")
    language = track.language or "und"
    extension = "srt" if track.image_based else TEXT_EXTENSIONS.get(track.codec, "srt")
    destination = output_path(video, language, track.sdh, track.forced, extension)
    destination.parent.mkdir(parents=True, exist_ok=True)

    LOG.info("    Extracting track %s (%s)...", track.stream_index, track.codec)
    with tempfile.TemporaryDirectory(prefix="subextractor-") as temp_name:
        tempdir = Path(temp_name)
        staged = tempdir / ("result." + extension)

        if track.image_based:
            raw_ext = ".sup" if track.codec == "hdmv_pgs_subtitle" else ".idx"
            raw = tempdir / ("source." + language + raw_ext)
            if track.codec in {"hdmv_pgs_subtitle", "dvd_subtitle"}:
                if video.suffix.lower() in {".mkv", ".mks"} and track.mkv_track_id is not None:
                    try:
                        LOG.info("    Extracting track data with MKVToolNix...")
                        _mkvextract_track(video, track, raw, mkvextract)
                    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
                        if track.codec == "dvd_subtitle":
                            raise RuntimeError(f"MKVToolNix could not extract VobSub: {exc}") from exc
                        if track.stream_index is None:
                            raise RuntimeError(
                                "MKVToolNix could not extract PGS and no reliable FFprobe stream index is available"
                            ) from exc
                        stream_index = track.stream_index
                        LOG.warning("MKVToolNix failed to extract PGS; trying FFmpeg: %s", exc)
                        _run([
                            ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "warning", "-y",
                            "-i", str(video), "-map", f"0:{stream_index}", "-c:s", "copy", str(raw),
                        ])
                elif track.codec == "hdmv_pgs_subtitle":
                    stream_index = _ffmpeg_stream_index(track)
                    LOG.info("    Extracting track data with FFmpeg...")
                    _run([
                        ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "warning", "-y",
                        "-i", str(video), "-map", f"0:{stream_index}", "-c:s", "copy", str(raw),
                    ])
                else:
                    raise RuntimeError("Embedded VobSub requires Matroska (.mkv/.mks) and a track ID from MKVToolNix")
            else:
                raise RuntimeError(f"image subtitle codec is not supported by OCR: {track.codec}")

            if not raw.exists() or raw.stat().st_size == 0:
                raise RuntimeError("no subtitle data was produced for OCR")

            LOG.info("    Running OCR (%s)...", language)
            ocr_output = _ocr_in_subprocess(raw, tempdir, language, reporter)
            if not ocr_output.exists() or ocr_output.stat().st_size == 0:
                raise RuntimeError("OCR did not produce a valid SRT file")
            os.replace(ocr_output, staged)
        else:
            extracted_with_mkvtoolnix = False
            if video.suffix.lower() in {".mkv", ".mks"} and track.mkv_track_id is not None:
                try:
                    LOG.info("    Extracting text track with MKVToolNix...")
                    _mkvextract_track(video, track, staged, mkvextract)
                    extracted_with_mkvtoolnix = True
                except (subprocess.CalledProcessError, FileNotFoundError) as exc:
                    LOG.warning("MKVToolNix failed on track %s; using FFmpeg: %s", track.stream_index, exc)
            if not extracted_with_mkvtoolnix:
                LOG.info("    Extracting text track with FFmpeg...")
                _ffmpeg_text_fallback(video, track, staged, ffmpeg)

        if not staged.exists() or staged.stat().st_size == 0:
            raise RuntimeError("extraction finished without producing a valid subtitle file")
        if destination.exists() and not overwrite:
            raise FileExistsError(f"output already exists: {destination}")
        temporary_output = None
        previous_mask = None
        try:
            if hasattr(signal, "pthread_sigmask"):
                previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
            with tempfile.NamedTemporaryFile(
                prefix=".subextractor-", suffix=".tmp", dir=destination.parent, delete=False
            ) as output:
                temporary_output = Path(output.name)
                if previous_mask is not None:
                    signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
                    previous_mask = None
                with staged.open("rb") as source:
                    shutil.copyfileobj(source, output)
            shutil.copymode(staged, temporary_output)
            if destination.exists() and not overwrite:
                raise FileExistsError(f"output already exists: {destination}")
            os.replace(temporary_output, destination)
        finally:
            try:
                if temporary_output is not None:
                    temporary_output.unlink(missing_ok=True)
            finally:
                if previous_mask is not None:
                    signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)

    LOG.info("    Saved file: %s", destination.name)
    return destination
