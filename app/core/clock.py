"""Times as text. UTC and always the same width, so comparing the text compares the times."""
from datetime import datetime, timedelta, timezone


def stamp(moment: datetime) -> str:
    with_microseconds = moment.strftime("%Y-%m-%dT%H:%M:%S.%f")
    with_milliseconds = with_microseconds[:-3]
    return with_milliseconds + "Z"


def from_now(seconds: float) -> str:
    """The time this many seconds from now. Negative means ago."""
    return stamp(datetime.now(timezone.utc) + timedelta(seconds=seconds))


def now() -> str:
    return from_now(0)
