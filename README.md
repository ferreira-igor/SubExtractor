# SubExtractor

SubExtractor scans media files, identifies embedded subtitle tracks, filters them by language and track flags, and extracts text subtitles or converts image-based subtitles to SubRip (`.srt`) with OCR.

The Python application supports Matroska/WebM natively through MKVToolNix. Optional support for other containers uses FFmpeg when enabled.

## Features

- Recursive, alphabetically ordered scans of media directories.
- Native MKV/WebM analysis and extraction with MKVToolNix.
- Optional support for alternative containers through FFmpeg/FFprobe.
- Language matching using ISO language tags and BCP 47 language/region information.
- Track classification for forced, SDH, commentary, lyrics, and on-screen signs.
- Text subtitle extraction and PGS/VobSub OCR conversion to `.srt`.
- Text subtitles preferred over PGS, and PGS preferred over VobSub, for equivalent language and track categories.
- Temporary extraction, OCR, and remux files kept under the system temporary directory (inside Docker, `/tmp`).
- Final subtitle files published only after successful extraction/conversion.
- Scheduled Docker scans, with an optional scan at container startup.
- Optional Telegram notifications listing subtitles successfully extracted for each media file.

## Requirements

- Python 3.11 or later.
- MKVToolNix (`mkvmerge` and `mkvextract`).
- `pgsrip` for OCR of PGS/VobSub subtitles.
- Tesseract OCR for image-based subtitle conversion.
- FFmpeg (`ffmpeg` and `ffprobe`) only when using `--support-alternative-formats`.

The Docker image installs these dependencies.

## Command-line usage

```bash
# Scan MKV/WebM files and extract English (US) and Brazilian Portuguese.
python3 subextractor.py /mnt/media --langs en-US,pt-BR

# Keep forced and SDH tracks.
python3 subextractor.py /mnt/media --no-commentary

# Preview alternative-container processing without writing files.
python3 subextractor.py /mnt/media --support-alternative-formats --dry-run

# Replace existing subtitle files.
python3 subextractor.py /mnt/media --overwrite

# Send extracted-subtitle notifications to Telegram.
python3 subextractor.py /mnt/media --telegram-bot-token "$TELEGRAM_BOT_TOKEN" --telegram-chat-id "$TELEGRAM_CHAT_ID"

# Show the application version.
python3 subextractor.py --version
```

### CLI options

| Option | Description |
|---|---|
| `path` | Input media file or directory. |
| `--langs` | Comma-separated language tags, such as `en-US,pt-BR`. Omit to process all languages. |
| `--no-sdh` | Ignore SDH/hearing-impaired subtitles. |
| `--no-forced` | Ignore forced subtitles. |
| `--no-commentary` | Ignore commentary subtitles. |
| `--no-ocr` | Ignore image-based PGS/VobSub subtitles. |
| `--support-alternative-formats` | Enable FFmpeg fallback for containers MKVToolNix cannot analyze or reports no subtitle streams or incomplete subtitle codec metadata. |
| `--dry-run` | Display the extraction plan without writing files. |
| `--overwrite` | Replace existing subtitle files. |
| `--telegram-bot-token` | Optional Telegram bot token. Can also be supplied through `TELEGRAM_BOT_TOKEN`. |
| `--telegram-chat-id` | Optional Telegram destination chat ID. Can also be supplied through `TELEGRAM_CHAT_ID`. |
| `--version` | Display the application version. |

Without `--support-alternative-formats`, directory scans include `.mkv` and `.webm` files. With the option enabled, directory scans include a broader set of common video/container extensions and skip sidecars such as `.srt` and `.nfo`. A file passed directly on the command line is analyzed regardless of its extension, which allows less common containers to be tested explicitly.

When MKVToolNix recognizes an alternative container and provides complete subtitle codec metadata, it performs the temporary remux. FFmpeg/FFprobe are used when MKVToolNix cannot analyze the file or omits subtitle codec metadata. For MP4 `mov_text` streams, FFmpeg converts the mapped subtitle streams to SubRip during the temporary Matroska remux.

If media analysis fails and no fallback succeeds, the scan continues with the remaining files and exits with a nonzero status.

### Track selection and output names

Language filters are applied after language identification. A regional request such as `pt-BR` matches that exact regional tag; when no exact regional track exists, a base-language track such as `pt` can be used as a fallback. A known conflicting region, such as `pt-PT`, is not treated as Brazilian Portuguese.

Lyrics and on-screen-sign tracks are classified as forced. CC/closed-caption tracks are classified as SDH. When multiple equivalent tracks are available, text formats take priority over PGS, and PGS takes priority over VobSub.

Generated subtitles are placed beside their source media. Examples:

```text
Movie.mkv
Movie.en-US.srt
Movie.pt-BR.forced.srt
Movie.pt-BR.sdh.srt
Movie.en-US.commentary.srt
```

If more than one selected track would produce the same filename, a numeric suffix is added to avoid overwriting another track. Existing files are skipped unless `--overwrite` is enabled. If an extracted VobSub `.idx` unexpectedly produces multiple SRT files, the conversion is rejected as ambiguous instead of publishing an arbitrary language.

## Run tests

```bash
python3 -m compileall -q subextractor.py subextractor tests
python3 -m unittest discover -s tests -v
```

The integration tests that invoke MKVToolNix require `mkvmerge` and `mkvextract` to be installed.

## Docker Compose

### Quick start

```bash
cp .env.example .env
# Edit MEDIA_PATH, PUID and PGID if necessary.
docker compose up -d --build
```

Follow the container logs:

```bash
docker compose logs -f subextractor
```

To use the published GHCR image instead of building locally:

```bash
docker compose pull
docker compose up -d
```

### Configuration

Copy `.env.example` to `.env` and adjust the values:

| Variable | Default | Description |
|---|---:|---|
| `MEDIA_PATH` | `/mnt/media` | Host media directory mounted in the container at `/media`. |
| `PUID` / `PGID` | `1000` | User and group IDs used by the container process. Set them to an account that can read media and write subtitle files. |
| `TZ` | `America/Sao_Paulo` | Timezone used for scheduled runs and log timestamps. |
| `SCHEDULER` | `0 5 * * *` | Five-field cron expression; default is daily at 05:00. |
| `STARTUP_SCAN` | `1` | Run one scan when the container starts (`1`/`0`). |
| `LANGS` | `en,pt-BR` | Comma-separated language tags. An empty value processes all languages. `en` includes all English variants. |
| `NO_SDH` | `1` | Ignore SDH/hearing-impaired tracks. |
| `NO_FORCED` | `1` | Ignore forced tracks. |
| `NO_COMMENTARY` | `1` | Ignore commentary tracks. |
| `NO_OCR` | `0` | Ignore PGS/VobSub image subtitles instead of running OCR. |
| `SUPPORT_ALTERNATIVE_FORMATS` | `0` | Enable additional-container handling through FFmpeg/FFprobe. |
| `OVERWRITE` | `0` | Replace existing subtitle files. |
| `DRY_RUN` | `0` | Show the extraction plan without writing subtitle files. |
| `TELEGRAM_BOT_TOKEN` | *(empty)* | Optional Telegram bot token. |
| `TELEGRAM_CHAT_ID` | *(empty)* | Optional Telegram chat ID or channel username such as `@mychannel`. |

Boolean environment variables accept `1`/`0`, `true`/`false`, `yes`/`no`, and `on`/`off`.

### Telegram notifications

Telegram notifications are optional. Leave both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` empty to disable them; extraction runs normally and no Telegram request is made. When both are configured, SubExtractor sends a notification after processing each media file with successfully extracted subtitles, listing the media filename and the successful subtitle filenames. If some tracks fail, only successful extractions are listed. No notification is sent for a file when no subtitles are extracted, including dry runs. Telegram delivery failures are logged as warnings and do not change the extraction result or exit code. Long extraction lists are split into multiple messages to respect Telegram's 4,096-character message limit.

To configure Telegram:

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its bot token into `TELEGRAM_BOT_TOKEN`. Keep this token private.
2. Open the new bot in Telegram and send it `/start` (a bot cannot initiate a private conversation before the user starts it).
3. Retrieve the chat ID from the bot updates. For example, after setting `TELEGRAM_BOT_TOKEN` in your shell, run `curl "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/getUpdates"` and read `message.chat.id` from the response.
4. Put that value in `TELEGRAM_CHAT_ID` in `.env`, then recreate the service with `docker compose up -d`.

For a one-off CLI run, use `--telegram-bot-token` and `--telegram-chat-id` instead of environment variables. Command-line values take precedence over environment variables.

### Scheduling examples

```dotenv
# Daily at 05:00
SCHEDULER=0 5 * * *

# Every six hours
SCHEDULER=0 */6 * * *

# Sundays at 03:30
SCHEDULER=30 3 * * 0
```

The scheduler validates its cron expression and timezone at startup. Scans run sequentially and never overlap. If a scan runs past one or more scheduled times, those missed occurrences are skipped; the scheduler waits for the next future cron time. `STARTUP_SCAN=1` enables an initial scan immediately after startup.

### Manual scan inside the running container

```bash
docker compose exec subextractor python /app/subextractor.py /media --langs en-US,pt-BR
```

Add or remove CLI options as needed. This manual command does not change the scheduler configuration.

## Temporary files and publication

The container uses `/tmp` for its home directory, OCR cache, and all extraction, OCR, and remux intermediates. The cache is ephemeral and may be downloaded again after the container is recreated.

After a subtitle has been extracted or converted successfully, SubExtractor copies it to a hidden staging file in the media directory. It then atomically publishes the final filename. This staging step keeps the final `.srt` from appearing partially written and avoids attempting a rename across the `/tmp` and media-volume filesystems.

New subtitle files are published with mode `0644`, so they can be read by media servers and other users. When overwriting an existing subtitle, its current permission mode is preserved.

## Docker image and GitHub Actions

The Compose service builds the image from the included `Dockerfile` or pulls it from:

```text
ghcr.io/ferreira-igor/subextractor
```

The Docker build context is restricted by `.dockerignore` to the Dockerfile, Python dependency list, entry point, and top-level package modules. Update the allowlist if the image needs additional files or subpackages.

The GitHub Actions workflow runs Python compilation, unit tests, and dependency checks before building the image. It builds `linux/amd64` and `linux/arm64`. Pull requests build without publishing. Pushes to the default branch publish `latest`, `main`, and a commit-SHA tag; Git tags publish their corresponding version tag. A manual workflow run also builds and publishes.

## Permissions

The container runs as `${PUID}:${PGID}` instead of root. Set these values to the numeric owner/group of the media library. The mounted directory must allow that user to read source media and create or replace subtitle files.
