"""Tests for scripts/build_windows.py.

Every input below is real text from data/interim/ahs/notices.csv.
Work out each expected answer BY HAND from the text before you write or run
the code. Do not change an expected value to match the code without
writing down why.

How to turn a scaffold into a test:
  1. Delete the pytest.skip line.
  2. Replace the "..." in the assert with your hand-worked answer.

Run from the project folder:  pytest tests/test_build_windows.py -v
"""

from datetime import date

import pytest

import build_windows as bw
import windows as w


# Example of a finished test (delete this note once you have your own):
#     def test_example():
#         assert bw.clock_to_hhmm("1600") == "1600"


# --- clock_to_hhmm -----------------------------------------------------------

@pytest.mark.parametrize("clock_text, expected", [
    ("1600", ...),
    ("7 am", ...),
    ("8 pm", ...),
    ("12 am", ...),
    ("12 pm", ...),
    ("9:00pm", ...),
    ("8 a.m.", ...),
])
def test_clock_to_hhmm(clock_text, expected):
    pytest.skip("fill in the expected values")
    assert bw.clock_to_hhmm(clock_text) == expected


# --- ed_blocks and read_field ------------------------------------------------

# Two services in one notice; only the second is an ED block.
TWO_SERVICES = """Program or Service: Acute Care
Bed or Space Reduction: Temporary closure of 4 acute care beds
Reason: Due to clinical personnel shortage
Start Date: March 11, 2025
Anticipated End Date: December 31, 2025
Program or Service: Emergency Department
Bed or Space Reduction: Emergency department closed June 2 (1700) to June 6 (1700)
Reason: Due to clinical personnel shortage
Start Date: June 2, 2025
Anticipated End Date: June 6, 2025"""

# Not an ED, even though it starts with "Emerg".
SURGERY_EMERGENT = """Program or Service: Surgery - Emergent/Unscheduled
Bed or Space Reduction: No surgery
Start Date: January 14, 2022"""


def test_ed_blocks_keeps_only_ed():
    pytest.skip("work out how many blocks should come back")
    assert len(bw.ed_blocks(TWO_SERVICES)) == ...
    assert len(bw.ed_blocks(SURGERY_EMERGENT)) == ...


def test_read_field():
    pytest.skip("fill in the expected values")
    block = bw.ed_blocks(TWO_SERVICES)[0]
    assert bw.read_field(block, "Start Date") == ...
    assert bw.read_field(block, "Historical Average Occupancy") == ...   # line not there


# --- find_windows ------------------------------------------------------------

def as_text(found):
    """(window_text, start, end) list -> [(start_iso, end_iso), ...] for easy comparing."""
    return [w.window_to_text((start, end)) for _, start, end in found]


def test_one_pair_with_to():
    pytest.skip("work out start_iso and end_iso by hand")
    text = "Emergency department closed June 2 (1700) to June 6 (1700)"
    found = bw.find_windows(text, date(2025, 6, 2))
    assert as_text(found) == [(..., ...)]


def test_long_dash_and_am_pm():
    pytest.skip("work out start_iso and end_iso by hand")
    # The dash here is "–", not "-".
    text = "Emergency department closed, nursing staff remain on site August 27 (8 am) – August 28 (8 am)"
    found = bw.find_windows(text, date(2025, 8, 27))
    assert as_text(found) == [(..., ...)]


def test_pair_and_same_day_in_one_line():
    pytest.skip("work out both windows by hand")
    text = "Emergency department closed temporarily March 4 (0800) - March 5 (0800), March 6 (0800 - 1900)"
    # Milk River, snapshot 2024-03-05. Start Date: March 4, 2024.
    found = bw.find_windows(text, date(2024, 3, 4))
    assert as_text(found) == [(..., ...), (..., ...)]


def test_crosses_new_year():
    pytest.skip("work out start_iso and end_iso by hand")
    # Swan Hills, snapshot 2023-12-22. Start Date: December 29, 2023.
    # "(0700 - 1900)" at the end has no date in front: it should NOT become a window.
    text = ("3 out of 3 ED care spaces will be closed: December 29 (1900) to January 5 (0700). "
            "The ED will remain functional over the day shift (0700 - 1900).")
    found = bw.find_windows(text, date(2023, 12, 29))
    assert as_text(found) == [(..., ...)]


def test_daily_rule_is_not_read_yet():
    pytest.skip("decide what should come back")
    text = "Emergency Department closed from 2100-0900 daily"
    assert bw.find_windows(text, date(2023, 1, 1)) == ...
