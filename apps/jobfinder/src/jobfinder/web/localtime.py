"""The one place that turns a stored UTC moment into the time the owner reads (spec #95, R1).

Every moment is stored in UTC; every page shows Europe/Madrid with the word "Madrid" next to it.
There is no timezone setting.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

MADRID = ZoneInfo("Europe/Madrid")


def local(moment: datetime) -> datetime:
    return moment.astimezone(MADRID)


def long(moment: datetime) -> str:
    """ "9 Dec 2026, 15:14 Madrid" """
    return f"{local(moment):%-d %b %Y, %H:%M} Madrid"


def short(moment: datetime) -> str:
    """ "9 Dec, 15:14 Madrid" """
    return f"{local(moment):%-d %b, %H:%M} Madrid"


def day(moment: datetime) -> str:
    """ "9 Dec 2026", the Madrid calendar day"""
    return f"{local(moment):%-d %b %Y}"
