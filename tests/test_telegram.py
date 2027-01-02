import json
import logging
import unittest
from unittest.mock import MagicMock, patch

from subextractor.telegram import (
    TELEGRAM_TEXT_LIMIT,
    _build_messages,
    send_extraction_notifications,
)


class TelegramNotificationTests(unittest.TestCase):
    def test_missing_credentials_disable_notifications_without_network(self):
        with patch("subextractor.telegram.urlopen") as urlopen:
            result = send_extraction_notifications(None, None, [("movie.mkv", "movie.pt-BR.srt")])
        self.assertFalse(result)
        urlopen.assert_not_called()

    def test_partial_credentials_warn_and_do_not_send(self):
        with self.assertLogs("subextractor.telegram", level="WARNING") as captured:
            result = send_extraction_notifications("bot-token", None, [("movie.mkv", "movie.pt-BR.srt")])
        self.assertFalse(result)
        self.assertIn("both TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID", "\n".join(captured.output))

    def test_empty_extraction_list_does_not_send(self):
        with patch("subextractor.telegram.urlopen") as urlopen:
            result = send_extraction_notifications("bot-token", "123", [])
        self.assertFalse(result)
        urlopen.assert_not_called()

    def test_sends_message_using_bot_api_and_expected_chat(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"ok": true, "result": {"message_id": 1}}'
        with patch("subextractor.telegram.urlopen", return_value=response) as urlopen:
            result = send_extraction_notifications(
                "123:secret-token", "-100123", [("movie.mkv", "movie.pt-BR.srt")]
            )

        self.assertTrue(result)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.telegram.org/bot123:secret-token/sendMessage")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data), {
            "chat_id": "-100123",
            "text": "✅ SubExtractor — 1 subtitle(s) extracted.\n• movie.mkv → movie.pt-BR.srt",
        })
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 10)

    def test_long_lists_are_split_below_telegram_limit(self):
        extracted = [(f"movie-{index:03}.mkv", f"movie-{index:03}.pt-BR.srt") for index in range(250)]
        messages = _build_messages(extracted)
        self.assertGreater(len(messages), 1)
        self.assertTrue(all(0 < len(message) <= TELEGRAM_TEXT_LIMIT for message in messages))
        self.assertIn("250 subtitle(s) extracted", messages[0])
        self.assertIn("movie-249.pt-BR.srt", messages[-1])

    def test_long_unicode_names_are_split_using_utf16_character_count(self):
        extracted = [("😀" * 1300, f"subtitle-{index}.srt") for index in range(4)]
        messages = _build_messages(extracted)
        self.assertGreater(len(messages), 1)
        self.assertTrue(all(len(message.encode("utf-16-le")) // 2 <= TELEGRAM_TEXT_LIMIT for message in messages))

    def test_api_rejection_is_reported_without_raising(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"ok": false, "description": "chat not found"}'
        with patch("subextractor.telegram.urlopen", return_value=response):
            with self.assertLogs("subextractor.telegram", level="WARNING") as captured:
                result = send_extraction_notifications("123:token", "bad-chat", [("movie.mkv", "movie.srt")])
        self.assertFalse(result)
        self.assertIn("chat not found", "\n".join(captured.output))

    def test_transport_error_is_reported_without_raising(self):
        with patch("subextractor.telegram.urlopen", side_effect=TimeoutError("timed out")):
            with self.assertLogs("subextractor.telegram", level="WARNING") as captured:
                result = send_extraction_notifications("123:token", "123", [("movie.mkv", "movie.srt")])
        self.assertFalse(result)
        self.assertIn("notification failed", "\n".join(captured.output).lower())


if __name__ == "__main__":
    unittest.main()
