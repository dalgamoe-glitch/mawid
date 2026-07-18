"""Effective opening windows for a date: exceptions override weekly hours.

`weekly` keys and `date.weekday()` use different conventions (weekly is
0=Sunday, matching the file/schema; Python's weekday() is 0=Monday), so the
conversion below is required, not decorative.
"""
import datetime as dt


def business_weekday(day: dt.date) -> int:
    return (day.weekday() + 1) % 7


def effective_windows(
    weekly: dict[int, list[tuple[dt.time, dt.time]]],
    exceptions: dict[dt.date, dict],
    day: dt.date,
) -> list[tuple[dt.time, dt.time]]:
    exc = exceptions.get(day)
    if exc is not None:
        return [] if exc["closed"] else exc["open"]
    return weekly.get(business_weekday(day), [])
