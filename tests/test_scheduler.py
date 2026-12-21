from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from subextractor.scheduler import next_run


def test_cron_next_run_with_timezone():
    now = datetime(2026, 12, 20, 19, 42, tzinfo=ZoneInfo("America/Sao_Paulo"))
    result = next_run("30 2 * * *", now)
    assert result == datetime(2026, 12, 21, 2, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))


def test_cron_every_six_hours():
    now = datetime(2026, 12, 20, 19, 42, tzinfo=ZoneInfo("UTC"))
    assert next_run("0 */6 * * *", now) == datetime(2026, 12, 21, 0, 0, tzinfo=ZoneInfo("UTC"))


def test_cron_rejects_invalid_expression():
    with pytest.raises(ValueError, match="Invalid CRON_SCHEDULE"):
        next_run("every six hours", datetime.now(ZoneInfo("UTC")))


def test_cron_weekday_names():
    now = datetime(2026, 12, 20, 19, 42, tzinfo=ZoneInfo("UTC"))
    assert next_run("0 4 * * sun", now) == datetime(2026, 12, 27, 4, 0, tzinfo=ZoneInfo("UTC"))


def test_step_wildcard_keeps_cron_day_of_week_semantics():
    now = datetime(2026, 12, 20, 19, 42, tzinfo=ZoneInfo("UTC"))
    # When the day-of-month field starts with *, the day-of-week field restricts execution.
    result = next_run("0 4 */2 * 0", now)
    assert result == datetime(2026, 12, 27, 4, 0, tzinfo=ZoneInfo("UTC"))
