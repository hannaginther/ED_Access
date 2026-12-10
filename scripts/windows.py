"""Build interruption windows from transcribed boundaries (Task T2).

In scope: Alberta local times -> time-zone-aware half-open windows
[start, end); one daily recurring rule; merging repeated, overlapping and
touching windows at ONE facility and ONE service condition; elapsed
durations in whole minutes.

Not in scope (deferred): parsing notice text, revision precedence,
open-ended (TBD) notices, service states, eligibility, multi-facility
intervals.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


ALBERTA = ZoneInfo("America/Edmonton")
UTC = ZoneInfo("UTC")
RULE_VERSION = "0.1.0"

# Z-2: touching windows (end of one == start of the next) merge, for the
# same facility and service condition only. Merging creates new window
# records; the input rows are never edited and remain the provenance.
MERGE_TOUCHING = True


def to_instant(local_date, local_hhmm):
    """Alberta local date ("2024-03-09") and time ("2100") -> aware datetime."""
    d = date.fromisoformat(local_date.strip())
    hhmm = local_hhmm.strip().zfill(4)
    return datetime(d.year, d.month, d.day, int(hhmm[:2]), int(hhmm[2:]), tzinfo=ALBERTA)


def make_window(start, end):
    """Return (start, end); reject windows with end <= start."""
    if end.astimezone(UTC) <= start.astimezone(UTC):
        raise ValueError(f"Window end {end} is not after start {start}")
    return (start, end)


def duration_minutes(window):
    """Elapsed whole minutes. Converts to UTC first, so DST changes count."""
    start, end = window
    seconds = (end.astimezone(UTC) - start.astimezone(UTC)).total_seconds()
    return int(seconds // 60)


def merge_windows(windows):
    """Return sorted, non-overlapping windows covering the same time."""
    in_utc = sorted((s.astimezone(UTC), e.astimezone(UTC)) for s, e in windows)
    merged = []
    for start, end in in_utc:
        if merged:
            last_start, last_end = merged[-1]
            overlaps = start < last_end
            touches = start == last_end
            if overlaps or (touches and MERGE_TOUCHING):
                merged[-1] = (last_start, max(last_end, end))
                continue
        merged.append((start, end))
    return [(s.astimezone(ALBERTA), e.astimezone(ALBERTA)) for s, e in merged]


def expand_daily_rule(first_night, last_night, start_hhmm, end_hhmm):
    """One window per night, first_night to last_night inclusive.

    If end_hhmm <= start_hhmm the window ends the next day (e.g. 2100-0900).
    """
    first = date.fromisoformat(first_night.strip())
    last = date.fromisoformat(last_night.strip())
    crosses_midnight = int(end_hhmm) <= int(start_hhmm)

    windows = []
    day = first
    while day <= last:
        end_day = day + timedelta(days=1) if crosses_midnight else day
        windows.append(make_window(
            to_instant(day.isoformat(), start_hhmm),
            to_instant(end_day.isoformat(), end_hhmm),
        ))
        day += timedelta(days=1)
    return windows


def build_windows_for_fixture(rows):
    """Turn one fixture's input rows into merged windows."""
    windows = []
    for row in rows:
        row_type = row["row_type"].strip()
        if row_type == "window":
            windows.append(make_window(
                to_instant(row["start_date"], row["start_hhmm"]),
                to_instant(row["end_date"], row["end_hhmm"]),
            ))
        elif row_type == "daily_rule":
            windows.extend(expand_daily_rule(
                row["start_date"], row["end_date"], row["start_hhmm"], row["end_hhmm"]))
        else:
            raise ValueError(f"Unknown row_type {row_type!r} in fixture {row['fixture_id']}")
    return merge_windows(windows)


def window_to_text(window):
    """Return (start_iso, end_iso) like "2024-03-09T21:00-07:00"."""
    start, end = window
    return (
        start.astimezone(ALBERTA).isoformat(timespec="minutes"),
        end.astimezone(ALBERTA).isoformat(timespec="minutes"),
    )
