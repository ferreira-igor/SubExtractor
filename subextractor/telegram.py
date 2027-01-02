"""Optional Telegram notifications for successfully extracted subtitles."""

from __future__ import annotations

import json
import logging
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

LOGGER = logging.getLogger("subextractor.telegram")
TELEGRAM_TEXT_LIMIT = 4096
REQUEST_TIMEOUT_SECONDS = 10


def _telegram_length(value: str) -> int:
    """Return UTF-16 code units, the character accounting used by Telegram."""
    return len(value.encode("utf-16-le")) // 2


def _build_messages(extracted: list[tuple[str, str]]) -> list[str]:
    """Build Telegram-safe text messages without exceeding the Bot API limit."""
    if not extracted:
        return []

    header = f"✅ SubExtractor — {len(extracted)} subtitle(s) extracted."
    messages: list[str] = []
    current = header

    for media_name, subtitle_name in extracted:
        entry = f"• {media_name} → {subtitle_name}"
        candidate = f"{current}\n{entry}"
        if _telegram_length(candidate) <= TELEGRAM_TEXT_LIMIT:
            current = candidate
            continue

        messages.append(current)
        current = f"SubExtractor — continued\n{entry}"

    messages.append(current)
    return messages


def _send_message(bot_token: str, chat_id: str, message: str) -> None:
    """Send one plain-text message using the official Telegram Bot API."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    body = json.dumps({"chat_id": chat_id, "text": message}).encode("utf-8")
    request = Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        # Do not log the request URL: it contains the bot token.
        description = ""
        try:
            error_result = json.loads(exc.read().decode("utf-8"))
            description = str(error_result.get("description") or "")
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            pass
        detail = f": {description}" if description else ""
        raise RuntimeError(f"Telegram API returned HTTP {exc.code}{detail}") from None
    except (URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(
            f"could not reach Telegram ({type(exc).__name__}: {exc})"
        ) from None
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"Telegram returned an invalid response ({type(exc).__name__})"
        ) from None

    if not isinstance(result, dict) or not result.get("ok"):
        description = result.get("description", "unknown API error") if isinstance(result, dict) else "invalid API response"
        raise RuntimeError(f"Telegram API rejected the message: {description}")


def send_extraction_notifications(
    bot_token: str | None,
    chat_id: str | None,
    extracted: list[tuple[str, str]],
) -> bool:
    """Notify Telegram about extracted subtitles; failures never fail extraction.

    ``extracted`` contains (media basename, subtitle basename) pairs. Missing
    credentials silently disable notifications. A partially configured pair is
    reported as a warning, but does not affect the extraction exit status.
    """
    token = (bot_token or "").strip()
    target = (chat_id or "").strip()
    if not token and not target:
        return False
    if not token or not target:
        LOGGER.warning(
            "Telegram notifications are disabled: both TELEGRAM_BOT_TOKEN "
            "and TELEGRAM_CHAT_ID must be configured."
        )
        return False
    if not extracted:
        LOGGER.info("Telegram notification skipped: no subtitles were extracted.")
        return False

    messages = _build_messages(extracted)
    sent = 0
    for message in messages:
        try:
            _send_message(token, target, message)
            sent += 1
        except Exception as exc:
            # Notification is best-effort and must not turn a successful scan
            # into a failed extraction run. Avoid logging arbitrary exception
            # text because some HTTP libraries include request URLs.
            detail = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            LOGGER.warning("Telegram notification failed: %s", detail)
            return False

    LOGGER.info(
        "Telegram notification sent successfully (%d message(s)).", sent
    )
    return True
