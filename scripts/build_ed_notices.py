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
    for fmt in DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed.date().isoformat()
        except ValueError:
            continue
    return ""


def read_any_field(section, labels):
    """Return the first non-empty field among several labels for the same thing.

    read_any_field(section, ["Bed or Space Reduction", "Number of Closures"])
    """
    for label in labels:
        value = read_field(section, label)
        if value != "":
            return value
    return ""


def read_pct(section):
    """Percentage of beds or spaces in operation as a number, or "" if not given.

    "0%" -> 0    "89%" -> 89    "N / A" -> ""    (field missing) -> ""
    """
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
    text = reduction_text.lower()
    pattern_a = r"\d{4}"
    pattern_b = r"\d\s?(:\d\d)?\s?[ap]\.?m\.?\b"

    if re.search(pattern_a, text) or re.search(pattern_b, text):
        return True
    else:
        return False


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
    notices_df = pd.read_csv(NOTICES_CSV, dtype=str, keep_default_na=False)

    section_rows = []

    for row in notices_df.itertuples():
        for ed_section in ed_blocks(row.notice_text_raw):
            section_rows.append({
                "snapshot_date": row.snapshot_date,
                "town": row.town_raw,
                "facility_name": row.facility_raw,
                "section_text": ed_section.strip()
            })
    sections = pd.DataFrame(section_rows)
    return sections


def collapse_to_notices(sections):
    """One row per distinct notice, with first_seen, last_seen and n_snapshots."""

    sections_grouped = sections.groupby(["town", "facility_name", "section_text"], as_index=False).agg(
        first_seen=("snapshot_date", "min"), last_seen=("snapshot_date", "max"), n_snapshots=("snapshot_date", "size"))
    return sections_grouped


def add_columns(notices, final_snapshot):
    """Add every column of the data dictionary. Returns the table."""
    # columns read straight from the section text
    notices["reason"] = notices["section_text"].apply(
        lambda x: read_field(x, "Reason"))
    notices["program_service"] = notices["section_text"].apply(
        lambda x: x.splitlines()[0].strip())
    notices["reduction"] = notices["section_text"].apply(
        lambda x: read_any_field(x, ["Bed or Space Reduction", "Number of Closures"]))
    notices["start_date_raw"] = notices["section_text"].apply(
        lambda x: read_field(x, "Start Date"))
    notices["anticipated_end_raw"] = notices["section_text"].apply(
        lambda x: read_any_field(x, ["Anticipated End Date", "* Anticipated End Date"]))
    notices["pct_in_operation"] = notices["section_text"].apply(read_pct)
    notices["historical_avg_occupancy"] = notices["section_text"].apply(
        lambda x: read_field(x, "Historical Average Occupancy"))

    # columns made from the columns above
    notices["start_date"] = notices["start_date_raw"].apply(parse_date)
    notices["anticipated_end_date"] = notices["anticipated_end_raw"].apply(
        parse_date)
    notices["has_times"] = notices["reduction"].apply(has_times)

    # columns that need several columns of the same row (axis=1 gives one row at a time)
    notices["notice_id"] = notices.apply(
        lambda r: make_notice_id(r["town"], r["facility_name"], r["section_text"]), axis=1)
    notices["end_status"] = notices.apply(
        lambda r: end_status(r["last_seen"], r["anticipated_end_date"], final_snapshot), axis=1)

    return notices


def write_and_report(notices):
    """Write the table and print a few checks."""
    notices = notices[OUTPUT_COLUMNS]
    notices = notices.sort_values(["facility_name", "first_seen"])
    notices.to_csv(ED_NOTICES_CSV, index=False)

    print(f"ED notices written:     {len(notices)}")
    print(f"notice_id all unique:   {notices['notice_id'].is_unique}")
    print(f"unreadable start dates: {(notices['start_date'] == '').sum()}")
    print()
    print(notices["end_status"].value_counts().to_string())


def main():
    sections = load_sections()
    notices = collapse_to_notices(sections)

    snapshots = pd.read_csv(SNAPSHOTS_CSV, dtype=str)
    final_snapshot = snapshots["snapshot_date"].max()

    notices = add_columns(notices, final_snapshot)
    write_and_report(notices)


if __name__ == "__main__":
    main()
