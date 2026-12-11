"""Keyed course dates, read from the course's calendar, for the Canvas scripts.

A course writes each date once, in its calendar repository, and publishes the
keyed list as a YAML file:

    dates:
      midterm-1: 2027-01-29
      homework-1-due: 2027-01-15

A config file names that list with `dates_from:` (a path, relative to the
config file, or an https URL), and any string in it may then say
`{{date.midterm-1}}`, which becomes `2027-01-29`, or `{{date.homework-1-due + 2 days}}`,
two days later (`- N days` for earlier; the spaces are required, since keys hold hyphens).
For text, `{{date.final-13746 | long}}` gives "Tuesday, March 16"
and `| short` gives "Tuesday, Mar 16". A time is written after it:
`"{{date.midterm-1}}T11:50"`.
An unknown key stops the run, so a renamed or removed calendar entry
cannot leave a stale date in Canvas.

Used by setup_course.py, sync_assignments.py and sync_calendar.py.
"""

import datetime as dt
import re
import urllib.request
from pathlib import Path

import yaml

DATE = re.compile(
    r"\{\{\s*date\.([A-Za-z0-9_-]+)(?:\s+([+-])\s*(\d+)\s+days?)?(?:\s*\|\s*(long|short))?\s*\}\}"
)


def load_dates(source, base):
    """Return {key: date} from a dates file given as a path (relative to base) or https URL."""
    if source is None:
        return {}
    source = str(source)
    if source.startswith("https://"):
        with urllib.request.urlopen(source, timeout=30) as response:  # noqa: S310 (https only)
            text = response.read().decode("utf-8")
    elif "://" in source:
        raise ValueError(f"dates_from must be a path or an https URL, not {source!r}")
    else:
        text = (Path(base) / source).read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    dates = data.get("dates")
    if not isinstance(dates, dict) or not dates:
        raise ValueError(f"{source}: no `dates:` mapping")
    for key, value in dates.items():
        if isinstance(value, dt.datetime) or not isinstance(value, dt.date):
            raise ValueError(f"{source}: {key} is not a date: {value!r}")
    return dates


def fill_dates(value, dates):
    """Replace {{date.KEY}} and {{date.KEY + N days}} in every string of a nested structure."""
    if isinstance(value, str):
        def one(match):
            key, sign, days, style = match.groups()
            if key not in dates:
                raise ValueError(f"no calendar date named {key!r}")
            day = dates[key]
            if sign:
                day += dt.timedelta(days=int(days) * (1 if sign == "+" else -1))
            if style == "long":
                return f"{day:%A}, {day:%B} {day.day}"
            if style == "short":
                return f"{day:%A}, {day:%b} {day.day}"
            return day.isoformat()
        filled = DATE.sub(one, value)
        if "{{" in filled and re.search(r"\{\{\s*date\.", filled):
            raise ValueError(f"unreadable calendar date in {value!r}: write {{{{date.KEY}}}} or {{{{date.KEY + N days}}}}")
        return filled
    if isinstance(value, list):
        return [fill_dates(v, dates) for v in value]
    if isinstance(value, dict):
        return {k: fill_dates(v, dates) for k, v in value.items()}
    return value
