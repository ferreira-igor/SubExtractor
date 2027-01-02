import unittest
from pathlib import Path
from unittest.mock import patch

from subextractor.extractor import (
    map_remuxed_tracks, remux_alternative_with_ffmpeg,
    remux_alternative_with_mkvmerge,
)


class RemuxMappingTests(unittest.TestCase):
    def setUp(self):
        self.original = [
            {
                "id": 7, "codec": "S_TEXT/UTF8", "language": "eng",
                "title": "English main",
            },
            {
                "id": 9, "codec": "S_TEXT/UTF8", "language": "eng",
                "title": "English signs",
            },
        ]
        # Deliberately reversed and assigned different IDs by the remux.
        self.remuxed = [
            {
                "id": 0, "codec": "S_TEXT/UTF8", "language": "eng",
                "title": "English signs",
            },
            {
                "id": 1, "codec": "S_TEXT/UTF8", "language": "eng",
                "title": "English main",
            },
        ]

    def test_maps_by_metadata_not_list_position(self):
        mapping = map_remuxed_tracks(self.original, self.remuxed)
        self.assertEqual(mapping, {7: 1, 9: 0})

    def test_known_conflicting_metadata_is_not_mapped(self):
        source = [{
            "id": 4, "codec": "S_TEXT/UTF8",
            "language": "eng", "title": "English main",
        }]
        remuxed = [{
            "id": 0, "codec": "S_TEXT/UTF8",
            "language": "fra", "title": "French main",
        }]
        with self.assertRaisesRegex(RuntimeError, "no matching track"):
            map_remuxed_tracks(source, remuxed)

    def test_known_language_and_title_match_precedes_unknown_metadata(self):
        source = [{
            "id": 4, "codec": "S_TEXT/UTF8", "language": "eng",
            "title": "English main",
        }]
        remuxed = [
            {"id": 0, "codec": "S_TEXT/UTF8", "language": "und", "title": ""},
            {"id": 1, "codec": "S_TEXT/UTF8", "language": "eng", "title": "English main"},
        ]
        self.assertEqual(map_remuxed_tracks(source, remuxed), {4: 1})

    def test_ambiguous_mapping_fails_safely(self):
        source = [{"id": 4, "codec": "S_TEXT/UTF8", "language": "eng", "title": ""}]
        remuxed = [
            {"id": 0, "codec": "S_TEXT/UTF8", "language": "eng", "title": ""},
            {"id": 1, "codec": "S_TEXT/UTF8", "language": "eng", "title": ""},
        ]
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            map_remuxed_tracks(source, remuxed)

    def test_ffmpeg_remux_returns_verified_id_mapping(self):
        probe = {
            "tracks": [
                {"id": 0, "type": "subtitles", "properties": {
                    "codec_id": "S_TEXT/UTF8", "language": "eng",
                    "track_name": "English signs",
                }},
                {"id": 1, "type": "subtitles", "properties": {
                    "codec_id": "S_TEXT/UTF8", "language": "eng",
                    "track_name": "English main",
                }},
            ]
        }
        ffprobe_tracks = [
            {**self.original[0], "codec": "subrip"},
            {**self.original[1], "codec": "subrip"},
        ]
        with patch("subextractor.extractor._run") as run, \
             patch("subextractor.analyzer.probe_mkvmerge", return_value=probe):
            mapping = remux_alternative_with_ffmpeg(
                Path("input.mp4"), ffprobe_tracks, Path("remux.mkv")
            )
        self.assertEqual(mapping, {7: 1, 9: 0})
        command = run.call_args.args[0]
        self.assertIn("0:7", command)
        self.assertIn("0:9", command)

    def test_mkvmerge_remux_returns_verified_id_mapping(self):
        probe = {
            "tracks": [
                {"id": 0, "type": "subtitles", "properties": {
                    "codec_id": "S_TEXT/UTF8", "language": "eng",
                    "track_name": "English signs",
                }},
                {"id": 1, "type": "subtitles", "properties": {
                    "codec_id": "S_TEXT/UTF8", "language": "eng",
                    "track_name": "English main",
                }},
            ]
        }
        with patch("subextractor.extractor._run") as run, \
             patch("subextractor.analyzer.probe_mkvmerge", return_value=probe):
            mapping = remux_alternative_with_mkvmerge(
                Path("input.mp4"), self.original, Path("remux.mkv")
            )
        self.assertEqual(mapping, {7: 1, 9: 0})
        self.assertIn("--subtitle-tracks", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
