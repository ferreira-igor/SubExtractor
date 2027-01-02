import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from subextractor.extractor import (
    ExternalToolError, _find_pgsrip_output, _pgsrip_input_stem, _run,
    publish_subtitle,
)


class PgsripOutputTests(unittest.TestCase):
    def test_pgsrip_input_uses_supported_flag_order_and_omits_custom_suffixes(self):
        output = Path("movie.pt-BR.sdh.forced.commentary.lyrics_1.srt")
        self.assertEqual(
            _pgsrip_input_stem(
                output, "pt-BR", forced=True, sdh=True, commentary=True
            ),
            "track.pt-BR.forced.sdh.commentary",
        )

    def test_pgsrip_input_falls_back_to_output_stem_without_language(self):
        output = Path("movie.en.srt")
        self.assertEqual(_pgsrip_input_stem(output, None), "movie.en")

    def test_finds_language_suffixed_output(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            source = directory / "track7.idx"
            source.touch()
            output = directory / "track7.en.srt"
            output.write_text("subtitle", encoding="utf-8")
            self.assertEqual(_find_pgsrip_output(directory, source), output)

    def test_rejects_missing_output(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            source = directory / "track9.idx"
            source.touch()
            with self.assertRaisesRegex(RuntimeError, "found 0"):
                _find_pgsrip_output(directory, source)

    def test_rejects_ambiguous_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            source = directory / "track11.idx"
            source.touch()
            (directory / "track11.en.srt").write_text("one", encoding="utf-8")
            (directory / "track11.pt.srt").write_text("two", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "found 2"):
                _find_pgsrip_output(directory, source)

    def test_finds_output_when_idx_language_metadata_changes_the_filename(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            source = directory / "track.pt-BR.forced.idx"
            source.touch()
            generated = directory / "track.pt.forced.srt"
            generated.write_text("subtitle", encoding="utf-8")
            self.assertEqual(_find_pgsrip_output(directory, source), generated)


class ImageSubtitleExtractionTests(unittest.TestCase):
    def test_pgs_requires_nonempty_sup_and_publishes_pgsrip_output(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "movie.en.srt"

            def extract(_source, _track_id, destination):
                destination.write_bytes(b"PGS data")

            def run(command, stage=None):
                source = Path(command[1])
                source.with_name(source.stem + ".en.srt").write_text(
                    "converted PGS", encoding="utf-8"
                )

            with patch("subextractor.extractor._extract_tracks", side_effect=extract), \
                 patch("subextractor.extractor._run", side_effect=run):
                publish_subtitle(Path("movie.mkv"), 3, output, "S_HDMV/PGS")
            self.assertEqual(output.read_text(encoding="utf-8"), "converted PGS")

    def test_vobsub_requires_complete_pair_and_publishes_ocr_output(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "movie.en.srt"

            def extract(_source, _track_id, destination):
                destination.write_bytes(b"IDX data")
                destination.with_suffix(".sub").write_bytes(b"SUB data")

            def run(command, stage=None):
                source = Path(command[1])
                source.with_name(source.stem + ".en.srt").write_text(
                    "converted VobSub", encoding="utf-8"
                )

            with patch("subextractor.extractor._extract_tracks", side_effect=extract), \
                 patch("subextractor.extractor._run", side_effect=run):
                publish_subtitle(Path("movie.mkv"), 7, output, "S_VOBSUB")
            self.assertEqual(output.read_text(encoding="utf-8"), "converted VobSub")

    def test_intermediates_use_system_tmp_and_publish_only_after_success(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            work_dir = root / "container-tmp"
            media_dir = root / "media"
            work_dir.mkdir()
            media_dir.mkdir()
            output = media_dir / "movie.en.srt"
            extracted_paths = []

            def extract(_source, _track_id, destination):
                extracted_paths.append(destination)
                destination.write_text("complete subtitle", encoding="utf-8")

            with patch(
                "subextractor.extractor.tempfile.gettempdir",
                return_value=str(work_dir),
            ), patch(
                "subextractor.extractor._extract_tracks",
                side_effect=extract,
            ):
                publish_subtitle(
                    Path("movie.mkv"), 5, output, "S_TEXT/UTF8"
                )

            self.assertEqual(len(extracted_paths), 1)
            self.assertEqual(extracted_paths[0].parent.parent, work_dir)
            self.assertEqual(output.read_text(encoding="utf-8"), "complete subtitle")
            self.assertEqual(list(work_dir.iterdir()), [])
            self.assertEqual(sorted(x.name for x in media_dir.iterdir()), ["movie.en.srt"])

    def test_pgs_uses_pgsrip_compatible_temp_name_for_flagged_duplicate(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "movie.pt-BR.sdh.forced.commentary.lyrics_1.srt"
            observed = {}

            def extract(_source, _track_id, destination):
                observed["source"] = destination
                destination.write_bytes(b"PGS data")

            def run(command, stage=None):
                source = Path(command[1])
                observed["pgsrip_input"] = source.name
                source.with_suffix(".srt").write_text("converted", encoding="utf-8")

            with patch("subextractor.extractor._extract_tracks", side_effect=extract), \
                 patch("subextractor.extractor._run", side_effect=run):
                publish_subtitle(
                    Path("movie.mkv"), 9, output, "S_HDMV/PGS",
                    language="pt-BR", forced=True, sdh=True, commentary=True,
                )

            self.assertEqual(
                observed["pgsrip_input"], "track.pt-BR.forced.sdh.commentary.sup"
            )
            self.assertEqual(output.read_text(encoding="utf-8"), "converted")

    def test_incomplete_vobsub_pair_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "movie.en.srt"
            with patch("subextractor.extractor._extract_tracks",
                       side_effect=lambda _s, _i, dest: dest.write_bytes(b"IDX")):
                with self.assertRaisesRegex(RuntimeError, "complete"):
                    publish_subtitle(Path("movie.mkv"), 7, output, "S_VOBSUB")


class ExternalToolTests(unittest.TestCase):
    def test_missing_external_tool_has_stage_and_command(self):
        with self.assertRaisesRegex(ExternalToolError, "OCR.*pgsrip"):
            _run(["subextractor-command-that-does-not-exist"], stage="OCR (pgsrip)")

    def test_failed_external_tool_includes_output(self):
        import sys
        command = [
            sys.executable, "-c",
            "import sys; print('diagnostic from tool'); print('second diagnostic'); sys.exit(7)",
        ]
        with self.assertRaises(ExternalToolError) as caught:
            _run(command, stage="TEST STAGE")
        self.assertIn("diagnostic from tool", str(caught.exception))
        self.assertIn("second diagnostic", str(caught.exception))
        self.assertIn("\n", str(caught.exception))


class DestinationTests(unittest.TestCase):
    def test_existing_directory_cannot_be_used_as_subtitle_output(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "movie.en.srt"
            output.mkdir()
            with self.assertRaisesRegex(IsADirectoryError, "is a directory"):
                publish_subtitle(Path("movie.mkv"), 2, output, "S_TEXT/UTF8")

    def test_existing_file_is_protected_without_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            output = directory / "movie.en.srt"
            output.write_text("original", encoding="utf-8")
            with patch("subextractor.extractor._extract_tracks") as extract:
                with self.assertRaises(FileExistsError):
                    publish_subtitle(Path("movie.mkv"), 2, output, "S_TEXT/UTF8")
                extract.assert_not_called()
            self.assertEqual(output.read_text(encoding="utf-8"), "original")

    def test_overwrite_replaces_existing_file_atomically(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            output = directory / "movie.en.srt"
            output.write_text("old", encoding="utf-8")

            def create_extracted(_source, _track_id, destination):
                destination.write_text("new subtitle", encoding="utf-8")

            with patch("subextractor.extractor._extract_tracks", side_effect=create_extracted):
                publish_subtitle(
                    Path("movie.mkv"), 2, output, "S_TEXT/UTF8", overwrite=True
                )
            self.assertEqual(output.read_text(encoding="utf-8"), "new subtitle")

    def test_overwrite_replaces_symlink_with_readable_regular_file(self):
        import stat

        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            target = directory / "restricted-target.srt"
            target.write_text("old", encoding="utf-8")
            target.chmod(0o600)
            output = directory / "movie.en.srt"
            output.symlink_to(target)

            def extract(_source, _track_id, destination):
                destination.write_text("new subtitle", encoding="utf-8")

            with patch("subextractor.extractor._extract_tracks", side_effect=extract):
                publish_subtitle(
                    Path("movie.mkv"), 2, output, "S_TEXT/UTF8", overwrite=True
                )

            self.assertFalse(output.is_symlink())
            self.assertEqual(output.read_text(encoding="utf-8"), "new subtitle")
            self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o644)
            self.assertEqual(target.read_text(encoding="utf-8"), "old")

    def test_new_published_subtitle_is_readable_by_other_users(self):
        import stat

        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "movie.en.srt"

            def extract(_source, _track_id, destination):
                destination.write_text("subtitle", encoding="utf-8")

            with patch("subextractor.extractor._extract_tracks", side_effect=extract):
                publish_subtitle(Path("movie.mkv"), 2, output, "S_TEXT/UTF8")

            self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o644)

    def test_permission_error_is_distinguished(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "movie.en.srt"
            with patch(
                "subextractor.extractor.tempfile.NamedTemporaryFile",
                side_effect=PermissionError("read-only filesystem"),
            ):
                with self.assertRaisesRegex(PermissionError, "not writable"):
                    publish_subtitle(Path("movie.mkv"), 2, output, "S_TEXT/UTF8")

    def test_missing_destination_directory_is_reported(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "missing" / "movie.en.srt"
            with self.assertRaisesRegex(FileNotFoundError, "Destination directory"):
                publish_subtitle(Path("movie.mkv"), 2, output, "S_TEXT/UTF8")


if __name__ == "__main__":
    unittest.main()
