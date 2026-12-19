"""Regression tests for the second iteration. Never change the first check."""
import csv
from datetime import date
import pytest

import read_notices as base
import read_notices_revised as revised


def record(text, start="2026-04-26", end="2026-04-27", seen="2026-04-21", key="example"):
    return dict(notice_id=key, town="Synthetic", facility_name="Big Country Hospital",
                first_seen=seen, last_seen=seen, start_date_raw=start, anticipated_end_raw=end,
                reduction=text, reason="", section_text=text)


@pytest.mark.parametrize("text,status", [
    ("Emergency department closed.", "closed"),
    ("No on-site physician coverage", "closed"),
    ("Emergency department on diversion", "closed"),
    ("No onsite emergency physician. VEP available.", "virtual"),
    ("No physician available on site. Nursing staff supported by virtual emergency physician.", "virtual"),
])
def test_assumed_midnights(text, status):
    w, left = revised.read_notice(record(text, "2026-03-07", "2026-03-09"), "ED1")
    assert not left and len(w) == 1
    assert w[0].method == "assumed_midnights" and w[0].status == status
    assert base.display(w[0].start).startswith("2026-03-07T00:00")
    assert base.display(w[0].end).startswith("2026-03-09T00:00")
    assert w[0].hours == 47


@pytest.mark.parametrize("text", [
    "Closed overnight", "Closed some days", "Closed on weekends", "Closed intermittently",
    "Closed evenings", "Partial shift closure", "Closed from 6 to 9", "Closed for 4 hours",
    "Closed April 26 overnight", "Closed with VEP scheduled", "Internal medicine closed",
    "No physician on site during selected shifts", "Care spaces reduced", "Closed on diversion with VEP available",
    "Closed except for daytime service", "No physician for some disruption times",
])
def test_midnight_assumption_does_not_fill_unclear_schedule(text):
    w, left = revised.read_notice(record(text), "ED1")
    assert not w and left


@pytest.mark.parametrize("end", ["2026-04-26", "2026-04-25", "TBD", "", "April 27, 2026 (7 am)"])
def test_both_plain_dates_required(end):
    w, left = revised.read_notice(record("Closed", end=end), "ED1")
    assert not w and left


def test_both_clock_blocks_and_no_unstated_bridge():
    row = record("Emergency department closed 6pm-8pm. Nursing staff to remain on site. "
                 "Emergency department closes regularly 8pm-9am.")
    w, left = revised.read_notice(row, "ED1")
    assert not left and len(w) == 1 and w[0].hours == 15
    assert base.display(w[0].start)[:16] == "2026-04-26T18:00"
    assert base.display(w[0].end)[:16] == "2026-04-27T09:00"
    assert w[0].method == "adjacent_clocks"
    w, left = revised.read_notice(record("Closed 6pm-8pm. Closed 9pm-9am."), "ED1")
    assert left and all(x.method != "adjacent_clocks" for x in w)


def test_blank_name_only_uses_curated_ids():
    index = base.index_eds()
    assert revised.facility(dict(facility_name=" \xa0 ", notice_id="Ndd638544bc"), index) == "ED032"
    assert revised.facility(dict(facility_name=" ", notice_id="unknown"), index) is None
    assert revised.facility(dict(facility_name="Unknown", notice_id="Ndd638544bc"), index) is None


def daily(start, end, posted, key, hours="9 pm - 9 am"):
    return record("ED closed daily " + hours, start, end, posted, key)


def test_same_pattern_extends_and_is_order_independent():
    old = daily("2026-01-01", "2026-01-04", "2026-01-01", "first")
    new = daily("2026-01-01", "2026-01-09", "2026-01-06", "next", "2100 - 0900")
    links = []
    w, left = revised.read_rows([new, old], links=links)
    assert [x.start.astimezone(base.LOCAL).day for x in w] == list(range(1, 9))
    assert [x.method for x in w].count("documented_extension") == 2
    assert len(links) == 1 and links[0]["intervals"] == 2
    assert links[0]["previous_id"] == "first" and links[0]["extension_id"] == "next"
    assert revised.read_rows([old, new]) == (w, left)
    assert all(x.hours == 12 for x in w)
    # A single record cannot supply its own predecessor.
    alone, omitted = revised.read_rows([new])
    assert len(alone) == 3 and len(omitted) == 5


def test_supporting_history_outside_study_and_carry_in():
    old = daily("2025-09-01", "2025-11-27", "2025-09-01", "prior")
    new = daily("2025-09-01", "2025-12-05", "2025-12-03", "extended")
    w, _ = revised.read_rows([new], base.YEAR, history=[old])
    assert [x.hours for x in w] == [9, 12, 12, 12, 12]
    assert all(x.notice_id == "extended" for x in w)
    assert w[0].start == base.instant(base.YEAR[0])


@pytest.mark.parametrize("change", [
    dict(facility_name="Two Hills Health Centre"),
    dict(start_date_raw="2026-01-02"),
    dict(reduction="ED closed daily 8 pm - 9 am"),
    dict(reduction="No physician, VEP available daily 9 pm - 9 am"),
    dict(last_seen="2026-01-06"),
    dict(anticipated_end_raw="TBD"),
    dict(anticipated_end_raw="2026-01-10"),
])
def test_no_unwarranted_backdating(change):
    old = daily("2026-01-01", "2026-01-04", "2026-01-01", "prior")
    new = daily("2026-01-01", "2026-01-09", "2026-01-06", "next")
    links = []
    w, _ = revised.read_rows([new], history=[dict(old, **change)], links=links)
    assert len(w) == 3 and not links


def test_intervening_different_version_breaks_continuity():
    old = daily("2026-01-01", "2026-01-04", "2026-01-01", "first")
    middle = daily("2026-01-01", "2026-01-05", "2026-01-03", "middle", "2000 - 0900")
    new = daily("2026-01-01", "2026-01-09", "2026-01-06", "last")
    w, _ = revised.read_rows([new], history=[old, middle])
    assert len(w) == 3


def test_explicit_intervals_override_midnight_inference():
    row = record("ED closed", start="April 26, 2026 (8 pm)", end="April 27, 2026 (7 am)")
    w, left = revised.read_rows([row])
    assert not left and w[0].hours == 11 and w[0].method == "date_lines"


def test_existing_hand_cases_and_replacements():
    with base.DEV.open(newline="") as f:
        rows = list(csv.DictReader(f))
    original = [r for r in rows if r["notice_id"] != "N2e38703db4"]
    assert revised.read_rows(original) == base.read_rows(original)
    w, left = revised.read_rows([r for r in rows if r["notice_id"] == "N2e38703db4"])
    assert not left and len(w) == 1 and w[0].hours == 24


def test_real_revision_evidence_in_isolation_and_in_context():
    # Follow-up diagnostic only. The twenty-notice comparison uses no history.
    ids = {"N9a8c3c2e72", "N6afd5edfb8", "N2d0123003f", "Nbf7a5dbba6"}
    with base.SOURCE.open(newline="") as f:
        rows = {r["notice_id"]:r for r in csv.DictReader(f) if r["notice_id"] in ids}
    links = []
    w, _ = revised.read_rows(rows.values(), (base.YEAR[0], date(2026, 3, 22)), links=links)
    assert {r["previous_id"] for r in links} == ids - {"Nbf7a5dbba6"}
    assert w[0].start == base.instant(base.YEAR[0]) and w[0].hours == 9
    starts = [x.start.astimezone(base.LOCAL).date() for x in w[1:]]
    assert starts == [base.YEAR[0] + i*base.DAY for i in range((date(2026, 3, 22)-base.YEAR[0]).days)]


def test_equivalent_spellings_reordering_and_unrelated_notice():
    first = record("Closed April 26 (8 pm) - April 27 (8 am), April 28 (2000) - April 29 (8 am)")
    other = dict(record("ED closed", key="other"), facility_name="Two Hills Health Centre")
    expected, _ = revised.read_rows([first])
    assert len(expected) == 2
    for clock in ("8 pm", "20:00", "2000"):
        text = f"Closed April 28 ({clock}) - April 29 (8 am), April 26 ({clock}) - April 27 (8 am)"
        observed, left = revised.read_rows([other, record(text)])
        relevant = [x for x in observed if x.ed_id == expected[0].ed_id]
        assert not left and all(x.source_text == text for x in relevant)
        assert relevant == [base.replace(x, source_text=text) for x in expected]


def test_study_invariants():
    rows = list(base.study_rows())
    w, left = revised.read_rows(rows, base.YEAR, history=revised.prior_versions(rows))
    low, high = map(base.instant, base.YEAR)
    assert all(low <= x.start < x.end <= high for x in w)
    assert all(a.ed_id != b.ed_id or a.end <= b.start for a, b in zip(w, w[1:]))
    assert all(x.source_text and x.method and x.status in ("closed", "virtual") for x in w)
    assert all(r["reason"] and r["source_text"] for r in left)
    assert {i for x in w for i in x.notice_id.split("|")} | {x["notice_id"] for x in left} == {
        x["notice_id"] for x in rows}


@pytest.mark.parametrize("fault", ["replacements", "possible_virtual", "merge_separate",
                                  "invent_days", "drop_unclear"])
def test_revised_fault_detection(fault, monkeypatch):
    # Whole-day inference is now permitted for explicit continuous dates only.
    # Inject that error into an overnight-only notice, which must still be excluded.
    def exercise(rows):
        windows, left = revised.read_rows(rows)
        return [(w.status, w.hours) for w in windows], sorted({r["reason"] for r in left})

    if fault == "replacements":
        rows = [record("Closed April 26 (8 am - 5 pm)"),
                record("Closed April 26 (8 am - 2 pm)", seen="2026-04-22", key="update")]
        expected = ([("closed", 6)], ["replaced"])
        mutate = (base, "resolve", lambda windows, records: (base.combine(windows), []))
    elif fault == "possible_virtual":
        rows = [record("No physician. Virtual coverage may be available. April 26 (8 am - 5 pm)")]
        expected = ([("closed", 9)], [])
        mutate = (base, "classify", lambda text: "virtual")
    elif fault == "merge_separate":
        rows = [record("Closed April 26 (8 am - 11 am), April 26 (2 pm - 5 pm)")]
        expected = ([("closed", 3), ("closed", 3)], [])
        mutate = (base, "combine", lambda windows: [base.replace(windows[0], end=windows[-1].end)])
    else:
        rows = [record("Closed overnight")]
        expected = ([], ["no_clear_hours"])
        if fault == "invent_days":
            mutate = (revised, "LIMITED", base.re.compile(r"(?!)"))
        else:
            mutate = (revised, "read_notice", lambda row, ed: ([], []))
    assert exercise(rows) == expected
    monkeypatch.setattr(*mutate)
    assert exercise(rows) != expected


def test_daily_before_and_after_hours_are_equivalent():
    a = daily("2026-01-01", "2026-01-04", "2026-01-01", "first")
    b = daily("2026-01-01", "2026-01-09", "2026-01-06", "second")
    text = "Emergency department closed from 2100-0900 daily"
    after = dict(b, reduction=text, section_text=text)
    expected, _ = revised.read_rows([a, b])
    actual, _ = revised.read_rows([a, after])
    assert len(actual) == 8
    assert [(x.start, x.end, x.method) for x in actual] == [(x.start, x.end, x.method) for x in expected]
    assert actual[-1].source_text == text


def test_regular_hours_cannot_supply_closure_times():
    baseline = "Regular operating hours are Monday - Thursday 0900 - 1700 and Friday 0900 - 1200."
    row = record("Emergency department closed. " + baseline, end="2026-05-10")
    w, left = revised.read_rows([row])
    assert not w and [r["reason"] for r in left] == ["no_clear_hours"]
    w, left = revised.read_rows([record("Closed April 26 (6 pm - 8 pm). " + baseline)])
    assert len(w) == 1 and w[0].hours == 2 and left[0]["reason"] == "no_clear_hours"


def test_old_comparison_ignores_segmentation_and_uses_elapsed_time():
    from compare_notice_windows import differences, utc
    a, b, c = map(utc, ("2026-03-07 20:00", "2026-03-08 00:00", "2026-03-08 08:00"))
    old = {"ED": [(a, c, "closed", "old")]}
    new = {"ED": [(a, b, "closed", "first"), (b, c, "closed", "second")]}
    assert not list(differences(old, new))
    new["ED"][1] = (b, c, "virtual", "second")
    delta, = differences(old, new)
    assert delta[3:] == [7, "closed", "virtual", "old", "second"]
