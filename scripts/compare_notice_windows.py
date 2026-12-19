"""Compare the archived parser and revised ED states over the same elapsed time.

The old parser is a second opinion, never an answer key. Split at every endpoint
so duplicate sources, changes in segmentation and row order do not imply differences.
"""
from collections import defaultdict
import csv
from datetime import datetime, UTC

import pandas as pd

import read_notices as base
import report as log
import step_figures as fig

TABLES = base.ROOT / "results/notices"
OUTPUT = base.ROOT / "results/verification"
LEGACY = base.SOURCE.with_name("ed_windows.csv")


def utc(text):
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        return base.instant(value.date(), (value.hour, value.minute))
    return value.astimezone(UTC)


def load(path):
    first, last = map(base.instant, base.YEAR)
    by_ed = defaultdict(list)
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            if r["status"] == "reduced_capacity":
                continue
            state = {"reduced_virtual": "virtual"}.get(r["status"], r["status"])
            if state not in {"closed", "virtual"}:
                raise ValueError(state)
            start, end = max(utc(r["start"]), first), min(utc(r["end"]), last)
            if start < end:
                by_ed[r["ed_id"]].append((start, end, state, r.get("notice_ids") or r["notice_id"]))
    return by_ed


def state_at(windows, time):
    active = [(status, ids) for a, b, status, ids in windows if a <= time < b]
    if not active:
        return "open", ""
    return min(x[0] for x in active), "|".join(sorted({i for _, ids in active for i in ids.split("|")}))


def differences(old, new):
    for ed in sorted(set(old) | set(new)):
        original, revised = old.get(ed, []), new.get(ed, [])
        points = sorted({x for w in original + revised for x in w[:2]})
        for a, b in zip(points, points[1:]):
            before, old_ids = state_at(original, a)
            after, new_ids = state_at(revised, a)
            if before != after:
                yield [ed, base.display(a), base.display(b), (b-a).total_seconds()/3600,
                       before, after, old_ids, new_ids]


def show_counted():
    """Quick-look figures: what the revised reader counted in the study year."""
    counted = pd.read_csv(TABLES / "closures.csv")
    counted["status"] = counted["status"].replace("virtual", "virtual physician")
    counted["month"] = pd.to_datetime(counted["start"].str[:7])
    table = counted.pivot_table(index="month", columns="status", values="elapsed_hours",
                                aggfunc="sum", fill_value=0)
    fig.monthly("compare_notice_windows", "01_counted_hours_by_month", table,
                "ED-hours counted by the revised reader, by the month the closure started",
                "ED-hours")
    names = pd.read_csv(base.CURATED / "eds.csv").set_index("ed_id")["ed_name"]
    top = counted.groupby("ed_id")["elapsed_hours"].sum().nlargest(15)
    fig.bars("compare_notice_windows", "02_hours_by_ed", top.index.map(names), top,
             "The 15 EDs with the most counted hours", "Hours closed or with a virtual physician only")
    left = pd.read_csv(TABLES / "left_out.csv").groupby("reason")["notice_id"].nunique()
    left = left.sort_values(ascending=False)
    fig.bars("compare_notice_windows", "03_left_out_reasons", left.index.str.replace("_", " "), left,
             "Why notices, or parts of them, were left out",
             "Distinct notices (one notice can have several reasons)")


def show_differences(summary):
    """Quick-look figure: where the earlier and revised readers disagree."""
    hours = {f"{a} → {b}": sum(x[3] for x in rows) for (a, b), rows in summary.items()}
    hours = pd.Series(hours, dtype=float).sort_values(ascending=False)
    fig.bars("compare_notice_windows", "04_reader_differences", hours.index, hours,
             "Hours where the two readers disagree (earlier → revised)", "ED-hours")


def main():
    log.start("compare_notice_windows", "Compare the earlier notice reader with the revised one.")
    log.step("Drawing what the revised reader counted and left out")
    show_counted()
    log.step("Comparing the two readers hour by hour at every ED")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    summary = defaultdict(list)
    with (OUTPUT / "old_parser_differences.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["ed_id", "start", "end", "elapsed_hours", "legacy_state",
                         "revised_state", "legacy_sources", "revised_sources"])
        for row in differences(load(LEGACY), load(TABLES / "closures.csv")):
            writer.writerow(row)
            summary[tuple(row[4:6])].append(row)
    with (OUTPUT / "old_parser_summary.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["legacy_state", "revised_state", "EDs", "segments", "ED_hours", "effect"])
        for (a, b), rows in sorted(summary.items()):
            if "open" not in (a, b):
                effect = "Changes availability only when virtual coverage qualifies"
            elif "virtual" in (a, b):
                effect = "Changes availability only when an on-site physician is required"
            else:
                effect = "Changes availability under both eligibility rules"
            writer.writerow([a, b, len({r[0] for r in rows}), len(rows),
                             round(sum(r[3] for r in rows), 6), effect])
            print(f"           {a} -> {b}: {sum(r[3] for r in rows):,.0f} ED-hours "
                  f"at {len({r[0] for r in rows})} EDs")
    show_differences(summary)
    log.step(f"Wrote old_parser_differences.csv and old_parser_summary.csv to "
             f"{OUTPUT.relative_to(base.ROOT)}")


if __name__ == "__main__":
    main()
