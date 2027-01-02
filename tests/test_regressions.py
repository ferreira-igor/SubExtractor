import json
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subextractor.cli import probe_file, validate_languages
from subextractor.extractor import _run, map_remuxed_tracks, remux_alternative_with_ffmpeg
from subextractor.language import identify_language, select_language_candidates


class MovTextIntegrationTests(unittest.TestCase):
    @unittest.skipUnless(
        all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")),
        "requires real FFmpeg binaries",
    )
    def test_real_mp4_mov_text_is_converted_and_srt_content_is_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / "source.mp4"
            srt = root / "input.srt"
            remuxed = root / "remux.mkv"
            srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nMov text integration line\n\n", encoding="utf-8")
            subprocess.run([
                "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                "color=c=black:s=160x120:d=3", "-i", str(srt), "-c:v", "mpeg4",
                "-c:s", "mov_text", "-metadata:s:s:0", "language=eng", str(source),
            ], check=True)
            probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(source)
            ], check=True, capture_output=True, text=True)
            streams = json.loads(probe.stdout)["streams"]
            sub = next(x for x in streams if x["codec_type"] == "subtitle")
            tracks = [{"id": sub["index"], "codec": sub["codec_name"], "language": "eng",
                       "ietf": "", "title": "", "forced_flag": False,
                       "sdh_flag": False, "commentary_flag": False}]
            # The runtime used for this test may not include MKVToolNix. The
            # MP4 creation, FFprobe inspection, FFmpeg remux and SRT extraction
            # are real; only the post-remux MKVToolNix metadata response is
            # supplied so the production mapping logic can be exercised.
            with patch("subextractor.analyzer.probe_mkvmerge", return_value={
                "tracks": [{"id": 0, "type": "subtitles", "properties": {
                    "codec_id": "S_TEXT/UTF8", "language": "eng",
                    "flag_forced": False, "flag_hearing_impaired": False,
                    "flag_commentary": False,
                }}]
            }):
                mapping = remux_alternative_with_ffmpeg(source, tracks, remuxed)
            extracted = root / "result.srt"
            subprocess.run([
                "ffmpeg", "-v", "error", "-y", "-i", str(remuxed), "-map", "0:s:0",
                "-c:s", "srt", str(extracted),
            ], check=True)
            self.assertIn("Mov text integration line", extracted.read_text(encoding="utf-8-sig"))
            self.assertEqual(set(mapping), {sub["index"]})


class ProbeFallbackTests(unittest.TestCase):
    def test_mkvmerge_missing_codec_uses_ffprobe_stream_metadata(self):
        mkv_probe = {"container": {"type": "QuickTime/MP4"}, "tracks": [{
            "id": 2, "type": "subtitles", "properties": {"language": "eng"}
        }]}
        ff_probe = {"format": {"format_name": "mov,mp4"}, "streams": [{
            "index": 3, "codec_type": "subtitle", "codec_name": "mov_text",
            "tags": {"language": "eng"}, "disposition": {}
        }]}
        with patch("subextractor.cli.probe_mkvmerge", return_value=mkv_probe), \
             patch("subextractor.cli.probe_ffprobe", return_value=ff_probe):
            _, native, tracks, method = probe_file(Path("real.mp4"), True)
        self.assertFalse(native)
        self.assertEqual(method, "ffmpeg")
        self.assertEqual(tracks[0]["codec"], "mov_text")


    def test_ffprobe_fallback_rejects_fewer_subtitle_tracks_than_mkvmerge(self):
        mkv_probe = {"container": {"type": "QuickTime/MP4"}, "tracks": [
            {"id": 2, "type": "subtitles", "properties": {"language": "eng"}},
            {"id": 4, "type": "subtitles", "properties": {"language": "por"}},
        ]}
        ff_probe = {"format": {"format_name": "mov,mp4"}, "streams": [{
            "index": 3, "codec_type": "subtitle", "codec_name": "mov_text",
            "tags": {"language": "eng"}, "disposition": {}
        }]}
        with patch("subextractor.cli.probe_mkvmerge", return_value=mkv_probe), \
             patch("subextractor.cli.probe_ffprobe", return_value=ff_probe):
            _, _, tracks, method = probe_file(Path("real.mp4"), True)
        self.assertEqual(tracks, [])
        self.assertIn("incomplete fallback", method)


    def test_ffprobe_is_used_when_mkvmerge_finds_no_subtitle_tracks(self):
        mkv_probe = {"container": {"type": "QuickTime/MP4"}, "tracks": []}
        ff_probe = {"format": {"format_name": "mov,mp4"}, "streams": [{
            "index": 3, "codec_type": "subtitle", "codec_name": "mov_text",
            "tags": {"language": "eng"}, "disposition": {}
        }]}
        with patch("subextractor.cli.probe_mkvmerge", return_value=mkv_probe), \
             patch("subextractor.cli.probe_ffprobe", return_value=ff_probe):
            _, native, tracks, method = probe_file(Path("real.mp4"), True)
        self.assertFalse(native)
        self.assertEqual(method, "ffmpeg")
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0]["codec"], "mov_text")


class RemuxFlagIdentityTests(unittest.TestCase):
    def test_normal_and_forced_tracks_are_mapped_by_flags_after_id_changes(self):
        source = [
            {"id": 5, "codec": "S_TEXT/UTF8", "language": "eng", "title": "", "forced_flag": False},
            {"id": 8, "codec": "S_TEXT/UTF8", "language": "eng", "title": "", "forced_flag": True},
        ]
        remuxed = [
            {"id": 1, "codec": "S_TEXT/UTF8", "language": "eng", "title": "", "forced_flag": True},
            {"id": 0, "codec": "S_TEXT/UTF8", "language": "eng", "title": "", "forced_flag": False},
        ]
        self.assertEqual(map_remuxed_tracks(source, remuxed), {5: 0, 8: 1})

    def test_really_ambiguous_tracks_still_fail(self):
        source = [{"id": 5, "codec": "S_TEXT/UTF8", "language": "eng", "title": ""}]
        remuxed = [
            {"id": 0, "codec": "S_TEXT/UTF8", "language": "eng", "title": ""},
            {"id": 1, "codec": "S_TEXT/UTF8", "language": "eng", "title": ""},
        ]
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            map_remuxed_tracks(source, remuxed)


class LanguageTagRegressionTests(unittest.TestCase):
    def test_numeric_region_is_preserved(self):
        self.assertEqual(identify_language("spa", "es-419", ""), "es-419")

    def test_script_and_region_tag_is_accepted_and_selected(self):
        self.assertEqual(validate_languages("zh-Hans-CN"), ["zh-hans-cn"])
        candidates = [{"language": "zh-Hant-TW"}, {"language": "zh-Hans-CN"}]
        self.assertEqual(select_language_candidates(candidates, ["zh-Hans-CN"]), [candidates[1]])


class ProgressParsingTests(unittest.TestCase):
    def test_mkvtoolnix_gui_progress_is_parsed_and_repeated_values_suppressed(self):
        class FakeProcess:
            returncode = 0
            def __init__(self, *args, **kwargs):
                self.stdout = io.StringIO("#GUI#progress 25%\n#GUI#progress 25%\n#GUI#progress 100%\n")
            def wait(self): return 0
        with patch("subextractor.extractor.subprocess.Popen", FakeProcess), \
             patch("subextractor.extractor.LOG.info") as log:
            _run(["mkvextract", "--gui-mode", "tracks"], stage="Extraction")
        messages = [call.args[0] for call in log.call_args_list]
        self.assertEqual(messages, ["%s: %d%%", "%s: %d%%"])
        self.assertEqual([call.args[2] for call in log.call_args_list], [25, 100])


class MkvmergeForcedFlagTests(unittest.TestCase):
    def test_reads_real_mkvmerge_forced_track_property_name(self):
        from subextractor.analyzer import mkv_tracks
        probe = {"tracks": [{"id": 7, "type": "subtitles", "properties": {
            "codec_id": "S_TEXT/UTF8", "forced_track": True
        }}]}
        self.assertTrue(mkv_tracks(probe)[0]["forced_flag"])


class ProbeFailureAccountingTests(unittest.TestCase):
    def test_ffprobe_failure_after_missing_mkvmerge_codec_is_not_reported_as_no_subtitles(self):
        from subextractor.cli import main
        from subextractor.analyzer import ToolError
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "broken.mp4"
            media.touch()
            mkv_probe = {"container": {"type": "QuickTime/MP4"}, "tracks": [{
                "id": 2, "type": "subtitles", "properties": {"language": "eng"}
            }]}
            with patch("subextractor.cli.shutil.which", return_value="/usr/bin/tool"), \
                 patch("subextractor.cli.probe_mkvmerge", return_value=mkv_probe), \
                 patch("subextractor.cli.probe_ffprobe", side_effect=ToolError("ffprobe invalid data")):
                self.assertNotEqual(main([str(media), "--support-alternative-formats"]), 0)

    def test_invalid_mkv_track_id_fails_the_scan(self):
        from subextractor.cli import main
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "broken.mkv"
            media.touch()
            mkv_probe = {"container": {"type": "Matroska"}, "tracks": [{
                "type": "subtitles", "properties": {"codec_id": "S_TEXT/UTF8"}
            }]}
            with patch("subextractor.cli.shutil.which", return_value="/usr/bin/tool"), \
                 patch("subextractor.cli.probe_mkvmerge", return_value=mkv_probe), \
                 patch("subextractor.cli.publish_subtitle") as publish:
                self.assertEqual(main([str(media)]), 1)
            publish.assert_not_called()

    def test_invalid_ffprobe_stream_index_fails_with_ffprobe_diagnostic(self):
        from subextractor.cli import main
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "broken.mp4"
            media.touch()
            mkv_probe = {"container": {"type": "QuickTime/MP4"}, "tracks": [{
                "id": 2, "type": "subtitles", "properties": {}
            }]}
            ff_probe = {"streams": [{
                "codec_type": "subtitle", "codec_name": "mov_text"
            }]}
            with patch("subextractor.cli.shutil.which", return_value="/usr/bin/tool"), \
                 patch("subextractor.cli.probe_mkvmerge", return_value=mkv_probe), \
                 patch("subextractor.cli.probe_ffprobe", return_value=ff_probe) as ffprobe, \
                 self.assertLogs("subextractor", level="ERROR") as logs:
                self.assertEqual(main([str(media), "--support-alternative-formats"]), 1)
            self.assertEqual(ffprobe.call_count, 1)
            self.assertIn("invalid stream index", "\n".join(logs.output))

    def test_both_probes_failing_is_reported_as_a_scan_failure(self):
        from subextractor.analyzer import ToolError
        from subextractor.cli import main
        with tempfile.TemporaryDirectory() as td:
            media = Path(td) / "broken.mp4"
            media.touch()
            ff_probe = {"format": {"format_name": "mov,mp4"}, "streams": [{
                "codec_type": "subtitle", "codec_name": "mov_text"
            }]}
            with patch("subextractor.cli.shutil.which", return_value="/usr/bin/tool"), \
                 patch("subextractor.cli.probe_mkvmerge", side_effect=ToolError("invalid input")), \
                 patch("subextractor.cli.probe_ffprobe", return_value=ff_probe), \
                 self.assertLogs("subextractor", level="ERROR") as logs:
                self.assertEqual(main([str(media), "--support-alternative-formats"]), 1)
            self.assertIn("invalid stream index", "\n".join(logs.output))

    def test_invalid_mkv_id_can_fall_back_to_ffprobe(self):
        mkv_probe = {"container": {"type": "Matroska"}, "tracks": [{
            "type": "subtitles", "properties": {"codec_id": "S_TEXT/UTF8"}
        }]}
        ff_probe = {"format": {"format_name": "matroska"}, "streams": [{
            "index": 2, "codec_type": "subtitle", "codec_name": "subrip"
        }]}
        with patch("subextractor.cli.probe_mkvmerge", return_value=mkv_probe), \
             patch("subextractor.cli.probe_ffprobe", return_value=ff_probe):
            _, _, tracks, method = probe_file(Path("movie.mkv"), True)
        self.assertEqual(method, "ffmpeg")
        self.assertEqual(tracks[0]["id"], 2)


class RealMediaIntegrationTests(unittest.TestCase):
    @unittest.skipUnless(
        all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe", "mkvmerge", "mkvextract")),
        "requires FFmpeg and MKVToolNix binaries",
    )
    def test_real_mkv_forced_track_is_skipped_by_no_forced(self):
        from subextractor.analyzer import mkv_tracks, probe_mkvmerge
        from subextractor.cli import main
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            srt = root / "forced.srt"
            media = root / "forced.mkv"
            srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nForced only line\n\n", encoding="utf-8")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                "color=c=black:s=160x120:d=3", "-i", str(srt), "-map", "0:v",
                "-map", "1:s", "-c:v", "mpeg4", "-c:s", "srt",
                "-disposition:s:0", "forced", str(media)], check=True)
            self.assertTrue(mkv_tracks(probe_mkvmerge(media))[0]["forced_flag"])
            result = subprocess.run(["python3", str(Path(__file__).parents[1] / "subextractor.py"),
                str(media), "--no-forced"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse((root / "forced.eng.forced.srt").exists())
            self.assertEqual(list(root.glob("*.srt")), [srt])

    @unittest.skipUnless(
        all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe", "mkvmerge", "mkvextract")),
        "requires FFmpeg and MKVToolNix binaries",
    )
    def test_real_mp4_normal_and_forced_tracks_extract_to_correct_files(self):
        from subextractor.cli import main
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            normal, forced, media = root / "normal.srt", root / "forced.srt", root / "dual.mp4"
            normal.write_text("1\n00:00:00,000 --> 00:00:02,000\nNormal subtitle line\n\n", encoding="utf-8")
            forced.write_text("1\n00:00:00,000 --> 00:00:02,000\nForced subtitle line\n\n", encoding="utf-8")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                "color=c=black:s=160x120:d=3", "-i", str(normal), "-i", str(forced),
                "-map", "0:v", "-map", "1:s", "-map", "2:s", "-c:v", "mpeg4",
                "-c:s", "mov_text", "-disposition:s:0", "0", "-disposition:s:1",
                "forced", str(media)], check=True)
            result = subprocess.run(["python3", str(Path(__file__).parents[1] / "subextractor.py"),
                str(media), "--support-alternative-formats"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Normal subtitle line", (root / "dual.eng.srt").read_text(encoding="utf-8-sig"))
            self.assertIn("Forced subtitle line", (root / "dual.eng.forced.srt").read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    unittest.main()
