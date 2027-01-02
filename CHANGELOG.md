# Changelog

## 0.5.11

- Corrected the CLI option spelling to `--telegram-chat-id` in the parser, tests, and documentation.

## 0.5.10

- Added optional Telegram notifications listing successfully extracted subtitles, with message splitting for long scan results.
- Added `--telegram-bot-token` and `--telegram-chat-id` CLI options and `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` environment configuration for Docker.
- Kept notification delivery best-effort: missing credentials disable it, and Telegram API/network failures do not affect extraction results.

## 0.5.9

- Published generated subtitles with readable file permissions instead of the restrictive temporary-file mode.
- Generated PGS/VobSub OCR inputs with pgsrip-compatible language and flag names, independent of final sidecar naming.
- Removed the unused configurable `LOG_LEVEL`; scheduler logging is fixed at `INFO`.
- Consolidated Docker and application documentation into a single `README.md`.
- Made external-tool output decoding tolerant of invalid byte sequences.
- Fixed Dockerfile line continuations that prevented multi-line instructions from being parsed.
- Used FFprobe when MKVToolNix reports no subtitle tracks, and reject incomplete FFprobe fallbacks.
- Allowed text tracks to be extracted when OCR dependencies are missing, while reporting image tracks as skipped.
- Skipped missed cron occurrences after long scans instead of launching immediate catch-up scans.
- Tightened remux track matching, five-field cron validation, output-path validation (including broken symlinks), and Portuguese forced-title detection.
- Improved external-tool failure diagnostics by preserving separate output lines.
- Restricted recursive alternative-format discovery to common media extensions to avoid analyzing subtitle sidecars and unrelated files.

## 0.5.8

- Moved extraction, OCR, and remux temporary directories to the container temporary filesystem (`/tmp`).
- Added destination-filesystem staging and atomic publication after successful extraction/conversion, avoiding cross-filesystem rename failures and partial final sidecars.

## 0.5.7

- Reworked scheduler shutdown to forward termination signals to the complete scan process group.
- Removed the accidental 30-second limit on normal scans while retaining a bounded shutdown grace period.
- Added strict validation for scheduler boolean settings, language tags, log levels, and timezone values.
- Required both FFmpeg and FFprobe when alternative-container support is enabled.
- Added writable temporary cache locations for pgsrip when running under a numeric non-root UID.
- Added scheduler tests and a CI test job that must pass before Docker publishing.
- Updated the documented minimum Python version to 3.11.
