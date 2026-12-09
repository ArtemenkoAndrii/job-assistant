"""Every time the UI shows is Europe/Madrid, from one module (spec #95: AC1, AC2)."""

import re
from datetime import UTC, datetime
from pathlib import Path

from jobfinder.web import localtime
from jobfinder.web.run_view import when

WINTER = datetime(2026, 12, 9, 14, 14, tzinfo=UTC)
SUMMER = datetime(2026, 7, 9, 14, 14, tzinfo=UTC)


def test_ac1_winter_time_is_one_hour_ahead() -> None:
    assert localtime.long(WINTER) == "9 Dec 2026, 15:14 Madrid"
    assert localtime.short(WINTER) == "9 Dec, 15:14 Madrid"


def test_ac1_summer_time_is_two_hours_ahead() -> None:
    assert localtime.long(SUMMER) == "9 Jul 2026, 16:14 Madrid"


def test_ac1_the_calendar_day_is_the_madrid_day() -> None:
    assert localtime.day(datetime(2026, 12, 9, 23, 30, tzinfo=UTC)) == "10 Dec 2026"


def test_ac1_the_run_page_time_is_madrid() -> None:
    assert when(WINTER) == "9 Dec 2026, 15:14 Madrid"


def test_ac2_no_view_formats_utc() -> None:
    web = Path(localtime.__file__).parent
    offenders = [
        str(path.relative_to(web))
        for path in [*web.glob("*.py"), *web.glob("templates/*.html")]
        if path.name != "localtime.py"
        and re.search(r"astimezone\(UTC\)|\bUTC\"|strftime", path.read_text())
    ]
    assert offenders == []
