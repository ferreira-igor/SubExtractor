from pathlib import Path
from argparse import Namespace
import subprocess
import pytest
from subextractor.models import SubtitleTrack
from subextractor.extract import extract_track
from subextractor.cli import build_parser, run


@pytest.fixture(autouse=True)
def isolate_scan_lock(tmp_path, monkeypatch):
    monkeypatch.setattr("subextractor.cli.LOCK_PATH", tmp_path / "scan.lock")


def test_text_extraction_and_atomic_preservation(tmp_path, monkeypatch):
    video = tmp_path / 'my film.mkv'; video.write_bytes(b'video')
    track = SubtitleTrack(3, 'subrip', 'eng', language='en')
    def fake_run(cmd, **kwargs):
        out = Path(cmd[-1]); out.write_text('new subtitle')
        return subprocess.CompletedProcess(cmd, 0, '', '')
    monkeypatch.setattr('subextractor.extract._run', fake_run)
    dest = tmp_path / 'my film.en.srt'; dest.write_text('old subtitle')
    with pytest.raises(FileExistsError):
        extract_track(video, track)
    assert dest.read_text() == 'old subtitle'
    out = extract_track(video, track, overwrite=True)
    assert out.read_text() == 'new subtitle'

def test_failed_extraction_keeps_old_file(tmp_path, monkeypatch):
    video = tmp_path / 'movie.mkv'; video.write_bytes(b'video')
    dest = tmp_path / 'movie.en.srt'; dest.write_text('previous')
    track = SubtitleTrack(0, 'subrip', 'eng', language='en')
    def fail(cmd, **kwargs): raise subprocess.CalledProcessError(1, cmd, stderr='failure')
    monkeypatch.setattr('subextractor.extract._run', fail)
    with pytest.raises(subprocess.CalledProcessError):
        extract_track(video, track, overwrite=True)
    assert dest.read_text() == 'previous'
    assert not list(tmp_path.glob('.subextractor-*'))

def test_unknown_codec_is_not_extracted(tmp_path):
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    track = SubtitleTrack(0, "unknown", "eng", language="en")
    with pytest.raises(RuntimeError, match="codec is unknown"):
        extract_track(video, track)
    assert not list(tmp_path.glob("*.srt"))

def test_pgs_and_vobsub_are_forwarded_to_ocr(tmp_path, monkeypatch):
    video = tmp_path / 'movie.mkv'; video.write_bytes(b'video')
    calls = []
    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == 'ffprobe':
            return subprocess.CompletedProcess(cmd, 0, '{"streams":[{"index":2,"id":"0x2"}]}', '')
        if cmd[0] == 'mkvextract':
            Path(cmd[-1].split(':', 1)[-1]).write_bytes(b'raw')
        else:
            Path(cmd[-1]).write_bytes(b'raw')
        return subprocess.CompletedProcess(cmd, 0, '', '')
    def fake_ocr(raw, tempdir, lang, reporter=None):
        out = tempdir / 'ocr.srt'; out.write_text('1\n00:00:00,000 --> 00:00:01,000\nhello\n')
        return out
    monkeypatch.setattr('subextractor.extract._run', fake_run)
    monkeypatch.setattr('subextractor.extract._ocr_in_subprocess', fake_ocr)
    for codec in ('hdmv_pgs_subtitle', 'dvd_subtitle'):
        track = SubtitleTrack(2, codec, 'eng', language='en', image_based=True, mkv_track_id=2)
        result = extract_track(video, track, overwrite=True)
        assert result.exists()
    assert sum(1 for c in calls if c[0] == 'mkvextract') == 2
    assert sum(1 for c in calls if c[0] == 'mkvextract') == 2

@pytest.mark.parametrize("codec", ["hdmv_pgs_subtitle", "dvd_subtitle"])
@pytest.mark.parametrize("ocr_fails", [False, True])
def test_image_extraction_uses_system_temp_directory(tmp_path, monkeypatch, codec, ocr_fails):
    import os
    import tempfile

    media = tmp_path / "media"
    media.mkdir()
    system_temp = tmp_path / "container-tmp"
    system_temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(system_temp))
    video = media / "movie.mkv"
    video.write_bytes(b"video")
    track = SubtitleTrack(2, codec, "eng", language="en", image_based=True, mkv_track_id=2)
    real_replace = os.replace

    def replace_within_filesystem(source, destination):
        source, destination = Path(source), Path(destination)
        assert source.parent == destination.parent
        real_replace(source, destination)

    def fake_extract(video, track, raw, mkvextract):
        assert raw.parent.parent == system_temp
        assert not list(media.glob(".subextractor-*"))
        raw.write_bytes(b"raw")

    def fake_ocr(raw, tempdir, language, reporter):
        assert raw.parent == tempdir
        assert tempdir.parent == system_temp
        if ocr_fails:
            raise RuntimeError("OCR failed")
        result = tempdir / "ocr.srt"
        result.write_text("converted subtitle")
        return result

    monkeypatch.setattr("subextractor.extract.os.replace", replace_within_filesystem)
    monkeypatch.setattr("subextractor.extract._mkvextract_track", fake_extract)
    monkeypatch.setattr("subextractor.extract._ocr_in_subprocess", fake_ocr)

    if ocr_fails:
        with pytest.raises(RuntimeError, match="OCR failed"):
            extract_track(video, track)
        assert not (media / "movie.en.srt").exists()
    else:
        assert extract_track(video, track).read_text() == "converted subtitle"
    assert not list(media.glob(".subextractor-*"))
    assert not list(system_temp.iterdir())

def test_failed_final_copy_cleans_up_and_preserves_existing_output(tmp_path, monkeypatch):
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    destination = tmp_path / "movie.en.srt"
    destination.write_text("previous")
    track = SubtitleTrack(2, "subrip", "eng", language="en")

    def fake_run(cmd, **kwargs):
        Path(cmd[-1]).write_text("new subtitle")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def failed_copy(source, output):
        output.write(b"partial")
        raise OSError("copy failed")

    monkeypatch.setattr("subextractor.extract._run", fake_run)
    monkeypatch.setattr("subextractor.extract.shutil.copyfileobj", failed_copy)
    with pytest.raises(OSError, match="copy failed"):
        extract_track(video, track, overwrite=True)
    assert destination.read_text() == "previous"
    assert not list(tmp_path.glob(".subextractor-*"))

def test_ocr_worker_returns_output_from_separate_process(tmp_path, monkeypatch):
    import os
    from subextractor.extract import _ocr_in_subprocess

    fake_package = tmp_path / "fake-packages"
    package = fake_package / "pgsrip"
    writers = package / "writers"
    writers.mkdir(parents=True)
    (writers / "__init__.py").write_text("")
    (writers / "srt.py").write_text("class SrtWriter: pass\n")
    (package / "__init__.py").write_text("""
import os
from pathlib import Path
from types import SimpleNamespace

class Options:
    def __init__(self, **kwargs): pass
class Subtitle:
    def output_path(self, writer):
        return Path(os.environ["TMPDIR"]) / "converted.srt"
subtitle = Subtitle()
def scan(path, options):
    return SimpleNamespace(media=[SimpleNamespace(subtitles=lambda options: [subtitle])])
def pending(subtitles, options): return subtitles
def prepare(subtitles, options, reporter): pass
def rip(subtitle, options):
    subtitle.output_path(None).write_text("converted subtitle")
    return True
""")
    monkeypatch.setenv("PYTHONPATH", str(fake_package) + os.pathsep + os.environ.get("PYTHONPATH", ""))
    source = tmp_path / "source.en.sup"
    source.write_bytes(b"image subtitle")

    result = _ocr_in_subprocess(source, tmp_path, "en")

    assert result == tmp_path / "converted.srt"
    assert result.read_text() == "converted subtitle"

def test_dry_run_does_not_create_files(tmp_path, monkeypatch):
    video = tmp_path / 'movie.mkv'; video.write_bytes(b'video')
    track = SubtitleTrack(0, 'subrip', 'eng', language='en')
    monkeypatch.setattr('subextractor.cli.probe_video', lambda *a: [track])
    args = build_parser().parse_args([str(video), '--dry-run'])
    summary = run(args)
    assert summary.skipped == 1
    assert not (tmp_path / 'movie.en.srt').exists()

def test_invalid_log_level_environment_defaults_to_info(monkeypatch):
    monkeypatch.setenv('SUBEXTRACTOR_LOG_LEVEL', 'verbose')
    args = build_parser().parse_args(['movie.mkv'])
    assert args.log_level == 'INFO'

def test_generic_language_skips_tracks_when_regional_sidecar_exists(tmp_path, monkeypatch):
    video = tmp_path / 'movie.mkv'
    video.write_bytes(b'video')
    existing = tmp_path / 'movie.pt-BR.srt'
    existing.write_text('existing subtitle')
    tracks = [
        SubtitleTrack(0, 'subrip', 'por', language='pt'),
        SubtitleTrack(1, 'subrip', 'por-BR', language='pt-BR'),
        SubtitleTrack(2, 'subrip', 'por-PT', language='pt-PT'),
    ]
    monkeypatch.setattr('subextractor.cli.probe_video', lambda *args: tracks)
    args = build_parser().parse_args([str(video), '--languages', 'pt', '--dry-run'])

    summary = run(args)

    assert summary.skipped == 3
    assert all(result.output == existing for result in summary.results)

@pytest.mark.parametrize(
    "requested,available,existing,expected",
    [
        ("pt", ["pt", "pt-BR", "pt-PT"], [], ["pt", "pt-BR", "pt-PT"]),
        ("pt", ["pt", "pt-BR", "pt-PT"], ["pt"], []),
        ("pt", ["pt", "pt-BR", "pt-PT"], ["pt-BR"], []),
        ("pt-BR", ["pt", "pt-BR"], ["pt"], ["pt-BR"]),
        ("pt-BR", ["pt", "pt-BR"], [], ["pt-BR"]),
        ("pt-BR", ["pt", "pt-PT"], [], ["pt"]),
        ("pt-BR", ["pt-PT"], [], []),
        ("pt-BR", ["pt"], ["pt-BR"], []),
        ("pt-BR", ["pt"], ["pt"], []),
        ("pt,pt-BR", ["pt", "pt-BR", "pt-PT"], ["pt"], ["pt-BR"]),
        ("pt,pt-BR", ["pt", "pt-BR", "pt-PT"], [], ["pt", "pt-BR", "pt-PT"]),
        ("pt-BR,pt-PT", ["pt", "pt-BR"], [], ["pt", "pt-BR"]),
        ("pt-BR,pt-PT", ["pt", "pt-BR"], ["pt-PT"], ["pt-BR"]),
        ("en-US", ["en"], [], ["en"]),
    ],
)
def test_language_requests_and_existing_sidecars(tmp_path, monkeypatch, requested, available, existing, expected):
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    for language in existing:
        (tmp_path / f"movie.{language}.srt").write_text("existing")
    tracks = [SubtitleTrack(i, "subrip", language, language=language)
              for i, language in enumerate(available)]
    monkeypatch.setattr("subextractor.cli.probe_video", lambda *args: tracks)
    extracted = []

    def fake_extract(video, track, **kwargs):
        extracted.append(track.language)
        path = video.with_name(f"{video.stem}.{track.language}.srt")
        path.write_text("extracted")
        return path

    monkeypatch.setattr("subextractor.cli.extract_track", fake_extract)
    args = build_parser().parse_args([str(video), "--languages", requested])
    summary = run(args)

    assert extracted == expected
    assert summary.failed == 0

def test_specific_fallback_uses_eligible_tracks_after_filters(tmp_path, monkeypatch):
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    tracks = [
        SubtitleTrack(0, "subrip", "pt-BR", language="pt-BR", forced=True),
        SubtitleTrack(1, "subrip", "pt", language="pt"),
    ]
    monkeypatch.setattr("subextractor.cli.probe_video", lambda *args: tracks)
    args = build_parser().parse_args([str(video), "--languages", "pt-BR", "--no-forced", "--dry-run"])

    summary = run(args)

    assert [(result.status, result.output.name) for result in summary.results] == [
        ("dry-run", "movie.pt.srt"),
    ]

def test_generic_sidecar_does_not_satisfy_different_flags(tmp_path, monkeypatch):
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    (tmp_path / "movie.pt.srt").write_text("ordinary")
    track = SubtitleTrack(0, "subrip", "pt-BR", language="pt-BR", forced=True)
    monkeypatch.setattr("subextractor.cli.probe_video", lambda *args: [track])
    args = build_parser().parse_args([str(video), "--languages", "pt", "--dry-run"])

    summary = run(args)

    assert [(result.status, result.output.name) for result in summary.results] == [
        ("dry-run", "movie.pt-BR.forced.srt"),
    ]

def test_generic_overwrite_does_not_skip_existing_variants(tmp_path, monkeypatch):
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    (tmp_path / "movie.pt.srt").write_text("existing")
    tracks = [SubtitleTrack(i, "subrip", language, language=language)
              for i, language in enumerate(["pt", "pt-BR"])]
    monkeypatch.setattr("subextractor.cli.probe_video", lambda *args: tracks)
    args = build_parser().parse_args([str(video), "--languages", "pt", "--overwrite", "--dry-run"])

    summary = run(args)

    assert [result.status for result in summary.results] == ["dry-run", "dry-run"]

def test_error_counts_and_exit_code(tmp_path, monkeypatch):
    from subextractor.cli import main
    video = tmp_path / 'movie.mkv'; video.write_bytes(b'video')
    monkeypatch.setattr('subextractor.cli.shutil.which', lambda x: '/bin/' + x)
    monkeypatch.setattr('subextractor.cli.probe_video', lambda *a: (_ for _ in ()).throw(RuntimeError('probe failed')))
    assert main([str(video)]) == 1

def test_scan_lock_error_is_reported(tmp_path, monkeypatch, caplog):
    from subextractor.cli import main
    monkeypatch.setattr("subextractor.cli.LOCK_PATH", tmp_path / "missing" / "scan.lock")
    monkeypatch.setattr("subextractor.cli._configure_logging", lambda level: None)
    assert main([str(tmp_path)]) == 2
    assert "Unable to acquire the scan lock" in caplog.text

def test_mkvtoolnix_is_optional_at_startup(tmp_path, monkeypatch):
    from subextractor.cli import main
    video = tmp_path / 'movie.mkv'
    video.write_bytes(b'video')
    checked = []

    def which(binary):
        checked.append(binary)
        return '/bin/' + binary

    monkeypatch.setattr('subextractor.cli.shutil.which', which)
    monkeypatch.setattr('subextractor.cli.probe_video', lambda *args: [])

    assert main([str(video)]) == 0
    assert checked == ['ffmpeg', 'ffprobe']

def test_synthetic_ffmpeg_text_roundtrip(tmp_path):
    import shutil
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('FFmpeg/FFprobe are not available')
    video = tmp_path / 'sample with spaces.mkv'
    subs = tmp_path / 'captions.srt'
    subs.write_text('1\n00:00:00,000 --> 00:00:01,000\nsynthetic caption\n', encoding='utf-8')
    made = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=160x90:d=1',
                           '-i', str(subs), '-c:v', 'mpeg4', '-c:s', 'srt', '-shortest', str(video)],
                          capture_output=True, text=True)
    if made.returncode:
        pytest.skip('FFmpeg has no suitable encoder/container: ' + made.stderr[-300:])
    from subextractor.probe import probe_video
    from subextractor.selection import select_tracks, Filters
    tracks = probe_video(video)
    chosen = select_tracks(tracks, Filters(languages=None, unknown_language='extract'))
    # The synthetic SRT track has no language metadata; use unknown-language extraction.
    assert len(chosen) == 1
    result = extract_track(video, chosen[0])
    assert result.read_text(encoding='utf-8').find('synthetic caption') >= 0


def test_mkvtoolnix_is_primary_for_text_and_ffmpeg_is_fallback(tmp_path, monkeypatch):
    from subextractor.extract import extract_track
    video = tmp_path / "movie.mkv"; video.write_bytes(b"video")
    track = SubtitleTrack(4, "subrip", "eng", language="en", mkv_track_id=9)
    calls = []
    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == "mkvextract":
            Path(cmd[-1].split(":", 1)[1]).write_text("mkv subtitle")
        elif cmd[0] == "ffmpeg":
            Path(cmd[-1]).write_text("ffmpeg subtitle")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr("subextractor.extract._run", fake_run)
    result = extract_track(video, track, overwrite=True)
    assert result.read_text() == "mkv subtitle"
    assert [c[0] for c in calls] == ["mkvextract"]

    calls.clear()
    def failing_mkv(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == "mkvextract":
            raise subprocess.CalledProcessError(1, cmd, stderr="unsupported")
        Path(cmd[-1]).write_text("ffmpeg fallback")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr("subextractor.extract._run", failing_mkv)
    result = extract_track(video, track, overwrite=True)
    assert result.read_text() == "ffmpeg fallback"
    assert [c[0] for c in calls] == ["mkvextract", "ffmpeg"]


def test_mkvmerge_is_primary_source_for_matroska_metadata(tmp_path, monkeypatch):
    from subextractor.probe import probe_video
    video = tmp_path / "movie.mkv"; video.write_bytes(b"video")
    calls = []
    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == "mkvmerge":
            return subprocess.CompletedProcess(cmd, 0, '{"tracks":[{"id":24,"type":"subtitles","codec":"SubRip/SRT","properties":{"language":"por","language_ietf":"pt-BR","track_name":"Brasil","default_track":true}}]}', "")
        return subprocess.CompletedProcess(cmd, 0, '{"streams":[{"index":23,"codec_type":"subtitle","codec_name":"subrip","tags":{"language":"por"},"disposition":{"default":0}}]}', "")
    monkeypatch.setattr("subextractor.probe.subprocess.run", fake_run)
    tracks = probe_video(video)
    assert calls[0][0:2] == ["mkvmerge", "-J"]
    assert tracks[0].mkv_track_id == 24
    assert tracks[0].stream_index == 23
    assert tracks[0].language == "pt-BR"
    assert tracks[0].title == "Brasil"
    assert tracks[0].default is True


@pytest.mark.parametrize("ffprobe_available", [True, False])
def test_substationalpha_codec_id_selects_and_extracts_dialogue(tmp_path, monkeypatch, ffprobe_available):
    import json
    from subextractor.probe import probe_video
    from subextractor.selection import Filters, select_tracks

    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    mkv_tracks = [
        {"id": 3, "type": "subtitles", "codec": "SubStationAlpha",
         "properties": {"codec_id": "S_TEXT/ASS", "language": "eng", "track_name": "Signs@EMBER"}},
        {"id": 4, "type": "subtitles", "codec": "SubStationAlpha",
         "properties": {"codec_id": "S_TEXT/ASS", "language": "eng", "track_name": "Dialogue@NF"}},
    ]
    streams = [
        {"index": 3, "codec_type": "subtitle", "codec_name": "ass",
         "tags": {"language": "eng", "title": "Signs@EMBER"}},
        {"index": 4, "codec_type": "subtitle", "codec_name": "ass",
         "tags": {"language": "eng", "title": "Dialogue@NF"}},
    ]

    def fake_probe(cmd, **kwargs):
        if cmd[0] == "mkvmerge":
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"tracks": mkv_tracks}), "")
        if not ffprobe_available:
            raise FileNotFoundError("ffprobe")
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"streams": streams}), "")

    def fake_extract(cmd, **kwargs):
        assert cmd[0] == "mkvextract"
        assert cmd[-1].startswith("4:")
        Path(cmd[-1].split(":", 1)[1]).write_text("[Events]\nDialogue")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("subextractor.probe.subprocess.run", fake_probe)
    monkeypatch.setattr("subextractor.extract._run", fake_extract)
    tracks = probe_video(video)
    chosen = select_tracks(tracks, Filters(languages=["en"]))

    assert len(chosen) == 1
    assert chosen[0].mkv_track_id == 4
    assert chosen[0].codec == "ass"
    assert chosen[0].image_based is False
    assert chosen[0].stream_index == (4 if ffprobe_available else None)
    assert extract_track(video, chosen[0]).name == "movie.en.ass"


def test_substationalpha_codec_id_distinguishes_ssa():
    from subextractor.probe import _track_from_metadata

    track = _track_from_metadata({}, {"id": 4, "codec": "SubStationAlpha",
                                      "properties": {"codec_id": "S_TEXT/SSA"}}, 0)
    assert track.codec == "ssa"
    assert track.image_based is False


def test_probe_matches_matroska_tracks_by_metadata_not_position(tmp_path, monkeypatch):
    from subextractor.probe import probe_video

    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")

    def fake_run(cmd, **kwargs):
        if cmd[0] == "mkvmerge":
            return subprocess.CompletedProcess(
                cmd, 0,
                '{"tracks":['
                '{"id":4,"type":"subtitles","codec":"SubRip/SRT","properties":{"language":"eng","track_name":"English"}},'
                '{"id":9,"type":"subtitles","codec":"SubRip/SRT","properties":{"language":"por","track_name":"Portuguese"}}'
                ']}', "")
        return subprocess.CompletedProcess(
            cmd, 0,
            '{"streams":['
            '{"index":12,"codec_type":"subtitle","codec_name":"subrip","tags":{"language":"por","title":"Portuguese"}},'
            '{"index":15,"codec_type":"subtitle","codec_name":"subrip","tags":{"language":"eng","title":"English"}}'
            ']}', "")

    monkeypatch.setattr("subextractor.probe.subprocess.run", fake_run)
    tracks = probe_video(video)

    assert [track.mkv_track_id for track in tracks] == [4, 9]
    assert [track.stream_index for track in tracks] == [15, 12]


def test_probe_leaves_ambiguous_mkv_stream_unmapped_when_counts_differ(tmp_path, monkeypatch):
    from subextractor.probe import probe_video

    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")

    def fake_run(cmd, **kwargs):
        if cmd[0] == "mkvmerge":
            return subprocess.CompletedProcess(
                cmd, 0,
                '{"tracks":['
                '{"id":4,"type":"subtitles","codec":"SubRip/SRT","properties":{"language":"eng"}},'
                '{"id":9,"type":"subtitles","codec":"SubRip/SRT","properties":{"language":"eng"}}'
                ']}', "")
        return subprocess.CompletedProcess(
            cmd, 0,
            '{"streams":[{"index":12,"codec_type":"subtitle","codec_name":"subrip","tags":{"language":"eng"}}]}',
            "")

    monkeypatch.setattr("subextractor.probe.subprocess.run", fake_run)
    tracks = probe_video(video)

    assert [track.stream_index for track in tracks] == [None, None]
    assert [track.mkv_track_id for track in tracks] == [4, 9]


def test_probe_maps_unique_mkv_stream_when_track_counts_differ(tmp_path, monkeypatch):
    from subextractor.probe import probe_video

    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")

    def fake_run(cmd, **kwargs):
        if cmd[0] == "mkvmerge":
            return subprocess.CompletedProcess(
                cmd, 0,
                '{"tracks":['
                '{"id":4,"type":"subtitles","codec":"SubRip/SRT","properties":{"language":"eng","track_name":"English"}},'
                '{"id":9,"type":"subtitles","codec":"SubRip/SRT","properties":{"language":"por","track_name":"Portuguese"}}'
                ']}', "")
        return subprocess.CompletedProcess(
            cmd, 0,
            '{"streams":[{"index":12,"codec_type":"subtitle","codec_name":"subrip",'
            '"tags":{"language":"por","title":"Portuguese"}}]}', "")

    monkeypatch.setattr("subextractor.probe.subprocess.run", fake_run)
    tracks = probe_video(video)

    assert [track.stream_index for track in tracks] == [None, 12]
    assert [track.mkv_track_id for track in tracks] == [4, 9]


def test_mkv_fallback_does_not_guess_stream_index(tmp_path, monkeypatch):
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    track = SubtitleTrack(None, "subrip", "eng", language="en", mkv_track_id=4)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd[0])
        raise subprocess.CalledProcessError(1, cmd, stderr="extract failed")

    monkeypatch.setattr("subextractor.extract._run", fake_run)

    with pytest.raises(RuntimeError, match="FFprobe stream index unavailable"):
        extract_track(video, track)

    assert calls == ["mkvextract"]


def test_probe_preserves_container_language_ietf_and_title(tmp_path, monkeypatch):
    from subextractor.probe import probe_video
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    def fake_run(cmd, **kwargs):
        if cmd[0] == "mkvmerge":
            return subprocess.CompletedProcess(
                cmd, 0,
                '{"tracks":[{"id":7,"type":"subtitles","codec":"SubRip/SRT",'
                '"properties":{"language":"por","language_ietf":"pt-BR",'
                '"track_name":"Brazilian[BR]"}}]}', "")
        return subprocess.CompletedProcess(
            cmd, 0,
            '{"streams":[{"index":4,"codec_type":"subtitle","codec_name":"subrip"}]}', "")
    monkeypatch.setattr("subextractor.probe.subprocess.run", fake_run)
    track = probe_video(video)[0]
    assert track.language_raw == "por"
    assert track.language_ietf == "pt-BR"
    assert track.language == "pt-BR"
    assert track.title == "Brazilian[BR]"


def test_logs_include_original_title_and_media_language(tmp_path, monkeypatch, caplog):
    import logging
    video = tmp_path / "movie.mkv"
    video.write_bytes(b"video")
    track = SubtitleTrack(
        4, "subrip", "por", "Brazilian[BR]", language="pt-BR",
        language_ietf="pt-BR", mkv_track_id=7)
    monkeypatch.setattr("subextractor.cli.probe_video", lambda *a: [track])
    args = build_parser().parse_args([str(video), "--dry-run"])
    with caplog.at_level(logging.INFO, logger="subextractor"):
        run(args)
    log = "\n".join(record.getMessage() for record in caplog.records)
    assert "Container language : por" in log
    assert "IETF language      : pt-BR" in log
    assert "Language used   : pt-BR" in log
    assert "Title            : 'Brazilian[BR]'" in log


def test_pgsrip_uses_its_output_path_and_base_language_for_vobsub(tmp_path, monkeypatch):
    import sys
    import types
    from pathlib import Path
    from subextractor.extract import _ocr_with_pgsrip

    source = tmp_path / "source.pt-BR.idx"
    source.write_text("idx")
    expected = tmp_path / "source.pt.srt"
    seen_languages = []

    class FakeLanguage:
        @classmethod
        def fromietf(cls, value):
            seen_languages.append(value)
            return value

        def __new__(cls, value):
            seen_languages.append(value)
            return value

    class FakeOptions:
        def __init__(self, languages, force):
            self.languages = languages
            self.force = force

    class FakeSubtitle:
        track = types.SimpleNamespace(id=0)

        def output_path(self, writer):
            return expected

    subtitle = FakeSubtitle()
    media = types.SimpleNamespace(subtitles=lambda options: [subtitle])
    scanned = types.SimpleNamespace(media=[media])

    pgsrip = types.ModuleType("pgsrip")
    pgsrip.Options = FakeOptions
    pgsrip.pending = lambda items, options: items
    pgsrip.prepare = lambda *args, **kwargs: None
    pgsrip.scan = lambda *args, **kwargs: scanned

    def fake_rip(item, options):
        expected.write_text("subtitle")
        return True

    pgsrip.rip = fake_rip
    writers = types.ModuleType("pgsrip.writers")
    writers.__path__ = []
    srt_module = types.ModuleType("pgsrip.writers.srt")
    srt_module.SrtWriter = type("SrtWriter", (), {})
    babelfish = types.ModuleType("babelfish")
    babelfish.Language = FakeLanguage

    monkeypatch.setitem(sys.modules, "pgsrip", pgsrip)
    monkeypatch.setitem(sys.modules, "pgsrip.writers", writers)
    monkeypatch.setitem(sys.modules, "pgsrip.writers.srt", srt_module)
    monkeypatch.setitem(sys.modules, "babelfish", babelfish)

    result = _ocr_with_pgsrip(source, tmp_path, "pt-BR")
    assert result == expected
    assert result.read_text() == "subtitle"
    assert "pt" in seen_languages
    assert "pt-BR" not in seen_languages
