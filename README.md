# SubExtractor

SubExtractor is a Python CLI that discovers embedded subtitle tracks in video files, applies configurable filters, and extracts the best matching track for each normalized language. Source video files are never modified.

## Features

- Recursive video discovery.
- Subtitle metadata discovery with MKVToolNix and FFprobe.
- Language normalization, including regional variants such as `pt-BR` and `pt-PT`.
- Track classification for forced, SDH/HOH, commentary, and signs/songs tracks.
- Text subtitle extraction with MKVToolNix, with FFmpeg as a fallback.
- PGS and VobSub OCR through `pgsrip`.
- Safe sidecar handling: existing subtitles are preserved unless `--overwrite` is enabled.

## Requirements

- Python 3.11 or newer.
- MKVToolNix (`mkvmerge` and `mkvextract`) is recommended and is the primary tool for Matroska track discovery and extraction.
- FFmpeg and FFprobe must be available on `PATH` as fallbacks and for non-Matroska containers.
- For PGS/VobSub OCR: `pgsrip==0.4.0` and a supported OCR engine. The Docker image includes Tesseract with English and Portuguese language data.

## Installation

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
python -m pip install -e '.[test]'
```

## CLI usage

```bash
# Recursively scan a directory for English and Portuguese subtitles
subextractor "/media/Movies" --languages en,pt,pt-BR

# Process a single file, excluding forced and SDH/HOH tracks
subextractor "/media/Movies/Movie.mkv" --no-forced --no-sdh

# Ignore image-based subtitles (PGS/VobSub)
subextractor ./videos --exclude-image

# Include commentary and signs/songs tracks
subextractor ./videos --include-commentary --include-signs

# Preview decisions without creating, changing, or removing sidecar files
subextractor ./videos --dry-run --log-level DEBUG

# Re-extract and replace the matching output file
subextractor ./videos --overwrite
```

Run `subextractor --help` to see all available options.

## Environment variables

Explicit CLI arguments take precedence over environment variable defaults.

| Variable | Default | Description |
|---|---:|---|
| `SUBEXTRACTOR_LANGUAGES` | empty | Comma-separated language list, e.g. `en,pt,pt-BR` |
| `SUBEXTRACTOR_INCLUDE_FORCED` | `true` | Include forced tracks |
| `SUBEXTRACTOR_INCLUDE_SDH` | `true` | Include SDH/HOH tracks |
| `SUBEXTRACTOR_EXCLUDE_IMAGE` | `false` | Exclude PGS/VobSub and other image-based subtitles |
| `SUBEXTRACTOR_EXCLUDE_COMMENTARY` | `true` | Exclude commentary tracks |
| `SUBEXTRACTOR_EXCLUDE_SIGNS` | `true` | Exclude signs, songs, lyrics, and karaoke tracks |
| `SUBEXTRACTOR_UNKNOWN_LANGUAGE` | `ignore` | Handle unknown languages: `ignore` or `extract` |
| `SUBEXTRACTOR_OVERWRITE` | `false` | Replace existing matching sidecar files |
| `SUBEXTRACTOR_DRY_RUN` | `false` | Report planned actions without writing subtitle files |
| `SUBEXTRACTOR_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, or `ERROR` |

Example:

```bash
SUBEXTRACTOR_LANGUAGES=en,pt-BR SUBEXTRACTOR_INCLUDE_SDH=false subextractor ./media
```

## Track selection

The application normalizes ISO language codes (for example, `eng` → `en` and `por` → `pt`) while preserving regional variants (`pt-BR`, `pt-PT`). For generic language tags, unambiguous title hints can identify Portuguese (`Brazil`, `[BR]`, `Portugal`), English (`United States`, `United Kingdom`), Spanish (`Latin America`, `Spain`), and French (`Canada`, `France`) regions. An explicit regional tag takes precedence; conflicting title hints leave the language generic.

After applying the configured filters, SubExtractor selects one track per normalized language using this priority order:

1. Non-SDH.
2. Non-forced.
3. Default track.
4. Text-based track rather than image-based.
5. Track without commentary or signs/songs classification.
6. Lowest stream index.

Forced, SDH/HOH, commentary, and signs/songs tracks are identified by a dedicated classifier. Positive metadata flags take precedence. Missing or false flags do not prevent classification when the track title contains a clear hint. For example, `English SDH` is classified as SDH even if `hearing_impaired` is false.

Title matching uses word-boundary-aware regular expressions to reduce false positives (for example, `High Quality` is not interpreted as `HI`). Logs for selected tracks show the original title, container language code, BCP 47 tag, normalized language, and classification source. The complete track inventory, including rejected tracks and selection decisions, is available with `--log-level DEBUG`. Title-based detection is heuristic, so non-standard track titles may not be recognized.

## Logging

Log messages include timestamps, severity levels, per-video and per-track sections, extraction/OCR progress, and a final summary. Example:

```text
21:04:12 | INFO    | ─────────────────────────────────────────────────────────
21:04:12 | INFO    |  SELECTED TRACK 1/2 — pt-BR — Brazilian
21:04:12 | INFO    | ─────────────────────────────────────────────────────────
21:04:12 | INFO    |   Media track      : 23
21:04:12 | INFO    |   Matroska ID      : 23
21:04:12 | INFO    |   Container lang.  : por
21:04:12 | INFO    |   IETF language    : pt-BR
21:04:12 | INFO    |   Language used    : pt-BR
21:04:12 | INFO    |   Codec            : dvd_subtitle
21:04:12 | INFO    |     Extracting track data with MKVToolNix...
21:04:13 | INFO    |     Running OCR (pt-BR)...
21:04:24 | INFO    |     Saved file: Movie.pt-BR.srt
```

## Extraction and OCR details

- For Matroska files, `mkvmerge -J` is the primary source of track metadata: Matroska ID, language, track name, and flags. The ID returned by `mkvmerge` is passed directly to `mkvextract`; it is not confused with FFprobe's global stream index.
- Matroska tracks are matched to FFprobe streams using shared codec, language, and title metadata rather than list position. If a track cannot be matched uniquely, MKVToolNix extraction remains available, but FFmpeg fallback is disabled for that track to avoid extracting the wrong subtitle.
- Text tracks in Matroska are extracted first with `mkvextract`, preserving the original format when supported. If MKVToolNix fails, SubExtractor falls back to FFmpeg using the global stream index reported by FFprobe.
- For non-Matroska files, or when MKVToolNix metadata is unavailable, the FFprobe/FFmpeg workflow is used.
- PGS (`hdmv_pgs_subtitle`) and VobSub (`dvd_subtitle`) tracks in Matroska are first extracted with `mkvextract` (`.sup` and `.idx`/`.sub`). If PGS extraction fails, FFmpeg is used as a fallback. Temporary files are then passed to the `pgsrip` Python API to generate SRT output.
- PGS OCR is supported in containers recognized by FFmpeg. Embedded VobSub OCR is limited to Matroska (`.mkv`/`.mks`) because FFmpeg does not provide an IDX/SUB muxer. Other containers produce an explicit track error.
- Warnings from pgsrip, Tesseract, and RapidOCR are passed through to the logs; SubExtractor does not suppress them.

## Existing files and safety

A sidecar is identified by the video's base name, language, and flags, regardless of its extension. For a generic request such as `pt`, any existing `pt`, `pt-BR`, or `pt-PT` sidecar satisfies the request. If none exists, all available variants are extracted. A specific request such as `pt-BR` requires a matching sidecar and prefers the matching track; if the video has no eligible `pt-BR` track, a generic `pt` track is used as a fallback and keeps the `pt` filename. When both `pt` and `pt-BR` are requested, the specific request is checked independently. The same rules apply to other languages. `sdh` and `forced` remain distinct identities. `--overwrite` bypasses the existing-file check and atomically replaces the output for the current track.

Extraction and OCR use the system temporary directory (inside the container when running with Docker). After a non-empty result is validated, it is copied to a temporary file next to the video and atomically moved to its final name. If extraction or copying fails, any previous output remains intact and temporary files are removed. A sudden process or host termination during the final copy can leave that temporary file behind.

On SIGTERM or SIGINT the scheduler interrupts the current scan, stops its extraction or OCR processes, and cleans up temporary files before exiting. Docker must allow enough time for cleanup; SIGKILL, a forced container shutdown, or a host failure cannot be handled by the application.

## Known limitations

1. FFprobe does not provide a standardized flag for all SDH/forced metadata. Title-based inference is intentionally keyword-driven.
2. VobSub extraction from non-Matroska containers is not implemented in this version. Text subtitle extraction remains available through FFmpeg for those containers.
3. `pgsrip` may discard corrupted images/items and still complete successfully. Its warnings are forwarded to the logs, but OCR confidence depends on the language, OCR engine, and installed training data.
4. For text streams whose codec has no known standalone format, the application attempts SRT output. Some uncommon codecs may require additional conversion.
5. `--dry-run` does not create directories or files; it only analyzes the tracks and reports the planned output paths.

## Tests

The test suite uses synthetic data and mocks for subprocesses, OCR, classification, logging, and file operations. It does not require personal video files. Run it with:

```bash
python -m pip install -e '.[test]'
pytest
```

## Docker service with scheduled scans

The container runs as a long-lived service. It can scan the media directory once at startup and then run scans according to a traditional five-field crontab expression. The video library is mounted at `/media`; extracted subtitle files are written next to their corresponding videos.

Only one SubExtractor scan can run at a time in the same container, including manually started CLI scans and dry runs. A scan that finds another one running is logged and skipped rather than queued. Scheduled times missed during a scan are also skipped. The lock is local to the container; separate containers are not coordinated.

### 1. Configure the media volume

Copy the example environment file and edit it:

```bash
cp .env.example .env
```

Set `MEDIA_PATH` to the absolute path of the video library on the host. Set `PUID` and `PGID` to the values returned by `id -u` and `id -g` so generated files are owned by the expected host user.

### 2. Configure the schedule

```dotenv
RUN_ON_START=true
CRON_SCHEDULE=0 */6 * * *
TZ=America/Sao_Paulo
```

`CRON_SCHEDULE` uses the traditional five-field crontab format:

```text
┌───────────── minute (0-59)
│ ┌─────────── hour (0-23)
│ │ ┌───────── day of month (1-31)
│ │ │ ┌─────── month (1-12 or names)
│ │ │ │ ┌───── day of week (0-7, Sunday = 0 or 7)
│ │ │ │ │
* * * * *
```

Examples:

| Expression | Schedule |
|---|---|
| `0 */6 * * *` | Every 6 hours, at minute zero |
| `0 3 * * *` | Every day at 03:00 |
| `0 4 * * 0` | Every Sunday at 04:00 |
| `*/30 * * * *` | Every 30 minutes |

The time zone is controlled by `TZ`. The expression is validated at startup; an invalid expression prevents the service from starting.

### 3. Build and start

```bash
docker compose build
docker compose up -d
```

Follow the service logs:

```bash
docker compose logs -f subextractor
```

Stop the service:

```bash
docker compose down
```

### Docker environment variables

All SubExtractor CLI options are configured in `.env` and applied to every scan, both at startup and on scheduled runs:

| Variable | Default | Description |
|---|---:|---|
| `MEDIA_PATH` | required | Host directory mounted at `/media` |
| `PUID` / `PGID` | `1000` | User and group IDs used inside the container |
| `TZ` | `America/Sao_Paulo` | Time zone used by the scheduler |
| `RUN_ON_START` | `true` | Run a scan immediately when the container starts |
| `CRON_SCHEDULE` | `0 */6 * * *` | Five-field crontab schedule |
| `SUBEXTRACTOR_LANGUAGES` | `en,pt,pt-BR` | Languages to process |
| `SUBEXTRACTOR_INCLUDE_FORCED` | `true` | Include forced tracks |
| `SUBEXTRACTOR_INCLUDE_SDH` | `true` | Include SDH/HOH tracks |
| `SUBEXTRACTOR_EXCLUDE_IMAGE` | `false` | Exclude image-based subtitles |
| `SUBEXTRACTOR_EXCLUDE_COMMENTARY` | `true` | Exclude commentary tracks |
| `SUBEXTRACTOR_EXCLUDE_SIGNS` | `true` | Exclude signs/songs/lyrics/karaoke tracks |
| `SUBEXTRACTOR_UNKNOWN_LANGUAGE` | `ignore` | Handle unknown languages: `ignore` or `extract` |
| `SUBEXTRACTOR_OVERWRITE` | `false` | Replace existing subtitles |
| `SUBEXTRACTOR_DRY_RUN` | `false` | Simulate extraction without writing subtitle files |
| `SUBEXTRACTOR_LOG_LEVEL` | `INFO` | Log verbosity |

The `ffmpeg`, `ffprobe`, `mkvextract`, and `mkvmerge` executables are installed in the image and discovered through `PATH`; they do not need environment variable configuration.

After changing `.env`, recreate the container to apply the new values:

```bash
docker compose up -d --force-recreate
```

### Scheduler behavior

- `RUN_ON_START=true` triggers a scan as soon as the service starts. Set it to `false` to wait for the next scheduled time.
- Scans run sequentially. A new scan never starts while a previous scan is still running. Schedule times that pass during a scan are not queued; the next run is calculated after the current scan finishes.
- The scheduler does not run a scan immediately after `.env` changes. Recreate the container to apply configuration changes.
- The `/media` volume must allow read and write access for the user configured by `PUID`/`PGID`.
- To test without changing the media library, set `SUBEXTRACTOR_DRY_RUN=true`.
- To add OCR languages, add the corresponding `tesseract-ocr-<code>` packages to the `Dockerfile` and rebuild the image.

## GitHub Container Registry

The GitHub Actions workflow at `.github/workflows/docker-publish.yml` builds the Docker image and publishes it to GitHub Container Registry (GHCR).

- Pushes to `main` build and publish the `latest`, branch, and commit-SHA tags.
- Pull requests targeting `main` build the image without publishing it.
- The workflow can also be started manually with **Actions → Docker Publish → Run workflow**.
- The published image name is `ghcr.io/<owner>/<repository>`.

Make sure GitHub Actions has permission to write packages for the repository. The workflow uses the automatically provided `GITHUB_TOKEN`; no personal access token is required.

## Repository and Docker context

The `.gitignore` and `.dockerignore` files use allowlists. Add new project files or directories to `.gitignore` when they need to be tracked, and update `.dockerignore` when they are also required to build the image. Local `.env` files and generated files are excluded.
