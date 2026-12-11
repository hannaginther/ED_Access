"""Make one clean row per distinct ED notice.

The same notice is copied onto every snapshot page until AHS takes it down
(4,786 ED sections, but only about 1,060 distinct ones). This step keeps each
distinct notice once and records when it was first and last seen.

    Reads:   data/interim/ahs/notices.csv
    Writes:  data/interim/ahs/ed_notices.csv   (columns: docs/data_dictionary.md)

Run from the project folder:
    python scripts/build_ed_notices.py

Suggested order: write the small functions first (A to F), then the four
steps of the pipeline (G to J), then main (K).
"""

from datetime import date, datetime
import hashlib
import re

import pandas as pd

# ed_blocks and read_field are already written and tested in build_windows.py
from build_windows import ed_blocks, read_field


NOTICES_CSV = "data/interim/ahs/notices.csv"
SNAPSHOTS_CSV = "data/interim/ahs/snapshots.csv"
ED_NOTICES_CSV = "data/interim/ahs/ed_notices.csv"

# Snapshots are about 3 days apart (up to 14), so last_seen is only accurate
# to within a few days. Differences smaller than this count as "on time".
ON_TIME_TOLERANCE_DAYS = 7

# The two ways the notices write a date
DATE_FORMATS = ["%B %d, %Y", "%B %d %Y"]

# Column order for the output (same as docs/data_dictionary.md)
OUTPUT_COLUMNS = [
    "notice_id", "town", "facility_name", "program_service",
    "first_seen", "last_seen", "n_snapshots",
    "start_date", "start_date_raw", "anticipated_end_date", "anticipated_end_raw",
    "end_status", "reduction", "has_times", "reason",
    "pct_in_operation", "historical_avg_occupancy", "section_text",
]


# ---------------------------------------------------------------------------
# Small functions
# ---------------------------------------------------------------------------

def parse_date(text):
    """Turn a written date into "YYYY-MM-DD", or "" if it can't be read.

    "June 2, 2025" -> "2025-06-02"
    "June 27 2024" -> "2024-06-27"   (no comma: 27 notices write it this way)
    "TBD"          -> ""
    """
    # TODO A
    # Step 1. Write a for loop over DATE_FORMATS. Call the loop variable fmt.
    for fmt in DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
    return ""


def read_any_field(section, labels):
    """Return the first non-empty field among several labels for the same thing.

    read_any_field(section, ["Bed or Space Reduction", "Number of Closures"])
    """
    # TODO B
    for label in labels:
        value = read_field(section, label)
        if value != "":
            return value
        else:
            return ""


def read_pct(section):
    """Percentage of beds or spaces in operation as a number, or "" if not given.

    "0%" -> 0    "89%" -> 89    "N / A" -> ""    (field missing) -> ""
    """
    # TODO C
    pct_labels = ["Percentage of Beds or Spaces in Operation",
                  "Percentage of Beds in Operation"]
    pct_operating = read_any_field(section, pct_labels)

    pct = pct_operating.replace("%", "").strip()
    if pct.isdigit():
        return int(pct)
    else:
        return ""


def has_times(reduction_text):
    """True if the reduction text gives any clock time ("1700", "8 am", "9:00pm")."""
    # TODO D
    text = reduction_text.lower()
    pattern_a = r"\d{4}"
    pattern_b = r"\d\s?(:\d\d)?\s?[ap]\.?m\.?\b"

    if re.search(pattern_a) or re.search(pattern_b):
        return
    else:
        return ""


def make_notice_id(town, facility, section_text):
    """A short ID that stays the same every time the script runs.

    It is made from the notice's content, so adding new snapshots later never
    renumbers old notices.
    """

    id_string = town + "|" + facility + "|" + section_text
    id_code = hashlib.sha256(id_string.encode("utf-8")).hexdigest()

    return "N" + id_code[:10]


def end_status(last_seen, anticipated_end, final_snapshot):
    """Compare when the notice disappeared with when it was expected to end.

    Returns one of: "still_active", "no_anticipated_end_date", "early", "on_time", "extended".
    All three inputs are "YYYY-MM-DD" text; anticipated_end may be "".
    """
    if last_seen == final_snapshot:
        return "still_active"

    if anticipated_end == "":
        return "no_anticipated_end_date"

    date_ended = date.fromisoformat(last_seen)
    date_anticipated = date.fromisoformat(anticipated_end)
    # negative = early, positive = late
    days_extended = (date_ended - date_anticipated).days

    if days_extended > ON_TIME_TOLERANCE_DAYS:
        return "extended"
    if days_extended < -ON_TIME_TOLERANCE_DAYS:
        return "early"
    return "on_time"

# ---------------------------------------------------------------------------
# Pipeline steps
# ---------------------------------------------------------------------------


def load_sections():
    """One row per ED section per snapshot (about 4,786 rows)."""
    notices_df = pd.read_csv("NOTICES_CSV", dtype=str, keep_default_na=False)

    for row in notices_df.tuples():
        label = row.snapshot_date, row.town, row.facility_name, row.section_text.strip()
        pd.DataFrame({"snapshot"})

    # TODO G
    # Steps:
    # 1. Read NOTICES_CSV into a DataFrame, keeping every column as text.
    # 2. Loop over its rows, and over the ED sections in each row's notice text.
    # 3. For each section, collect a dict with: snapshot_date, town, facility_name,
    #    section_text (stripped).
    # 4. Return the collected dicts as a DataFrame.
    #
    # New concept: reading and looping a table with pandas.
    #     fruit = pd.read_csv("fruit.csv", dtype=str, keep_default_na=False)
    #     for row in fruit.itertuples():
    #         print(row.name, row.price)     # columns become attributes
    #     pd.DataFrame([{"name": "apple"}, {"name": "pear"}])   # list of dicts -> table
    # dtype=str keeps everything as text. keep_default_na=False keeps empty cells
    # as "" instead of NaN, so your functions always get a string.
    #
    # Check: 4,786 rows.
    raise NotImplementedError


def collapse_to_notices(sections):
    """One row per distinct notice, with first_seen, last_seen and n_snapshots."""
    # TODO H
    # Steps:
    # 1. Group the rows so each distinct notice (town + facility + text) is one group.
    # 2. For each group, get the earliest date, the latest date and the number of rows.
    #
    # New concept: groupby + agg. Rows with the same key become one row, and you
    # name each new column and say how to summarise it:
    #     sales = pd.DataFrame({"shop": ["A", "A", "B"], "day": ["01", "03", "02"]})
    #     sales.groupby("shop", as_index=False).agg(
    #         first_day=("day", "min"), n_sales=("day", "size"))
    #     ->  shop first_day n_sales
    #         A    01        2
    #         B    02        1
    # You can group by a list of columns too. as_index=False keeps them as
    # normal columns. min/max work on YYYY-MM-DD text, since it sorts in date order.
    #
    # Check: about 1,060 rows.
    raise NotImplementedError


def add_columns(notices, final_snapshot):
    """Add every column of the data dictionary. Returns the table."""
    # TODO I
    # Steps:
    # 1. Add the columns that come straight from section_text: reason,
    #    program_service (the first line), reduction, start_date_raw,
    #    anticipated_end_raw, pct_in_operation, historical_avg_occupancy.
    #    The data dictionary lists which label(s) each one uses.
    # 2. Add the columns made from those: start_date, anticipated_end_date, has_times.
    # 3. Add the columns that need several columns at once: notice_id, end_status.
    # 4. Return the table.
    #
    # New concept: .apply runs a function on every cell of a column, and
    # "lambda x: ..." is a one-line function you write in place.
    #     fruit["name_upper"] = fruit["name"].apply(lambda x: x.upper())
    # With axis=1 on the whole table, the lambda gets one ROW at a time, so it
    # can use several columns:
    #     fruit["label"] = fruit.apply(lambda r: r["name"] + " $" + r["price"], axis=1)
    raise NotImplementedError


def write_and_report(notices):
    """Write the table and print a few checks."""
    # TODO J
    # Steps:
    # 1. Keep only OUTPUT_COLUMNS, in that order.
    # 2. Sort by facility_name, then first_seen.
    # 3. Write to ED_NOTICES_CSV without the index column.
    # 4. Print: number of notices, whether notice_id is unique (must be True),
    #    how many start_date are blank, and the count of each end_status.
    #
    # Pandas tools you'll need (generic example):
    #     fruit[["name", "price"]]                  keep and order columns
    #     fruit.sort_values(["name", "price"])      sort
    #     fruit.to_csv("out.csv", index=False)      write
    #     fruit["name"].is_unique                   True if no repeats
    #     (fruit["price"] == "").sum()              count blanks
    #     fruit["name"].value_counts()              count of each value
    raise NotImplementedError


def main():
    # TODO K
    # Run G, H, I and J in order. I needs final_snapshot: the newest
    # snapshot_date in SNAPSHOTS_CSV.
    raise NotImplementedError


if __name__ == "__main__":
    main()
