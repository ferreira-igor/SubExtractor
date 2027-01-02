import io
import logging
import unittest

from subextractor.cli import log_track


class TrackLoggingTests(unittest.TestCase):
    def test_track_log_uses_multiline_layout_and_source_tags(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        logger = logging.getLogger("subextractor")
        old_handlers = logger.handlers[:]
        old_level = logger.level
        logger.handlers = [handler]
        logger.setLevel(logging.INFO)
        try:
            log_track({
                "id": 7, "codec": "S_TEXT/UTF8", "language": "en-US",
                "language_source": "eng", "ietf": "en-US", "title": "",
                "forced": False, "sdh": True, "commentary": False,
            }, "SELECT — output: movie.en-US.srt")
        finally:
            logger.handlers = old_handlers
            logger.setLevel(old_level)

        output = stream.getvalue()
        self.assertIn("  TRACK #7", output)
        self.assertIn("    Codec:       S_TEXT/UTF8", output)
        self.assertIn("    Language:    en-US (source tag: eng / en-US)", output)
        self.assertIn("    SDH:         yes", output)
        self.assertIn("    DECISION:    SELECT — output: movie.en-US.srt", output)


if __name__ == "__main__":
    unittest.main()
