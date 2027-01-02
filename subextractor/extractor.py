import logging
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

from .analyzer import ffmpeg_codec_to_mkv, mkv_tracks
from .language import base_language

LOG = logging.getLogger("subextractor")


class ExternalToolError(RuntimeError):
    """An external command failed, including its stage and diagnostic output."""


def _run(command: list[str], stage: str | None = None) -> None:
    """Run a tool, forwarding output while retaining diagnostics for failures."""
    label = stage or "External command"
    try:
        proc = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", bufsize=1,
        )
    except OSError as exc:
        raise ExternalToolError(
            f"{label} failed: unable to execute '{command[0]}': {exc}"
        ) from exc

    output_lines: list[str] = []
    last_progress = None
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.strip()
        if not line:
            continue
        output_lines.append(line)
        if len(output_lines) > 80:
            output_lines.pop(0)
        match = re.search(
            r"(?:#GUI#progress\s+|progress[:= ]+)(\d{1,3})%",
            line, re.IGNORECASE,
        )
        if match:
            percent = max(0, min(100, int(match.group(1))))
            if percent != last_progress:
                LOG.info("%s: %d%%", label, percent)
                last_progress = percent
        else:
            LOG.info("%s", line)

    proc.stdout.close()
    return_code = proc.wait()
    if return_code:
        details = "\n".join(output_lines) or "<no output>"
        raise ExternalToolError(
            f"{label} failed: '{command[0]}' exited with code "
            f"{return_code}. Output: {details}"
        )


def _extract_tracks(source: Path, track_id: int, destination: Path) -> None:
    _run(
        ["mkvextract", "--gui-mode", "tracks", str(source),
         f"{track_id}:{destination}"],
        stage="MKVToolNix extraction (mkvextract)",
    )


def _find_pgsrip_output(temp_dir: Path, source_file: Path) -> Path:
    """Find the unique SRT belonging to one pgsrip input.

    pgsrip appends the detected language to the input stem, e.g. track7.en.srt.
    The temporary directory is isolated per track; the stem check additionally
    prevents an unrelated SRT from being mistaken for this track's output.
    """
    # Each OCR invocation runs in a fresh per-track directory. VobSub IDX
    # metadata may override the language encoded in the input filename, so
    # identify the result by uniqueness rather than assuming pgsrip's output
    # stem must match the input stem.
    candidates = sorted(
        (
            path for path in temp_dir.iterdir()
            if path.is_file() and path.suffix.lower() == ".srt"
        ),
        key=lambda path: path.name.casefold(),
    )
    if len(candidates) != 1:
        names = ", ".join(path.name for path in candidates) or "<none>"
        raise RuntimeError(
            f"OCR output validation failed for '{source_file.name}': "
            f"expected exactly one matching SRT, found {len(candidates)}: {names}"
        )
    generated = candidates[0]
    if generated.stat().st_size == 0:
        raise RuntimeError(f"pgsrip produced an empty subtitle: {generated.name}")
    return generated


def _validate_destination(output: Path, overwrite: bool) -> None:
    if not output.parent.exists():
        raise FileNotFoundError(
            f"Destination directory does not exist: {output.parent}"
        )
    if not output.parent.is_dir():
        raise NotADirectoryError(
            f"Destination parent is not a directory: {output.parent}"
        )
    if output.is_dir():
        raise IsADirectoryError(f"Output path is a directory: {output}")
    if (output.exists() or output.is_symlink()) and not overwrite:
        raise FileExistsError(
            f"Output already exists: {output} (use --overwrite to replace it)"
        )
    # Test actual directory write access rather than relying only on os.access(),
    # which can be misleading under elevated privileges and ACLs.
    try:
        with tempfile.NamedTemporaryFile(
            prefix=".subextractor-write-test-", dir=output.parent, delete=True
        ):
            pass
    except PermissionError as exc:
        raise PermissionError(
            f"Destination directory is not writable: {output.parent}: {exc}"
        ) from exc
    except OSError as exc:
        raise OSError(
            f"Unable to prepare destination directory '{output.parent}': {exc}"
        ) from exc


def _pgsrip_input_stem(
    output: Path, language: str | None, *,
    forced: bool = False, sdh: bool = False, commentary: bool = False,
) -> str:
    """Build a pgsrip-compatible stem, independent of the final sidecar name.

    pgsrip parses language and flags from .sup/.idx filenames. Its supported
    flag order is forced, sdh, commentary; project-specific suffixes such as
    lyrics and duplicate counters must not be passed to that parser.
    """
    if not language:
        return output.stem

    parts = ["track", language]
    if forced:
        parts.append("forced")
    if sdh:
        parts.append("sdh")
    if commentary:
        parts.append("commentary")
    return ".".join(parts)


def publish_subtitle(
    source: Path, track_id: int, output: Path, codec: str,
    overwrite: bool = False, *, language: str | None = None,
    forced: bool = False, sdh: bool = False, commentary: bool = False,
) -> None:
    _validate_destination(output, overwrite)

    # All extraction and OCR intermediates live in the container's temporary
    # filesystem (normally /tmp), not beside the media file. Only after a
    # complete, non-empty subtitle has been generated do we stage it beside the
    # destination and atomically publish the final filename.
    with tempfile.TemporaryDirectory(prefix="subextractor-") as temp_name:
        temp_dir = Path(temp_name)
        stem = _pgsrip_input_stem(
            output, language, forced=forced, sdh=sdh, commentary=commentary
        )
        if codec == "S_HDMV/PGS":
            temp_file = temp_dir / f"{stem}.sup"
            _extract_tracks(source, track_id, temp_file)
            if not temp_file.is_file() or temp_file.stat().st_size == 0:
                raise RuntimeError(
                    "PGS extraction failed: mkvextract did not produce a "
                    "non-empty .sup file."
                )
            LOG.info("OCR: running pgsrip on PGS subtitle '%s'.", temp_file)
            _run(["pgsrip", str(temp_file)], stage="OCR (pgsrip, PGS)")
            generated = _find_pgsrip_output(temp_dir, temp_file)
        elif codec == "S_VOBSUB":
            temp_file = temp_dir / f"{stem}.idx"
            _extract_tracks(source, track_id, temp_file)
            sub_file = temp_file.with_suffix(".sub")
            if (
                not temp_file.is_file() or not sub_file.is_file()
                or temp_file.stat().st_size == 0 or sub_file.stat().st_size == 0
            ):
                raise RuntimeError(
                    "VobSub extraction failed: mkvextract did not produce a "
                    "complete, non-empty .idx/.sub pair."
                )
            LOG.info("OCR: running pgsrip on VobSub subtitle '%s'.", temp_file)
            _run(["pgsrip", str(temp_file)], stage="OCR (pgsrip, VobSub)")
            generated = _find_pgsrip_output(temp_dir, temp_file)
        else:
            temp_file = temp_dir / f"{output.name}.partial"
            _extract_tracks(source, track_id, temp_file)
            generated = temp_file

        if not generated.is_file() or generated.stat().st_size == 0:
            raise RuntimeError(
                f"Extraction validation failed: no non-empty subtitle was "
                f"produced for track {track_id}."
            )

        # /tmp and /media may be different filesystems in Docker, so the
        # generated file cannot be renamed directly. Copy it to a hidden
        # staging file on the destination filesystem, then publish atomically.
        # This staging file is created only after extraction/OCR has succeeded.
        staged_fd = -1
        staged_name: str | None = None
        try:
            staged_fd, staged_name = tempfile.mkstemp(
                prefix=".subextractor-publish-",
                suffix=".partial",
                dir=output.parent,
            )
            os.close(staged_fd)
            staged_fd = -1

            staged = Path(staged_name)
            shutil.copyfile(generated, staged)
            # mkstemp creates files as 0600. Publish new subtitles as 0644 so
            # media servers and other readers can access them. On overwrite,
            # preserve the existing sidecar's mode.
            if output.is_symlink():
                # Replacing a symlink should create a regular, readable sidecar;
                # do not inherit permissions from the symlink's target.
                publish_mode = 0o644
            else:
                try:
                    publish_mode = stat.S_IMODE(output.stat().st_mode)
                except FileNotFoundError:
                    publish_mode = 0o644
            os.chmod(staged, publish_mode)
            if not staged.is_file() or staged.stat().st_size == 0:
                raise RuntimeError(
                    f"Publication staging failed: copied subtitle is empty: {staged}"
                )

            # With overwrite disabled, hard-link publication is atomic and
            # cannot replace a file created by another process after validation.
            if overwrite:
                os.replace(staged, output)
            else:
                os.link(staged, output)
        except FileExistsError as exc:
            raise FileExistsError(
                f"Output already exists: {output} (use --overwrite to replace it)"
            ) from exc
        except PermissionError as exc:
            raise PermissionError(
                f"Permission denied while publishing subtitle to '{output}': {exc}"
            ) from exc
        finally:
            if staged_fd >= 0:
                os.close(staged_fd)
            if staged_name:
                try:
                    os.unlink(staged_name)
                except FileNotFoundError:
                    pass


def _normalized_codec(track: dict) -> str:
    codec = str(track.get("codec") or "")
    return codec if codec.startswith("S_") else ffmpeg_codec_to_mkv(codec)


def _track_candidates(source_track: dict, remuxed_tracks: list[dict]) -> list[dict]:
    """Find remuxed tracks by codec and metadata, never by list position."""
    source_codec = _normalized_codec(source_track)
    source_language = base_language(str(source_track.get("language") or "und"))
    source_title = str(source_track.get("title") or "").strip().casefold()

    candidates = [
        track for track in remuxed_tracks
        if _normalized_codec(track) == source_codec
    ]
    # Flags survive remuxing and distinguish otherwise identical tracks, such
    # as a normal subtitle and its forced counterpart. Compare only indicators
    # present on both sides; unknown metadata is not treated as a mismatch.
    for flag in ("forced_flag", "sdh_flag", "commentary_flag"):
        if flag in source_track:
            candidates = [
                track for track in candidates
                if flag in track and bool(track[flag]) == bool(source_track[flag])
            ]
    if not candidates:
        return []

    # Prefer language matches where both sides carry a meaningful language tag.
    if source_language != "und":
        language_matches = [
            track for track in candidates
            if base_language(str(track.get("language") or "und")) == source_language
        ]
        if language_matches:
            candidates = language_matches
        else:
            candidates = [
                track for track in candidates
                if base_language(str(track.get("language") or "und")) == "und"
            ]

    # Track titles disambiguate same-language tracks. Unknown metadata may be
    # used as a fallback, but known conflicting metadata must never be accepted.
    if source_title:
        title_matches = [
            track for track in candidates
            if str(track.get("title") or "").strip().casefold() == source_title
        ]
        if title_matches:
            candidates = title_matches
        else:
            candidates = [
                track for track in candidates
                if not str(track.get("title") or "").strip()
            ]

    return candidates


def map_remuxed_tracks(
    source_tracks: list[dict], remuxed_tracks: list[dict]
) -> dict[int, int]:
    """Return original-ID -> remuxed-ID mappings using track metadata."""
    available = list(remuxed_tracks)
    mapping: dict[int, int] = {}
    for source_track in source_tracks:
        source_id = int(source_track["id"])
        candidates = _track_candidates(source_track, available)
        if len(candidates) != 1:
            reason = "no matching track" if not candidates else "ambiguous matching tracks"
            raise RuntimeError(
                f"Remux track mapping failed for original track ID {source_id}: "
                f"{reason}; refusing to extract a potentially incorrect subtitle."
            )
        matched = candidates[0]
        mapping[source_id] = int(matched["id"])
        available.remove(matched)
    return mapping


def remux_alternative_with_mkvmerge(
    source: Path, selected_tracks: list[dict], destination: Path
) -> dict[int, int]:
    selected_ids = [int(track["id"]) for track in selected_tracks]
    ids = ",".join(map(str, selected_ids))
    _run([
        "mkvmerge", "-o", str(destination), "--no-video", "--no-audio",
        "--no-buttons", "--no-attachments", "--no-chapters",
        "--subtitle-tracks", ids, str(source)
    ], stage="Alternative-container remux (mkvmerge)")
    from .analyzer import probe_mkvmerge
    probe = probe_mkvmerge(destination)
    remuxed_tracks = mkv_tracks(probe)
    return map_remuxed_tracks(selected_tracks, remuxed_tracks)


def remux_alternative_with_ffmpeg(
    source: Path, selected_tracks: list[dict], destination: Path
) -> dict[int, int]:
    """Remux selected FFprobe stream indexes and verify the output track mapping."""
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source),
    ]
    for track in selected_tracks:
        command += ["-map", f"0:{int(track['id'])}"]
    command += ["-c:s", "copy"]
    # mov_text is valid in MP4 but not a Matroska subtitle codec. Convert only
    # those mapped streams to SubRip; leave every other subtitle codec copied.
    for output_index, track in enumerate(selected_tracks):
        if str(track.get("codec") or "").lower() == "mov_text":
            command += [f"-c:s:{output_index}", "srt"]
    command.append(str(destination))
    _run(command, stage="Alternative-container remux (ffmpeg)")
    from .analyzer import probe_mkvmerge
    probe = probe_mkvmerge(destination)
    remuxed_tracks = mkv_tracks(probe)
    return map_remuxed_tracks(selected_tracks, remuxed_tracks)
