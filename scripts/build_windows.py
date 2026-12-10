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

import windows  # the window rules in scripts/windows.py (to_instant, make_window, ...)


NOTICES_CSV = Path("data/interim/ahs/notices.csv")
WINDOWS_CSV = Path("data/interim/ahs/ed_windows.csv")
UNREAD_CSV = Path("data/interim/ahs/ed_blocks_unread.csv")

WINDOW_FIELDS = [
    "snapshot_date", "town_raw", "facility_raw",
    "start_date_field",   # the block's "Start Date" text, as written
    "window_text",        # the exact piece of text the window came from
    "start_iso", "end_iso", "duration_min",
    "reduction_text",     # whole "Bed or Space Reduction" line, kept for the eligibility codebook (T04)
]
UNREAD_FIELDS = [
    "snapshot_date", "town_raw", "facility_raw",
    "start_date_field", "end_date_field", "reduction_text",
]


def ed_blocks(notice_text):
    """Return the Emergency Department blocks in one facility's notice text.

    One notice can hold several services, each starting with
    "Program or Service:". Return only the blocks whose service mentions
    "emergency".
    """
    # Hints:
    # 1. notice_text.split("Program or Service:") gives one piece per service.
    #    The first piece is whatever came before the first service (usually "").
    # 2. The service name is the first line of each piece:  piece.strip().splitlines()[0]
    # 3. Keep the piece if "emergency" is in the name, lower-cased.
    #    Real names include "Emergency Department", "Emergency Dept",
    #    "Acute Care / Emergency Department". Watch out for
    #    "Surgery - Emergent/Unscheduled": this is not an ED block, and the
    #    lower-case test above correctly leaves it out ("emergent" is not "emergency").
    # Check: across all of notices.csv you should get about 4,680 ED blocks.
    raise NotImplementedError("write ed_blocks")


def read_field(block, field_name):
    """Return the text after "field_name:" in a block, or "" if the line is missing.

    Example: read_field(block, "Start Date") -> "June 2, 2025"
    """
    # Hints:
    # - Loop over block.splitlines(); find the line that starts with field_name + ":".
    # - Return the part after the colon, with .strip() (some have two spaces:
    #   "Start Date:  January 14, 2022").
    # - About 9 ED blocks have no Start Date line, so "" must be a normal result.
    raise NotImplementedError("write read_field")


def clock_to_hhmm(clock_text):
    """Turn a clock time as written into "HHMM" (24-hour).

    "1600" -> "1600"   "7 am" -> "0700"   "8 pm" -> "2000"
    "12 am" -> "0000"  "12 pm" -> "1200"  "9:00pm" -> "2100"
    """
    # Hints:
    # - Lower-case it and remove spaces, dots and ":" first ("8 a.m." -> "8am").
    # - If it ends in "am" or "pm", cut that off and remember which one it was.
    # - What is left is "7", "12" or "900" (from "9:00"). If it is 1-2 digits, it is
    #   hours only; add "00" for minutes.
    # - 12 am is midnight (00), 12 pm is noon (12); otherwise pm adds 12 hours.
    # - Return a 4-character string: f"{hours:02d}{minutes:02d}".
    # Edge case from the data: "August 31 (12 am)" read literally is the START of
    # August 31, though the notice probably means the end. Convert it literally here;
    # the ruling belongs in the T03 rule table.
    raise NotImplementedError("write clock_to_hhmm")


def find_windows(reduction_text, start_date):
    """Find every dated window in one reduction line.

    start_date is a date object from the block's Start Date (used for the year).
    Returns a list of (window_text, start, end), where start and end are
    time-zone-aware datetimes made with windows.to_instant.
    """
    # Hints:
    # 1. Write ONE regular expression that matches a pair of dates first:
    #       Month D (time) <dash or "to"> Month D (time)
    #    and get it working before adding the same-day form.
    #    Build it from pieces stored in variables, for example:
    #       month = r"(January|February|...|December)"
    #       time  = r"[^()]+"          # anything inside the brackets
    #    Use named groups (?P<name>...) so you can read the parts with match.group("name").
    #    Dashes in the data are "-" and "–" (a different character), and sometimes "to".
    # 2. Use re.finditer(pattern, reduction_text) to loop over ALL matches, not just the first.
    # 3. For each match, build the dates: datetime.strptime(f"{month} {day} {year}", "%B %d %Y")
    # 4. The year: start with start_date.year. If the window's month is earlier
    #    than start_date's month (e.g. Start Date December 28, window "January 2"),
    #    use year + 1. Do the same check for the end month against the start month
    #    ("December 31 (2100) - January 1 (0700)"). 8 distinct blocks cross a year.
    # 5. windows.to_instant(date_text, hhmm) wants "2025-06-02" and "1700";
    #    use clock_to_hhmm for the time and date.isoformat() for the date.
    # 6. Then add the same-day form "March 6 (0800 - 1900)" as a second pattern.
    # 7. If make_window raises ValueError (end not after start), do not crash:
    #    leave that window out and print the text so you can look at it.
    #
    # Toy example of the same idea (not project data):
    #     text = "Bus 5 (0930) to Bus 7 (1015), Bus 9 (1100) to Bus 2 (1130)"
    #     pattern = r"Bus (?P<a>\d+) \((?P<t1>\d{4})\) to Bus (?P<b>\d+) \((?P<t2>\d{4})\)"
    #     for m in re.finditer(pattern, text):
    #         print(m.group(0), m.group("a"), m.group("t1"))
    raise NotImplementedError("write find_windows")


def main():
    # Steps:
    # 1. Open NOTICES_CSV with csv.DictReader. Columns you need: snapshot_date,
    #    town_raw, facility_raw, notice_text_raw.
    # 2. For each row, for each block in ed_blocks(row["notice_text_raw"]):
    #      - reduction = read_field(block, "Bed or Space Reduction")
    #      - start_text = read_field(block, "Start Date")
    #      - if start_text is "", add the block to the unread list and move on.
    #      - start_date = datetime.strptime(start_text, "%B %d, %Y").date()
    #      - found = find_windows(reduction, start_date)
    #      - if nothing found: add the block to the unread list.
    #      - else: one output row per window. windows.window_to_text gives
    #        start_iso/end_iso; windows.duration_minutes gives duration_min.
    # 3. Write both lists with csv.DictWriter (WINDOW_FIELDS, UNREAD_FIELDS).
    # 4. Print four counts: ED blocks seen, blocks with windows, unread blocks,
    #    windows written.
    #
    # How to check the result:
    # - About 6 in 10 distinct ED texts contain a dated window, so expect a few
    #   thousand window rows and a long unread list. That is fine for version 1.
    # - Pick 10 random rows of ed_windows.csv and compare each with its
    #   reduction_text by eye. Write down any mistake in tests/test_build_windows.py.
    # - Sort ed_blocks_unread.csv by reduction_text and skim it: it tells you which
    #   format to handle next.
    raise NotImplementedError("write main")


if __name__ == "__main__":
    main()
