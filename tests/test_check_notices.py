"""Check the comparison on development notices only. Never open the audit sheet."""
import csv
import sys

import pytest

import check_notices as check


@pytest.fixture(scope="module")
def development():
    with (check.ROOT / "tests/fixtures/development_notices.csv").open(newline="") as f:
        return {r["notice_id"]: r for r in csv.DictReader(f)}


def test_example_is_unclipped_and_preserves_pairs(development):
    rows = check.workbook_rows(check.ROOT / "tests/audit_example.xlsx")
    assert len(rows) == 1
    h2 = development["N97dfe5272f"]
    assert rows[0][3] == h2["section_text"]
    events, reasons = check.answer(rows[0])
    assert len(events) == 4 and not reasons
    assert check.compare_one(h2, (events, reasons))["match"]
    assert not check.compare_one(h2, (events[:-1], reasons))["match"]
    assert not check.compare_one(h2, (events, ["no_clear_hours"]))["match"]
    changed = [(*events[0][:2], "virtual"), *events[1:]]
    assert not check.compare_one(h2, (changed, reasons))["match"]


def test_original_notice_is_read_alone(development):
    original = development["N19e85828ac"]
    events = [(f"2026-01-{d} 16:00", f"2026-01-{d+1} 08:00", "closed") for d in [15, 22, 29]]
    events.append(("2026-02-05 16:00", "2026-02-27 08:00", "closed"))
    assert check.compare_one(original, (events, []))["match"]


def test_reasons_and_order(development):
    assert check.compare_one(development["N2e38703db4"], ([], ["no_clear_hours"]))["match"]
    row = [""] * 4 + ["2024-05-01 16:00 / 2024-05-02 08:00\n2024-04-30 16:00 / 2024-05-01 08:00",
                      "closed\nvirtual", "before_posting\nno_clear_hours\nbefore_posting"]
    events, reasons = check.answer(row)
    assert [event[2] for event in events] == ["virtual", "closed"]
    assert reasons == ["before_posting", "no_clear_hours"]


@pytest.mark.parametrize("mode", ["--prepare", "--compare"])
def test_blank_answers_stop_before_source_access(monkeypatch, mode):
    monkeypatch.setattr(sys, "argv", ["check_notices.py", mode])
    monkeypatch.setattr(check, "workbook_rows", lambda _: [[""]*7 for _ in range(20)])
    monkeypatch.setattr(check, "source_rows", lambda rows: pytest.fail("read source"))
    with pytest.raises(ValueError, match="Missing answer"):
        check.main()
