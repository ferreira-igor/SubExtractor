import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subextractor.cli import discover, main, parser


class CliExtractionTests(unittest.TestCase):
    def test_directory_discovery_skips_sidecars_in_alternative_mode(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for filename in ("Movie.mkv", "Movie.mp4", "Movie.srt", "Movie.nfo"):
                (root / filename).touch()
            self.assertEqual(
                [p.name for p in discover(root, alternatives=True)],
                ["Movie.mkv", "Movie.mp4"],
            )
            self.assertEqual(
                [p.name for p in discover(root, alternatives=False)],
                ["Movie.mkv"],
            )

    def test_direct_file_path_is_not_filtered_by_extension(self):
        with tempfile.TemporaryDirectory() as temp:
            unknown_container = Path(temp) / "unusual.container"
            unknown_container.touch()
            self.assertEqual(discover(unknown_container, alternatives=True), [unknown_container])

    def test_ffprobe_fallback_on_native_container_uses_ffmpeg_remux_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            media = Path(temp) / "movie.mkv"
            media.touch()
            track = {
                "id": 3, "codec": "subrip", "language": "eng", "ietf": "en-US",
                "title": "English", "forced_flag": False,
                "sdh_flag": False, "commentary_flag": False,
            }
            remuxed = []
            published = []

            def remux(source, selected_tracks, destination):
                remuxed.append((source, selected_tracks, destination))
                destination.write_bytes(b"temporary Matroska")
                return {3: 0}

            def publish(source, track_id, output, codec, overwrite=False, **kwargs):
                published.append((source, track_id, output, codec))

            with patch("subextractor.cli.shutil.which", return_value="/usr/bin/tool"), \
                 patch("subextractor.cli.probe_file",
                       return_value=("Matroska", True, [track], "ffmpeg")), \
                 patch("subextractor.cli.remux_alternative_with_ffmpeg", side_effect=remux), \
                 patch("subextractor.cli.publish_subtitle", side_effect=publish):
                result = main([str(media), "--support-alternative-formats"])

            self.assertEqual(result, 0)
            self.assertEqual(len(remuxed), 1)
            self.assertEqual(len(published), 1)
            self.assertEqual(published[0][0].name, "alternative-1.mkv")
            self.assertEqual(published[0][1], 0)
            self.assertEqual(published[0][3], "S_TEXT/UTF8")


    def test_dry_run_does_not_require_ocr_dependency(self):
        with tempfile.TemporaryDirectory() as temp:
            media = Path(temp) / "movie.mkv"
            media.touch()
            track = {
                "id": 3, "codec": "S_HDMV/PGS", "language": "eng", "ietf": "en-US",
                "title": "English", "forced_flag": False,
                "sdh_flag": False, "commentary_flag": False,
            }
            with patch("subextractor.cli.shutil.which", return_value="/usr/bin/tool"), \
                 patch("subextractor.cli.probe_file",
                       return_value=("Matroska", True, [track], "mkvmerge")), \
                 patch("subextractor.cli.ensure_ocr_available",
                       side_effect=AssertionError("OCR must not be checked in dry-run")), \
                 patch("subextractor.cli.publish_subtitle",
                       side_effect=AssertionError("dry-run must not extract")), \
                 contextlib.redirect_stdout(io.StringIO()):
                result = main([str(media), "--dry-run"])
            self.assertEqual(result, 0)

    def test_broken_symlink_output_is_skipped_without_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            media = root / "movie.mkv"
            media.touch()
            output = root / "movie.en-US.srt"
            output.symlink_to(root / "missing-target.srt")
            track = {
                "id": 2, "codec": "S_TEXT/UTF8", "language": "eng", "ietf": "en-US",
                "title": "English", "forced_flag": False,
                "sdh_flag": False, "commentary_flag": False,
            }
            with patch("subextractor.cli.shutil.which", return_value="/usr/bin/tool"), \
                 patch("subextractor.cli.probe_file",
                       return_value=("Matroska", True, [track], "mkvmerge")), \
                 patch("subextractor.cli.publish_subtitle",
                       side_effect=AssertionError("existing symlink must not be overwritten")), \
                 contextlib.redirect_stdout(io.StringIO()):
                result = main([str(media)])
            self.assertEqual(result, 0)
            self.assertTrue(output.is_symlink())

    def test_each_track_metadata_is_passed_to_its_own_extraction(self):
        with tempfile.TemporaryDirectory() as temp:
            media = Path(temp) / "movie.mkv"
            media.touch()
            tracks = [
                {
                    "id": 2, "codec": "S_TEXT/UTF8", "language": "eng",
                    "ietf": "en-US", "title": "English",
                    "forced_flag": False, "sdh_flag": False,
                    "commentary_flag": False,
                },
                {
                    "id": 7, "codec": "S_TEXT/UTF8", "language": "eng",
                    "ietf": "en-US", "title": "English Forced",
                    "forced_flag": True, "sdh_flag": False,
                    "commentary_flag": False,
                },
            ]
            published = []

            def capture(source, track_id, output, codec, overwrite=False, **kwargs):
                published.append((track_id, output.name, codec, overwrite, kwargs))

            with patch("subextractor.cli.shutil.which", return_value="/usr/bin/tool"), \
                 patch("subextractor.cli.probe_file",
                       return_value=("Matroska", True, tracks, "mkvmerge")), \
                 patch("subextractor.cli.ensure_ocr_available", return_value=True), \
                 patch("subextractor.cli.publish_subtitle", side_effect=capture), \
                 contextlib.redirect_stdout(io.StringIO()):
                result = main([str(media)])

            self.assertEqual(result, 0)
            self.assertEqual([row[0] for row in published], [2, 7])
            self.assertEqual(
                [row[1] for row in published],
                ["movie.en-US.srt", "movie.en-US.forced.srt"],
            )
            self.assertEqual(published[0][4], {
                "language": "en-US", "forced": False,
                "sdh": False, "commentary": False,
            })
            self.assertEqual(published[1][4], {
                "language": "en-US", "forced": True,
                "sdh": False, "commentary": False,
            })

    def test_telegram_cli_options_override_environment_defaults(self):
        with patch.dict("os.environ", {
            "TELEGRAM_BOT_TOKEN": "env-token",
            "TELEGRAM_CHAT_ID": "env-chat",
        }):
            defaults = parser().parse_args(["/tmp/media"])
            explicit = parser().parse_args([
                "/tmp/media", "--telegram-bot-token", "cli-token",
                "--telegram-chat-id", "cli-chat",
            ])

        self.assertEqual(defaults.telegram_bot_token, "env-token")
        self.assertEqual(defaults.telegram_chat_id, "env-chat")
        self.assertEqual(explicit.telegram_bot_token, "cli-token")
        self.assertEqual(explicit.telegram_chat_id, "cli-chat")

    def test_successfully_extracted_subtitles_are_sent_to_notification_handler(self):
        with tempfile.TemporaryDirectory() as temp:
            media = Path(temp) / "movie.mkv"
            media.touch()
            track = {
                "id": 1, "codec": "S_TEXT/UTF8", "language": "eng",
                "ietf": "en-US", "title": "English",
                "forced_flag": False, "sdh_flag": False,
                "commentary_flag": False,
            }
            with patch("subextractor.cli.shutil.which", return_value="/usr/bin/tool"), \
                 patch("subextractor.cli.probe_file",
                       return_value=("Matroska", True, [track], "mkvmerge")), \
                 patch("subextractor.cli.publish_subtitle"), \
                 patch("subextractor.cli.send_extraction_notifications") as notify, \
                 contextlib.redirect_stdout(io.StringIO()):
                result = main([
                    str(media), "--telegram-bot-token", "bot-token",
                    "--telegram-chat-id", "chat-id",
                ])

        self.assertEqual(result, 0)
        notify.assert_called_once_with(
            "bot-token", "chat-id", [("movie.mkv", "movie.en-US.srt")]
        )


if __name__ == "__main__":
    unittest.main()
