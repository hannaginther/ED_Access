"""Tests for scripts/windows.py (Task T2).

Run from the project folder:  pytest
"""

import random
from datetime import datetime, timedelta

import pytest

import verify_windows as vw
import windows as w


def _t(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=w.ALBERTA)


def test_to_instant():
    t = w.to_instant("2024-06-03", "2100")
    assert t == _t(2024, 6, 3, 21)
    assert t.utcoffset() == timedelta(hours=-6)


def test_make_window_rejects_bad_order():
    a, b = _t(2024, 6, 3, 7), _t(2024, 6, 3, 19)
    with pytest.raises(ValueError):
        w.make_window(b, a)
    with pytest.raises(ValueError):
        w.make_window(a, a)


def test_duration_minutes_plain_day():
    assert w.duration_minutes((_t(2024, 6, 3, 21), _t(2024, 6, 4, 9))) == 720


def test_duration_minutes_across_spring_forward():
    assert w.duration_minutes((_t(2024, 3, 9, 21), _t(2024, 3, 10, 9))) == 660


def test_merge_windows_duplicates_and_overlap():
    one = (_t(2024, 6, 3, 7), _t(2024, 6, 3, 19))
    assert w.merge_windows([one, one, one]) == [one]

    mon_wed = (_t(2024, 6, 3, 7), _t(2024, 6, 5, 7))
    tue_thu = (_t(2024, 6, 4, 19), _t(2024, 6, 6, 7))
    assert w.merge_windows([tue_thu, mon_wed]) == [(_t(2024, 6, 3, 7), _t(2024, 6, 6, 7))]


def test_merge_windows_keeps_gaps():
    a = (_t(2024, 6, 3, 7), _t(2024, 6, 3, 19))
    b = (_t(2024, 6, 4, 7), _t(2024, 6, 4, 19))
    assert w.merge_windows([a, b]) == [a, b]


def test_expand_daily_rule_three_nights():
    result = w.expand_daily_rule("2024-06-03", "2024-06-05", "2100", "0900")
    assert len(result) == 3
    assert result[-1][1] == _t(2024, 6, 6, 9)


def _fixture_rows(fixture_id):
    rows = vw.read_csv_rows(vw.INPUTS_CSV)
    return vw.group_by_fixture(rows)[fixture_id]


def test_property_merged_windows_do_not_overlap():
    merged = w.build_windows_for_fixture(_fixture_rows("W4"))
    for (s1, e1), (s2, e2) in zip(merged, merged[1:]):
        if w.MERGE_TOUCHING:
            assert e1 < s2
        else:
            assert e1 <= s2


def test_relation_input_order_does_not_matter():
    rows = _fixture_rows("W4")
    shuffled = rows[:]
    random.seed(0)
    random.shuffle(shuffled)
    assert w.build_windows_for_fixture(shuffled) == w.build_windows_for_fixture(rows)


def test_fixtures_match_expected():
    expected_windows = vw.read_csv_rows(vw.EXPECTED_WINDOWS_CSV)
    expected_totals = vw.read_csv_rows(vw.EXPECTED_TOTALS_CSV)
    if not expected_windows or not expected_totals:
        pytest.skip("Expected results not filled in yet.")

    actual = []
    for fixture_id, rows in vw.group_by_fixture(vw.read_csv_rows(vw.INPUTS_CSV)).items():
        actual.extend(vw.actual_rows_for_fixture(fixture_id, w.build_windows_for_fixture(rows)))

    mismatches = [r for r in vw.compare(expected_windows, actual, expected_totals) if not r["match"]]
    assert not mismatches, "\n".join(
        f"{r['fixture_id']} {r['field']}: expected {r['expected']!r}, actual {r['actual']!r}"
        for r in mismatches
    )
