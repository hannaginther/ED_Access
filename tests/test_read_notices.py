"""Only the six hand cases, Section 3 examples and variations on their rules."""
import csv
from datetime import date
import re

import pytest

import read_notices as b


@pytest.fixture(scope="module")
def cases():
    with b.DEV.open(newline="") as f:
        rows = {r["notice_id"]: r for r in csv.DictReader(f)}
    holdout = set(re.findall(r"N[0-9a-f]{10}", (b.ROOT / "docs/predeclared.md").read_text()))
    assert len(holdout) == 20 and holdout.isdisjoint(rows)
    return rows


@pytest.mark.parametrize("written, expected", [
    ("1600", (16, 0)), ("0800", (8, 0)), ("8 pm", (20, 0)), ("8 am", (8, 0)),
    ("12 pm", (12, 0)), ("12 am", (0, 0)), ("8 a.m.", (8, 0)), ("8:30pm", (20, 30)),
    ("21:00", (21, 0)), ("1700h", (17, 0)), ("2400", (24, 0)), ("noon", (12, 0)),
    ("1130pm", (23, 30)), ("0700 am", (7, 0)), ("2500", None),
])
def test_read_clock(written, expected):
    assert b.read_clock(written) == expected


@pytest.mark.parametrize("key,reason", [
    ("N2e38703db4", "no_clear_hours"), ("Ne00224a6f2", "conflicting"),
    ("N19d1e18977", "fewer_spaces"), ("N6b3ac5ac13", "not_continuous"),
])
def test_exclusions(cases, key, reason):
    windows, left = b.read_rows([cases[key]])
    assert not windows and [e["reason"] for e in left] == [reason]


def test_four_separate_nights(cases):
    windows, left = b.read_rows([cases["N97dfe5272f"]])
    assert not left
    assert [(b.display(w.start)[:16], w.hours) for w in windows] == [
        ("2024-04-30T16:00", 16), ("2024-05-01T16:00", 16),
        ("2024-05-06T16:00", 16), ("2024-05-08T16:00", 16)]


def test_repeating_only_after_posting(cases):
    w, left = b.read_rows([cases["N946efd7b37"]])
    assert len(w) == 27 and len(left) == 40
    assert {r["reason"] for r in left} == {"before_posting"}
    assert b.display(w[0].start)[:16] == "2023-08-01T19:00"
    assert b.display(w[-1].end)[:16] == "2023-08-28T07:00"


def test_weekend_subsumes_nights(cases):
    w, left = b.read_rows([cases["N3593bd2985"]])
    assert not left
    assert [x.hours for x in w[:4]] == [16, 16, 16, 64]
    assert b.display(w[3].end)[:16] == "2024-01-08T08:00"


def test_open_schedule(cases):
    w, left = b.read_rows([cases["Na92fcf675d"]])
    assert not left
    assert [x.hours for x in w[:5]] == [12, 12, 12, 11, 12]
    assert b.display(w[0].start)[:16] == "2025-09-08T20:00"
    assert all(x.method == "outside_open_hours" for x in w)


def test_times_outside_reduction(cases):
    n = cases["Na87b7cff2c"]
    w, left = b.read_rows([n])
    assert not left and len(w) == 1 and w[0].hours == 7
    other = dict(n, start_date_raw="February 23, 2026", anticipated_end_raw="February 23, 2026",
                 reason="Due to clinical personnel shortage (12 am - 7 am)")
    assert b.read_rows([other])[0][0].hours == 7


def test_reference_and_readable_blocks(cases):
    w, left = b.read_rows([cases["Nfd328d77a6"]])
    assert len(w) == 16 and all(x.status == "virtual" for x in w)
    assert [r["reason"] for r in left] == ["refers_elsewhere"]


def test_revised_february(cases):
    a, z = cases["N19e85828ac"], cases["N89f4c65c0e"]
    assert b.read_rows([a])[0][-1].hours == 520
    w, left = b.read_rows([z, a])
    assert len(w) == 7 and sum(x.hours for x in w[-4:]) == 64
    assert [(e["reason"], e["replacing_notice_id"]) for e in left] == [("replaced", z["notice_id"])]
    # Shared page date prevents replacement.
    w, left = b.read_rows([dict(a, last_seen=z["first_seen"]), z])
    assert not left and sum(x.hours for x in w) == 568


def test_revised_october_and_clock(cases):
    rows = [cases[k] for k in ("Nd6f2226d9f", "Ndfa710f557", "Na16bc5a571", "N06a7705609")]
    period = date(2026, 10, 2), date(2026, 11, 3)
    old = b.read_rows(rows[1:2], period)[0]
    assert [w.hours for w in old] == [39, 15, 15, 15, 48]
    w, left = b.read_rows(rows, period)
    assert [x.hours for x in w] == [39, 15, 15, 15, 3]
    assert sum(x.hours for x in w) == 87
    assert {e["reason"] for e in left} == {"replaced"}
    assert (b.instant(date(2026, 3, 9))-b.instant(date(2026, 3, 8))).total_seconds() == 23*3600


def sample(cases, wording, **kw):
    n = dict(cases["Ndfa710f557"], reduction=wording, section_text=wording, reason="")
    n.update(kw)
    return n


@pytest.mark.parametrize("clock", ["8 pm", "2000", "20:00"])
@pytest.mark.parametrize("reverse", [True, False])
def test_equivalent_text(cases, clock, reverse):
    blocks = [f"October {d} ({clock}) - October {d+1} (8 am)" for d in (8, 15)]
    n = sample(cases, "No physician. Virtual coverage may be available. " +
               ", ".join(blocks[::-1] if reverse else blocks))
    w, left = b.read_rows([n, cases["N97dfe5272f"]])
    assert not left
    assert [(x.status, x.hours, x.start.day) for x in w if x.ed_id == "ED032"] == [
        ("closed", 12, 9), ("closed", 12, 16)]


def test_partial_and_unknown(cases):
    w, left = b.read_rows([sample(cases, "Closed October 8 (5 pm) - October 9 (8 am), October 11 overnight")])
    assert len(w) == 1 and w[0].hours == 15 and left[0]["reason"] == "no_clear_hours"
    assert "October 11" in left[0]["fragment"]
    w, left = b.read_rows([sample(cases, "Closed October 8 (25:00 - 8 am)")])
    assert not w and left[0]["reason"] == "unclear_typo"


def test_concurrent_closure_takes_precedence(cases):
    a = sample(cases, "VEP coverage has been scheduled. October 8 (8 am - 8 pm)")
    z = sample(cases, "Closed October 8 (10 am - 12 pm)", notice_id="other")
    w, left = b.read_rows([a, z])
    assert not left
    assert [(x.status, x.hours) for x in w] == [("virtual", 2), ("closed", 2), ("virtual", 8)]


def test_tbd_and_weekday_range(cases):
    n = sample(cases, "Closed each night Monday to Thursday from 8:00pm to 8:00am",
               start_date_raw="October 5, 2026", anticipated_end_raw="TBD", last_seen="2026-10-12")
    w, left = b.read_rows([n])
    assert not left and [x.hours for x in w] == [12]*4


def test_clip_and_missing_year(cases):
    n = sample(cases, "Closed November 30 (8 pm) - December 1 (8 am)", first_seen="2025-11-27")
    w, left = b.read_rows([n], b.YEAR)
    assert not left and w[0].hours == 8 and w[0].start == b.instant(b.YEAR[0])
    assert b.day_value("January 1", date(2025, 12, 30)) == date(2026, 1, 1)


def test_accounting_and_order(cases):
    windows, left = b.read_rows(cases.values())
    assert {i for w in windows for i in w.notice_id.split("|")} | {e["notice_id"] for e in left} == cases.keys()
    assert all(w.end > w.start for w in windows)
    assert all(a.ed_id != z.ed_id or a.end <= z.start for a, z in zip(windows, windows[1:]))
    assert all(e["source_text"] and e["reason"] for e in left)
    assert b.read_rows(reversed(list(cases.values()))) == (windows, left)


def test_incomplete_sheet_blocks_study(monkeypatch, tmp_path):
    monkeypatch.setattr(b, "ROOT", tmp_path)
    monkeypatch.setattr(b, "SOURCE", tmp_path / "must_not_open")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/audit_answers.csv").write_text("notice_text,closures,labels,left_out_reasons\n" + "test,,,\n"*20)
    with pytest.raises(SystemExit, match="Finish all 20"):
        list(b.study_rows())


@pytest.mark.parametrize("description,expected", [
    ("Internal medicine only", "not_ed"),
    ("No physician. VEP may be available", "closed"),
    ("Diversion", "closed"),
    ("Diversion with VEP scheduled", "conflicting"),
    ("ED closed with virtual coverage confirmed", "conflicting"),
    ("No physician onsite. VEP available", "virtual"),
])
def test_service_labels(cases, description, expected):
    n = sample(cases, description + ". May 8 (8 am - 5 pm)")
    windows, left = b.read_rows([n])
    assert ([w.status for w in windows] + [r["reason"] for r in left]) == [expected]


def test_correction_preserves_original(cases):
    n = sample(cases, "Closed Octoberr 8 (8 am - 5 pm)")
    fixed = b.corrected(n, [dict(original_text="Octoberr", corrected_text="October")])
    windows, left = b.read_notice(fixed, "ED032")
    assert not left and windows[0].hours == 9 and windows[0].source_text == n["section_text"]


def test_no_silent_losses(cases):
    w, left = b.read_rows([sample(cases, "Closed October 8 (8 am - 5 pm), 21:00, October 10")])
    assert len(w) == 1 and {e["fragment"] for e in left} == {"21:00", "October 10"}


@pytest.mark.parametrize("fault", ["ignore_replacement", "possible_is_virtual", "merge_nights",
                                  "invent_whole_days", "drop_unclear"])
def test_plant_fault(cases, monkeypatch, fault):
    """Inject each error into the reader and require the corresponding hand test to fail."""
    if fault == "ignore_replacement":
        monkeypatch.setattr(b, "resolve", lambda windows, rows: (b.combine(windows), []))
        check = lambda: test_revised_february(cases)
    elif fault == "possible_is_virtual":
        classify = b.classify
        monkeypatch.setattr(b, "classify", lambda text: "virtual" if "may be" in text else classify(text))
        check = lambda: test_equivalent_text(cases, "8 pm", False)
    elif fault == "merge_nights":
        monkeypatch.setattr(b, "combine", lambda windows: [b.replace(windows[0], end=windows[-1].end)])
        check = lambda: test_four_separate_nights(cases)
    elif fault == "invent_whole_days":
        monkeypatch.setattr(b, "parse_shapes", lambda text, posted, first, stop, omit:
                            [(b.instant(first), b.instant(stop), "invented")])
        check = lambda: test_exclusions(cases, "N2e38703db4", "no_clear_hours")
    else:
        monkeypatch.setattr(b.Exclusions, "__call__", lambda *args, **kwargs: None)
        check = lambda: test_exclusions(cases, "N2e38703db4", "no_clear_hours")
    with pytest.raises(AssertionError):
        check()
