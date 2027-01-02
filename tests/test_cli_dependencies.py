import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subextractor.cli import ensure_ocr_available, main


class OCRDependencyTests(unittest.TestCase):
    def test_missing_pgsrip_is_reported_when_image_track_is_planned(self):
        plans = [({"mkv_codec": "S_VOBSUB"}, Path("movie.en.srt"))]
        with patch("subextractor.cli.shutil.which", return_value=None):
            self.assertFalse(ensure_ocr_available(plans))

    def test_pgsrip_is_not_required_for_text_tracks(self):
        plans = [({"mkv_codec": "S_TEXT/UTF8"}, Path("movie.en.srt"))]
        with patch("subextractor.cli.shutil.which", return_value=None):
            self.assertTrue(ensure_ocr_available(plans))

    def test_pgsrip_is_not_required_when_no_tracks_are_planned(self):
        with patch("subextractor.cli.shutil.which", return_value=None):
            self.assertTrue(ensure_ocr_available([]))

    def test_cli_returns_127_when_pgsrip_is_missing_for_vobsub(self):
        with tempfile.TemporaryDirectory() as temp:
            media = Path(temp) / "movie.mkv"
            media.touch()
            track = {
                "id": 4, "codec": "S_VOBSUB", "language": "eng",
                "ietf": "en", "title": "English", "forced_flag": False,
                "sdh_flag": False, "commentary_flag": False,
            }
            def which(command):
                return None if command == "pgsrip" else f"/usr/bin/{command}"

            with patch("subextractor.cli.shutil.which", side_effect=which), \
                 patch("subextractor.cli.probe_file",
                       return_value=("Matroska", True, [track], "mkvmerge")):
                self.assertEqual(main([str(media)]), 127)

    def test_missing_pgsrip_does_not_block_text_subtitle_extraction(self):
        with tempfile.TemporaryDirectory() as temp:
            media = Path(temp) / "movie.mkv"
            media.touch()
            tracks = [
                {
                    "id": 1, "codec": "S_TEXT/UTF8", "language": "eng",
                    "ietf": "en", "title": "English", "forced_flag": False,
                    "sdh_flag": False, "commentary_flag": False,
                },
                {
                    "id": 2, "codec": "S_VOBSUB", "language": "eng",
                    "ietf": "en", "title": "English Forced", "forced_flag": True,
                    "sdh_flag": False, "commentary_flag": False,
                },
            ]
            def which(command):
                return None if command == "pgsrip" else f"/usr/bin/{command}"

            published = []
            with patch("subextractor.cli.shutil.which", side_effect=which), \
                 patch("subextractor.cli.probe_file",
                       return_value=("Matroska", True, tracks, "mkvmerge")), \
                 patch("subextractor.cli.publish_subtitle",
                       side_effect=lambda _s, tid, out, codec, *_a, **_k: published.append((tid, codec, out.name))):
                result = main([str(media)])

            self.assertEqual(result, 127)
            self.assertEqual(published, [(1, "S_TEXT/UTF8", "movie.en.srt")])

    def test_cli_does_not_require_pgsrip_with_no_ocr(self):
        with tempfile.TemporaryDirectory() as temp:
            media = Path(temp) / "movie.mkv"
            media.touch()
            track = {
                "id": 4, "codec": "S_VOBSUB", "language": "eng",
                "ietf": "en", "title": "English", "forced_flag": False,
                "sdh_flag": False, "commentary_flag": False,
            }
            def which(command):
                return None if command == "pgsrip" else f"/usr/bin/{command}"

            with patch("subextractor.cli.shutil.which", side_effect=which), \
                 patch("subextractor.cli.probe_file",
                       return_value=("Matroska", True, [track], "mkvmerge")):
                self.assertEqual(main([str(media), "--no-ocr"]), 0)

    def test_alternative_formats_require_both_ffmpeg_binaries(self):
        with tempfile.TemporaryDirectory() as temp:
            media = Path(temp) / "movie.mp4"
            media.touch()

            def which(command):
                if command == "ffmpeg":
                    return None
                return f"/usr/bin/{command}"

            with patch("subextractor.cli.shutil.which", side_effect=which):
                self.assertEqual(
                    main([str(media), "--support-alternative-formats"]), 127
                )


if __name__ == "__main__":
    unittest.main()
