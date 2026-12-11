"""Read ED interruption windows out of the AHS notice text (Task T03).

One job: find the dated, timed windows written in each Emergency Department
notice and turn them into time-zone-aware windows. Nothing is merged and no
notice is preferred over another. Those are later steps (T03 rules).

    Reads:   data/interim/ahs/notices.csv           (from extract_notices.py)
    Writes:  data/interim/ahs/ed_windows.csv        one row per window found
             data/interim/ahs/ed_blocks_unread.csv  ED blocks with no window found

Run from the project folder:
    python scripts/build_windows.py

What the ED text looks like (real examples from notices.csv):

    Program or Service: Emergency Department
    Bed or Space Reduction: Emergency department closed June 2 (1700) to June 6 (1700)
    Reason: Due to clinical personnel shortage
    Start Date: June 2, 2025
    Anticipated End Date: June 6, 2025

  The windows are in the "Bed or Space Reduction" line. Two formats cover most of them:
    pair of dates:  "August 27 (8 am) – August 28 (8 am)"     ("-", "–" or "to")
    same day:       "March 6 (0800 - 1900)"
  The text never gives a year. Take it from the block's "Start Date" line.

What this first version leaves in ed_blocks_unread.csv (review them later):
  - daily rules with no dates, e.g. "closed from 2100-0900 daily"
    (these use Start Date / Anticipated End Date; windows.expand_daily_rule can
    build them in a second pass)
  - time written before the date, e.g. "1900 July 11 - 0700 July 12"
  - care-space counts ("6 out of 6 Emergency Care Spaces"), "N / A", blank text
  - typos such as "Septembre"
"""

import csv
from datetime import datetime
from pathlib import Path
import re

# the window rules in scripts/windows.py (to_instant, make_window, ...)
import windows


NOTICES_CSV = Path("data/interim/ahs/notices.csv")
WINDOWS_CSV = Path("data/interim/ahs/ed_windows.csv")
UNREAD_CSV = Path("data/interim/ahs/ed_blocks_unread.csv")

WINDOW_FIELDS = [
    "snapshot_date", "town_raw", "facility_raw",
    "start_date_field",   # the block's "Start Date" text, as written
    "window_text",        # the exact piece of text the window came from
    "start_iso", "end_iso", "duration_min",
    "reduction_text",     # whole "Bed or Space Reduction" line
]
UNREAD_FIELDS = [
    "snapshot_date", "town_raw", "facility_raw",
    "start_date_field", "end_date_field", "reduction_text",
]


def ed_blocks(notice_text):
    """Return the Emergency Department sections of one notice's text.

    A notice can describe several services. Each starts with "Program or Service:",
    followed by that service's name and its own Reduction / Reason / Start Date lines.
    """
    ed_sections = []
    service_sections = notice_text.split("Program or Service:")

    # service_sections[0] is the text before the first label (usually ""), so skip it
    for service_section in service_sections[1:]:
        section_lines = service_section.strip().splitlines()

        if not section_lines:
            continue

        service_name = section_lines[0]
        if "emergency" in service_name.lower():
            ed_sections.append(service_section)
    return ed_sections


def read_field(service_section, field_name):
    """Return the text after "field_name:" in one service section, or "" if the line is missing.

    Example: read_field(ed_section, "Start Date") -> "June 2, 2025"
    """
    label = field_name + ":"

    for line in service_section.splitlines():
        if line.startswith(label):
            pieces = line.split(":", 1)
            return pieces[1].strip()
    return ""


def clock_to_hhmm(written_time):
    """Turn a clock time as written into "HHMM" (24-hour).

    "1600" -> "1600"   "7 am" -> "0700"   "8 pm" -> "2000"
    "12 am" -> "0000"  "12 pm" -> "1200"  "9:00pm" -> "2100"

    Raises ValueError if the text is not a clock time.
    Note: "August 31 (12 am)" is converted literally (start of August 31);
    the ruling on what the notice meant belongs in the T03 rule table.
    """

    time_clean = written_time.lower().replace(
        " ", "").replace(".", "").replace(":", "")

    if time_clean.endswith("am"):
        am_or_pm = "am"
    elif time_clean.endswith("pm"):
        am_or_pm = "pm"
    else:
        am_or_pm = ""

    time_digits = time_clean.removesuffix(am_or_pm)

    if not time_digits.isdigit() or len(time_digits) > 4:
        raise ValueError(f"not a clock time: {written_time!r}")

    # "7" or "12" is hours only; "900" or "1600" ends in two digits of minutes
    if len(time_digits) <= 2:
        hours, minutes = int(time_digits), 0
    else:
        hours, minutes = int(time_digits[:-2]), int(time_digits[-2:])

    if am_or_pm == "am" and hours == 12:
        hours = 0
    elif am_or_pm == "pm" and hours != 12:
        hours += 12

    if hours > 23 or minutes > 59:
        raise ValueError(f"not a clock time: {written_time!r}")

    return f"{hours:02d}{minutes:02d}"


# Pieces of the window patterns
MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
DAY = r"\d{1,2}"
DASH = r"\s*(?:-|–|to)\s*"
TIME = r"[^()]+"            # anything inside the brackets
TIME_NO_DASH = r"[^()\-–]+"  # a time inside brackets that also holds a dash

# pair of dates: "June 2 (1700) to June 6 (1700)", "August 27 (8 am) – August 28 (8 am)"
# (an optional comma after the day covers "October 14, (1700)")
PAIR_PATTERN = (
    rf"(?P<m1>{MONTH})\s+(?P<d1>{DAY}),?\s*\((?P<t1>{TIME})\)"
    rf"{DASH}"
    rf"(?P<m2>{MONTH})\s+(?P<d2>{DAY}),?\s*\((?P<t2>{TIME})\)"
)
# same day: "March 6 (0800 - 1900)"
SAME_DAY_PATTERN = (
    rf"(?P<m1>{MONTH})\s+(?P<d1>{DAY}),?\s*"
    rf"\((?P<t1>{TIME_NO_DASH}){DASH}(?P<t2>{TIME_NO_DASH})\)"
)


def make_date(month_name, day, year, after_month):
    """Date for "Month D"; moves to the next year if the month is earlier than after_month."""
    d = datetime.strptime(f"{month_name} {day} {year}", "%B %d %Y").date()
    if d.month < after_month:
        d = d.replace(year=year + 1)
    return d


def find_windows(reduction_text, start_date):
    """Find every dated window in one reduction line.

    start_date is a date object from the block's Start Date (used for the year).
    Returns a list of (window_text, start, end), where start and end are
    time-zone-aware datetimes made with windows.to_instant, in text order.
    """
    matches = []
    for m in re.finditer(PAIR_PATTERN, reduction_text):
        matches.append((m, True))
    for m in re.finditer(SAME_DAY_PATTERN, reduction_text):
        matches.append((m, False))
    matches.sort(key=lambda pair: pair[0].start())

    found = []
    for m, is_pair in matches:
        window_text = m.group(0)
        try:
            first_day = make_date(m.group("m1"), m.group("d1"),
                                  start_date.year, start_date.month)
            if is_pair:
                last_day = make_date(m.group("m2"), m.group("d2"),
                                     first_day.year, first_day.month)
            else:
                last_day = first_day
            start = windows.to_instant(
                first_day.isoformat(), clock_to_hhmm(m.group("t1")))
            end = windows.to_instant(
                last_day.isoformat(), clock_to_hhmm(m.group("t2")))
            start, end = windows.make_window(start, end)
        except ValueError as problem:
            print(f"  skipped {window_text!r}: {problem}")
            continue
        found.append((window_text, start, end))
    return found


def main():
    window_rows = []
    unread_rows = []
    blocks_seen = 0
    blocks_with_windows = 0

    with open(NOTICES_CSV, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            for ed_section in ed_blocks(row["notice_text_raw"]):
                blocks_seen += 1
                reduction = read_field(ed_section, "Bed or Space Reduction")
                start_text = read_field(ed_section, "Start Date")

                unread = {
                    "snapshot_date": row["snapshot_date"],
                    "town_raw": row["town_raw"],
                    "facility_raw": row["facility_raw"],
                    "start_date_field": start_text,
                    "end_date_field": read_field(ed_section, "Anticipated End Date"),
                    "reduction_text": reduction,
                }

                try:
                    start_date = datetime.strptime(
                        start_text, "%B %d, %Y").date()
                except ValueError:
                    # no Start Date, or one written another way: no year to use
                    unread_rows.append(unread)
                    continue

                found = find_windows(reduction, start_date)
                if not found:
                    unread_rows.append(unread)
                    continue

                blocks_with_windows += 1
                for window_text, start, end in found:
                    start_iso, end_iso = windows.window_to_text((start, end))
                    window_rows.append({
                        "snapshot_date": row["snapshot_date"],
                        "town_raw": row["town_raw"],
                        "facility_raw": row["facility_raw"],
                        "start_date_field": start_text,
                        "window_text": window_text,
                        "start_iso": start_iso,
                        "end_iso": end_iso,
                        "duration_min": windows.duration_minutes((start, end)),
                        "reduction_text": reduction,
                    })

    for path, fields, rows in [(WINDOWS_CSV, WINDOW_FIELDS, window_rows),
                               (UNREAD_CSV, UNREAD_FIELDS, unread_rows)]:
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    print(f"ED blocks seen:       {blocks_seen}")
    print(f"blocks with windows:  {blocks_with_windows}")
    print(f"unread blocks:        {len(unread_rows)}")
    print(f"windows written:      {len(window_rows)}")


if __name__ == "__main__":
    main()
