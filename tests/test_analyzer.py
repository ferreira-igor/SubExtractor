import unittest
from pathlib import Path
from unittest.mock import patch

from subextractor.analyzer import (
    ToolError, ffmpeg_codec_to_mkv, run_json,
)
from subextractor.cli import probe_file


class AnalyzerCodecTests(unittest.TestCase):
    def test_mov_text_maps_to_utf8(self):
        self.assertEqual(ffmpeg_codec_to_mkv("mov_text"), "S_TEXT/UTF8")

    def test_common_text_codecs_map_to_text_tracks(self):
        expected = {
            "subrip": "S_TEXT/UTF8",
            "srt": "S_TEXT/UTF8",
            "text": "S_TEXT/UTF8",
            "tx3g": "S_TEXT/UTF8",
            "ass": "S_TEXT/ASS",
            "ssa": "S_TEXT/SSA",
            "webvtt": "S_TEXT/WEBVTT",
        }
        for codec, mkv_codec in expected.items():
            with self.subTest(codec=codec):
                self.assertEqual(ffmpeg_codec_to_mkv(codec), mkv_codec)

    def test_failed_probe_includes_stage_and_stderr(self):
        with patch(
            "subextractor.analyzer.subprocess.run",
            return_value=type("Result", (), {
                "returncode": 1, "stderr": "invalid media", "stdout": ""
            })(),
        ):
            with self.assertRaisesRegex(ToolError, "Test probe.*invalid media"):
                run_json(["missing-tool"], "Test probe")

    def test_ffmpeg_codec_mapping_accepts_missing_codec(self):
        self.assertEqual(ffmpeg_codec_to_mkv(None), "")

    def test_mkv_tracks_handles_null_properties(self):
        from subextractor.analyzer import mkv_tracks
        self.assertEqual(mkv_tracks({"tracks": [{
            "id": 1, "type": "subtitles", "properties": None
        }]}), [{
            "id": 1, "codec": "", "language": "und", "ietf": "",
            "title": "", "forced_flag": False, "sdh_flag": False,
            "commentary_flag": False, "source": "mkvmerge",
        }])

    def test_mp4_ffprobe_text_stream_is_supported(self):
        mp4_probe = {
            "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
            "streams": [{
                "index": 3,
                "codec_type": "subtitle",
                "codec_name": "mov_text",
                "tags": {"language": "eng", "title": "English"},
                "disposition": {},
            }],
        }
        with patch("subextractor.cli.probe_mkvmerge", side_effect=ToolError("not Matroska")), \
             patch("subextractor.cli.probe_ffprobe", return_value=mp4_probe):
            container, native, tracks, method = probe_file(Path("sample.mp4"), True)

        self.assertFalse(native)
        self.assertEqual(method, "ffmpeg")
        self.assertEqual(container, "mov,mp4,m4a,3gp,3g2,mj2")
        self.assertEqual(len(tracks), 1)
        self.assertEqual(ffmpeg_codec_to_mkv(tracks[0]["codec"]), "S_TEXT/UTF8")


if __name__ == "__main__":
    unittest.main()
