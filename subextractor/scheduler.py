"""Scheduler service for running SubExtractor periodically."""
from __future__ import annotations

import logging
import os
import signal
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


from .cli import main as run_cli

LOG = logging.getLogger("subextractor.scheduler")
STOP = threading.Event()


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "true"}


def _timezone() -> ZoneInfo:
    name = os.getenv("TZ", "UTC")
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Invalid time zone in TZ: {name}") from exc


_MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
)}
_WEEKDAYS = {name: number for number, name in enumerate(
    ("sun", "mon", "tue", "wed", "thu", "fri", "sat"), 0
)}


def _parse_cron_field(expression: str, minimum: int, maximum: int, names=None) -> tuple[set[int], bool]:
    """Parse wildcards, lists, ranges, and steps in a crontab field."""
    expression = expression.lower()
    wildcard = expression == "*" or expression.startswith("*/")
    values: set[int] = set()

    def number(raw: str) -> int:
        if names and raw in names:
            return names[raw]
        value = int(raw)
        if value < minimum or value > maximum:
            raise ValueError
        return value

    try:
        for part in expression.split(","):
            if not part:
                raise ValueError
            base, slash, step_text = part.partition("/")
            step = int(step_text) if slash else 1
            if step < 1:
                raise ValueError
            if base == "*":
                first, last = minimum, maximum
            elif "-" in base:
                left, right = base.split("-", 1)
                first, last = number(left), number(right)
                if first > last:
                    raise ValueError
            else:
                first = last = number(base)
            values.update(range(first, last + 1, step))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"invalid crontab field: {expression}") from exc

    if minimum == 0 and maximum == 7:
        if 7 in values:
            values.add(0)
            values.discard(7)
    return values, wildcard


def _parse_schedule(schedule: str):
    fields = schedule.split()
    if len(fields) != 5:
        raise ValueError(
            "Invalid CRON_SCHEDULE. Use the five-field crontab format: "
            "minute hour day-of-month month day-of-week."
        )
    try:
        minute, _ = _parse_cron_field(fields[0], 0, 59)
        hour, _ = _parse_cron_field(fields[1], 0, 23)
        day, day_wild = _parse_cron_field(fields[2], 1, 31)
        month, _ = _parse_cron_field(fields[3], 1, 12, _MONTHS)
        weekday, weekday_wild = _parse_cron_field(fields[4], 0, 7, _WEEKDAYS)
    except ValueError as exc:
        raise ValueError(f"Invalid CRON_SCHEDULE: {exc}") from exc
    return minute, hour, day, month, weekday, day_wild, weekday_wild


def next_run(schedule: str, now: datetime) -> datetime:
    """Returns the next occurrence of a traditional crontab expression."""
    minute, hour, day, month, weekday, day_wild, weekday_wild = _parse_schedule(schedule)
    # Round up to the next whole minute; scans are never scheduled in the past.
    candidate = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    # Five years cover leap days without allowing an infinite search loop.
    limit = candidate + timedelta(days=366 * 5)
    while candidate <= limit:
        cron_weekday = (candidate.weekday() + 1) % 7  # Sunday = 0
        day_match = candidate.day in day
        weekday_match = cron_weekday in weekday
        if not day_wild and not weekday_wild:
            day_match = day_match or weekday_match  # traditional crontab semantics
        elif day_wild:
            day_match = weekday_match
        elif weekday_wild:
            day_match = day_match
        if (candidate.minute in minute and candidate.hour in hour
                and candidate.month in month and day_match):
            return candidate
        candidate += timedelta(minutes=1)
    raise ValueError("CRON_SCHEDULE has no occurrence within the next five years.")


def execute_scan(reason: str) -> int:
    """Runs a full scan of the directory mounted at /media."""
    media = Path("/media")
    if not media.is_dir():
        LOG.error("The /media directory is not mounted or does not exist.")
        return 2

    LOG.info("Starting scan (%s) in %s", reason, media)
    try:
        result = run_cli([str(media)])
    except SystemExit as exc:
        result = int(exc.code or 0)
    except Exception:
        LOG.exception("Unexpected error during scan.")
        result = 1

    if result == 0:
        LOG.info("Scan completed (%s).", reason)
    else:
        LOG.error("Scan finished with exit code %s (%s).", result, reason)
    return result


def _stop(signum, _frame) -> None:
    LOG.info("Received signal %s; shutting down scheduler...", signum)
    STOP.set()


def main() -> int:
    logging.basicConfig(
        level=os.getenv("SUBEXTRACTOR_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    schedule = os.getenv("CRON_SCHEDULE", "0 */6 * * *").strip()
    timezone = _timezone()
    # Validate the expression before startup so invalid schedules fail fast.
    upcoming = next_run(schedule, datetime.now(timezone))

    LOG.info("SubExtractor Scheduler started.")
    LOG.info("Watched directory: /media")
    LOG.info("Schedule: %s (time zone: %s)", schedule, timezone.key)
    LOG.info("Run on startup: %s", _env_bool("RUN_ON_START", True))

    if _env_bool("RUN_ON_START", True) and not STOP.is_set():
        execute_scan("startup")
        upcoming = next_run(schedule, datetime.now(timezone))

    while not STOP.is_set():
        now = datetime.now(timezone)
        wait_seconds = max(0.0, (upcoming - now).total_seconds())
        if STOP.wait(wait_seconds):
            break
        if STOP.is_set():
            break

        execute_scan("scheduled run")
        # Calculate the next occurrence after the scan: runs never overlap and
        # missed runs are not replayed while a scan is in progress.
        upcoming = next_run(schedule, datetime.now(timezone))
        LOG.info("Next scan: %s", upcoming.isoformat())

    LOG.info("Scheduler stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
