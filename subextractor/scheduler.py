"""Container scheduler for periodic SubExtractor runs."""

from __future__ import annotations

import logging
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter

LOGGER = logging.getLogger("subextractor.scheduler")
MEDIA_DIR = Path("/media")
_ACTIVE_PROCESS: subprocess.Popen | None = None


def env_bool(name: str, default: bool = False) -> bool:
    """Read a strict boolean environment variable."""
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    raise ValueError(
        f"{name} must be a boolean value (1/0, true/false, yes/no, on/off); "
        f"got {value!r}"
    )


def build_command() -> list[str]:
    command = [sys.executable, "/app/subextractor.py", str(MEDIA_DIR)]

    languages = os.getenv("LANGS", "en-US,pt-BR").strip()
    if languages:
        # Reuse the CLI's language-tag validation so bad configuration fails
        # during scheduler startup instead of repeating a failed daily scan.
        from .cli import validate_languages
        validate_languages(languages)
        command.extend(["--langs", languages])

    switches = (
        ("NO_SDH", "--no-sdh", True),
        ("NO_FORCED", "--no-forced", True),
        ("NO_COMMENTARY", "--no-commentary", True),
        ("NO_OCR", "--no-ocr", False),
        ("SUPPORT_ALTERNATIVE_FORMATS", "--support-alternative-formats", False),
        ("DRY_RUN", "--dry-run", False),
        ("OVERWRITE", "--overwrite", False),
    )
    for variable, flag, default in switches:
        if env_bool(variable, default):
            command.append(flag)

    return command


def request_shutdown(stop_event: threading.Event, signum: int) -> None:
    """Stop the scheduler and forward termination to the active scan process group."""
    LOGGER.info("Received signal %s; shutting down.", signum)
    stop_event.set()
    active = _ACTIVE_PROCESS
    if active is not None and active.poll() is None:
        try:
            os.killpg(active.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def run_scan(stop_event: threading.Event | None = None) -> int:
    """Run one scan in its own process group so shutdown can stop all child tools."""
    global _ACTIVE_PROCESS

    command = build_command()
    LOGGER.info("Running: %s", shlex.join(command))
    process: subprocess.Popen | None = None
    try:
        process = subprocess.Popen(command, start_new_session=True)
        _ACTIVE_PROCESS = process

        # Handle a shutdown that arrived between Popen() and publishing the
        # active process reference to the signal handler.
        if stop_event is not None and stop_event.is_set():
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

        shutdown_deadline: float | None = None
        while True:
            try:
                return_code = process.wait(
                    timeout=1 if stop_event is not None else None
                )
                break
            except subprocess.TimeoutExpired:
                # Polling lets us notice shutdown without imposing an arbitrary
                # maximum duration on a normal media scan.
                if stop_event is None or not stop_event.is_set():
                    continue
                if shutdown_deadline is None:
                    shutdown_deadline = time.monotonic() + 30
                if time.monotonic() >= shutdown_deadline:
                    LOGGER.warning(
                        "SubExtractor did not stop within 30 seconds; sending SIGKILL."
                    )
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    return_code = process.wait()
                    break

    except OSError:
        LOGGER.exception("Could not start SubExtractor.")
        return 127
    finally:
        if _ACTIVE_PROCESS is process:
            _ACTIVE_PROCESS = None

    if return_code:
        LOGGER.error("SubExtractor exited with status %s.", return_code)
    else:
        LOGGER.info("SubExtractor scan completed successfully.")
    return return_code


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if not MEDIA_DIR.is_dir():
        LOGGER.error("Media directory does not exist: %s", MEDIA_DIR)
        return 2

    schedule = os.getenv("SCHEDULER", "0 5 * * *").strip()
    if len(schedule.split()) != 5 or not croniter.is_valid(schedule):
        LOGGER.error(
            "SCHEDULER must be a valid five-field cron expression; got: %r",
            schedule,
        )
        return 2

    timezone_name = os.getenv("TZ", "UTC")
    try:
        timezone = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        LOGGER.error("Unknown timezone in TZ: %s", timezone_name)
        return 2

    try:
        startup_scan = env_bool("STARTUP_SCAN", True)
        # Validate all booleans at startup rather than failing only on a later run.
        for variable in (
            "NO_SDH", "NO_FORCED", "NO_COMMENTARY", "NO_OCR",
            "SUPPORT_ALTERNATIVE_FORMATS", "DRY_RUN", "OVERWRITE",
        ):
            env_bool(variable, variable in {"NO_SDH", "NO_FORCED", "NO_COMMENTARY"})
        build_command()
    except ValueError as exc:
        LOGGER.error("%s", exc)
        return 2

    stop_event = threading.Event()

    def handle_signal(signum: int, _frame: object) -> None:
        request_shutdown(stop_event, signum)

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    LOGGER.info("Scheduler started (schedule=%r, timezone=%s).", schedule, timezone_name)

    if startup_scan and not stop_event.is_set():
        LOGGER.info("Running startup scan.")
        if run_scan(stop_event):
            LOGGER.warning("Startup scan failed; scheduled runs remain enabled.")
    else:
        LOGGER.info("Startup scan is disabled.")

    if stop_event.is_set():
        LOGGER.info("Scheduler stopped.")
        return 0

    iterator = croniter(schedule, datetime.now(timezone))
    while not stop_event.is_set():
        next_run = iterator.get_next(datetime)
        now = datetime.now(timezone)
        delay = max(0.0, (next_run - now).total_seconds())
        LOGGER.info("Next scan scheduled for %s.", next_run.isoformat())
        if stop_event.wait(delay):
            break
        if not stop_event.is_set():
            run_scan(stop_event)
            # Rebase after each scan so a long-running job does not trigger
            # back-to-back catch-up scans for cron times that were missed.
            if not stop_event.is_set():
                iterator = croniter(schedule, datetime.now(timezone))

    LOGGER.info("Scheduler stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
