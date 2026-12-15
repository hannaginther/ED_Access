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

import report as r
import step_figures as fig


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


def parse_date(text):
    """Turn a written date into "YYYY-MM-DD", or "" if it can't be read.

    "June 2, 2025" -> "2025-06-02"
    "June 27 2024" -> "2024-06-27"   (no comma: 27 notices write it this way)
    "TBD"          -> ""
    "September 15 , 2025"       -> "2025-09-15"   (space before the comma)
    "February 23, 2026 (7 am)"  -> "2026-02-23"   (time added in brackets)
    "December 23, 2022: 7 a.m." -> "2022-12-23"   (time added after a colon)
    """
    # tidy the text first: drop an added time, fix the space before the comma
    text = text.split("(")[0]
    text = text.split(":")[0]
    text = text.replace(" ,", ",").strip()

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


def read_reduction(section):
    """The "Bed or Space Reduction" text, including any lines that continue it.

    Usually one line. Some notices continue on the next line(s), and those lines hold
    real closures, so every line up to the next label is kept (joined with a space):
        Bed or Space Reduction: ... 12 hours daily (closed from 2100 - 0900)
        July 11: ED will close at 1600h, reopening at 0900 on July 12
        Reason: ...
    A few notices leave the label's own line empty and start on the next line.
    """
    labels = ["Bed or Space Reduction", "Number of Closures"]
    lines = section.splitlines()
    for i, line in enumerate(lines):
        if not any(line.startswith(label + ":") for label in labels):
            continue
        parts = [line.split(":", 1)[1].strip()]
        for next_line in lines[i + 1:]:
            if NEXT_LABEL.match(next_line.strip()):          # "Reason:", "Start Date:" ...
                break
            parts.append(next_line.strip())
        return " ".join(part for part in parts if part)
    return ""


# the labels that end the reduction text
NEXT_LABEL = re.compile(r"^\*?\s*(Reason|Start Date|Anticipated End Date|Percentage of Beds|"
                        r"Historical Average Occupancy|Assumes|Program or Service)\b", re.I)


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
    """True if the reduction text gives any clock time ("1700", "8 am", "9:00pm", "17:00")."""
    text = reduction_text.lower()
    pattern_a = r"\d{4}"
    pattern_b = r"\d\s?(:\d\d)?\s?[ap]\.?m\.?\b"
    pattern_c = r"\b\d{1,2}:\d\d\b"

    if re.search(pattern_a, text) or re.search(pattern_b, text) or re.search(pattern_c, text):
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
    notices["reduction"] = notices["section_text"].apply(read_reduction)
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


END_STATUS_MEANING = {
    "on_time": f"last seen within {ON_TIME_TOLERANCE_DAYS} days of anticipated end",
    "early": f"last seen >{ON_TIME_TOLERANCE_DAYS} days before anticipated end",
    "extended": f"last seen >{ON_TIME_TOLERANCE_DAYS} days after anticipated end",
    "no_anticipated_end_date": "end date TBD, TBC or unreadable",
    "still_active": "on the latest snapshot",
}


def write_and_report(notices, n_sections, final_snapshot):
    """Write the table and print a summary."""
    notices = notices[OUTPUT_COLUMNS]
    notices = notices.sort_values(["facility_name", "first_seen"])
    if not notices["notice_id"].is_unique:
        raise ValueError("notice_id is not unique")
    notices.to_csv(ED_NOTICES_CSV, index=False)

    r.title("build_ed_notices", "one row per distinct Emergency Department notice")

    r.section("Inputs")
    r.line(NOTICES_CSV,
           note=f"{n_sections:,} ED sections, latest snapshot {final_snapshot}")

    r.section("Notices")
    r.line("ED sections", n_sections,
           "AHS repeats a notice on every page until removed")
    r.line("distinct ED notices", len(notices),
           "same town, facility and full text = same notice")
    r.line("facility names", notices["facility_name"].nunique(
    ), "as written; matched to EDs in build_eds")
    r.line("with clock times", int(notices["has_times"].sum()))
    r.line("unreadable start dates", int((notices["start_date"] == "").sum()))
    r.line("unreadable end dates", int(
        (notices["anticipated_end_date"] == "").sum()), "incl. TBD / TBC")

    r.section("How notices ended (last_seen vs anticipated end)")
    counts = notices["end_status"].value_counts()
    r.table(pd.DataFrame({
        "end_status": counts.index,
        "notices": counts.values,
        "meaning": counts.index.map(END_STATUS_MEANING),
    }), left=["end_status", "meaning"])

    r.head(ED_NOTICES_CSV, notices,
           ["notice_id", "facility_name", "first_seen", "last_seen", "n_snapshots",
            "start_date", "anticipated_end_date", "end_status"],
           left=["facility_name", "end_status"])


def show_steps(notices):
    """Quick-look figures: when notices first appeared, and how they ended."""
    month = pd.to_datetime(notices["first_seen"]).dt.to_period("M").dt.to_timestamp()
    counts = month.value_counts().sort_index().asfreq("MS", fill_value=0)
    fig.monthly("build_ed_notices", "01_new_notices_by_month", counts.to_frame("notices"),
                "New ED notices by the month they first appeared", "Distinct notices",
                shade=("2025-12-01", "2026-11-30"), shade_label="study year")
    ended = notices["end_status"].value_counts()
    fig.bars("build_ed_notices", "02_how_notices_ended", ended.index.str.replace("_", " "), ended,
             "When each notice left the page, against its anticipated end", "Distinct notices")


def main():
    r.start("build_ed_notices", "Keep the Emergency Department notices, one row per distinct notice.")
    r.step("Finding the Emergency Department part of every notice")
    sections = load_sections()
    r.step(f"Grouping {len(sections):,} repeated postings into distinct notices")
    notices = collapse_to_notices(sections)

    snapshots = pd.read_csv(SNAPSHOTS_CSV, dtype=str)
    final_snapshot = snapshots["snapshot_date"].max()

    r.step(f"Reading dates, reasons and end status for {len(notices):,} distinct notices")
    notices = add_columns(notices, final_snapshot)
    r.step("Drawing the quick-look figures")
    show_steps(notices)
    r.step("Writing ed_notices.csv")
    write_and_report(notices, len(sections), final_snapshot)


if __name__ == "__main__":
    main()
