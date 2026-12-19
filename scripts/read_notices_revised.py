"""Second iteration, after the independent check. Preserve the original reader.

Run python scripts/read_notices_revised.py --study for the revised study tables.
Use verify_revised.py to repeat the isolated check without any revision history.
"""
import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime
import re

import read_notices as base

# The new midnight convention requires a plain pair of dates and an unqualified
# continuous service statement. No conversion of a partly understood schedule.
LIMITED = re.compile(
    r"\b(?:overnights?|nights?|mornings?|evenings?|afternoons?|daily|nightly|"
    r"weekends?|weekdays?|shifts?|parts?|partial(?:ly)?|intermittent(?:ly)?|"
    r"periodic(?:ally)?|regular(?:ly)?|some|selected|certain|various|except|"
    r"alternating|occasional(?:ly)?|intervals?|hours?|times?|only|between|"
    r"until|noon|midnight|tbd|as needed|as available|on occasion)\b|[0-9]", re.I)
UNAVAILABLE = re.compile(
    r"\b(?:closed|closure|on diversion|diverted|(?:no|without|lack of) "
    r"(?:an? )?(?:on[ -]?site )?(?:(?:emergency(?: department)?|er|ed) )?"
    r"(?:physician|doctor))\b", re.I)
RECURRENCE = {"repeating", "outside_open_hours"}
USUAL_HOURS = re.compile(r"\b(?:regular|normal|usual) (?:operating hours|hours of operation)\b", re.I)
DAILY_AFTER = re.compile(
    rf"\b(closed|closes)\s+(?:from\s+)?({base.CLOCK}\s*(?:-|–|—|to)\s*{base.CLOCK})"
    r"\s+(daily|nightly)\b", re.I)


def schedule_wording(row):
    """Give the frozen parser equivalent prefix wording, keeping the original source."""
    return dict(row, **{key: DAILY_AFTER.sub(r"closed \3 \2", row[key])
                        for key in ("reduction", "reason")})


def bounds(row):
    """Require explicit calendar bounds. Never infer midnight from TBD or timed lines."""
    posted = date.fromisoformat(row["first_seen"])
    values = []
    for field in ("start_date_raw", "anticipated_end_raw"):
        text = row[field].strip()
        if not re.fullmatch(base.DATE, text, re.I):
            return None
        values.append(base.day_value(text, posted))
    if all(values) and values[0] < values[1]:
        return tuple(values)
    return None


def adjacent_clocks(text, first, stop):
    """Link consecutive clock-only blocks if the overnight transition fixes the dates."""
    if stop != first + base.DAY:
        return None
    tokens = base.tokens(text, first)
    if len(tokens) < 4 or len(tokens) % 2 or any(t.kind != "T" or not t.value for t in tokens):
        return None
    day = first
    previous_end = None
    begin = None
    for i in range(0, len(tokens), 2):
        start, end = tokens[i:i+2]
        prefix = text[tokens[i-1].end if i else 0:start.start]
        if not re.search(r"\b(?:closed|closes|closure)\b", prefix, re.I):
            return None
        if re.search(r"\b(?:open|reopen|except|intermittent|may|could)\b", prefix, re.I):
            return None
        if not re.fullmatch(r"\s*(?:-|–|—|to|until)\s*", text[start.end:end.start], re.I):
            return None
        if start.value == end.value or (previous_end and start.value != previous_end):
            return None
        try:
            a = base.instant(day, start.value)
            if end.value < start.value:
                day += base.DAY
            b = base.instant(day, end.value)
        except ValueError:
            return None
        if b <= a:
            return None
        if begin is None:
            begin = a
        previous_end = end.value
    return (begin, b) if day == stop else None


def read_notice(row, ed):
    row = schedule_wording(row)
    if any(USUAL_HOURS.search(row[field]) for field in ("reduction", "reason")):
        # Usual hours alone cannot tell us when a disruption occurred. Retain
        # any separately stated interruption preceding the baseline schedule.
        prefix = dict(row, **{key: USUAL_HOURS.split(row[key], maxsplit=1)[0]
                              for key in ("reduction", "reason")})
        windows, left = base.read_notice(prefix, ed)
        if not left:
            omitted = base.Exclusions(row)
            omitted("no_clear_hours", "Regular hours do not specify a disruption interval")
            left = omitted.items
        return windows, left
    windows, left = base.read_notice(row, ed)
    dates = bounds(row)
    if not ed or not dates or {r["reason"] for r in left} != {"no_clear_hours"}:
        return windows, left
    body = row["reduction"] + "\n" + row["reason"]
    status = base.classify(body.lower())
    first, stop = dates
    if status not in ("closed", "virtual"):
        return windows, left
    adjacent = adjacent_clocks(body, first, stop)
    if adjacent and status == "closed":
        a, b = adjacent
        method = "adjacent_clocks"
    elif (not windows and not LIMITED.search(body) and not base.tokens(body, first)
          and (UNAVAILABLE.search(row["reduction"]) or status == "virtual")):
        a, b = base.instant(first), base.instant(stop)
        method = "assumed_midnights"
    else:
        return windows, left
    return [base.Window(ed, status, a, b, method, row["notice_id"], row["first_seen"],
                        row["last_seen"], row["section_text"])], []


def facility(row, index):
    # Excel and the HTML archive can encode blank names as nonbreaking spaces.
    return index.get(row["facility_name"].strip() or row["notice_id"])


@dataclass(frozen=True)
class Schedule:
    ed: str
    start: date
    end: date
    status: str
    pattern: tuple
    method: str
    row: dict


def schedule(row, ed):
    """Compare local weekly times, independent of punctuation and clock notation."""
    row = schedule_wording(row)
    dates = bounds(row)
    if not ed or not dates:
        return None
    body = row["reduction"] + "\n" + row["reason"]
    status = base.classify(body.lower())
    if status not in ("closed", "virtual") or USUAL_HOURS.search(body):
        return None
    # Use a common Monday-to-Monday reference fortnight without clock changes.
    # Dates, exceptions and mixed rules cannot establish an identical weekly pattern.
    first, stop = date(2024, 1, 1), date(2024, 1, 15)
    if any(t.kind == "D" for t in base.tokens(body, first)):
        return None
    omit = base.Exclusions(row)
    intervals = base.parse_shapes(body, first, first, stop, omit)
    if omit.items or not intervals or any(m not in RECURRENCE for _, _, m in intervals):
        return None
    return Schedule(ed, *dates, status, tuple(sorted(set(intervals))), intervals[0][2], row)


def extension(current, prior):
    """Only a later explicit extension of the most recent matching schedule qualifies."""
    if not current or not prior:
        return None
    latest_date = max(r["first_seen"] for r, _ in prior)
    latest = [(r, s) for r, s in prior if r["first_seen"] == latest_date]
    if len(latest) != 1:
        return None
    older, previous = latest[0]
    if not previous or older["last_seen"] >= current.row["first_seen"]:
        return None
    if (previous.pattern != current.pattern or previous.status != current.status
            or previous.end >= current.end or previous.end <= date.fromisoformat(older["first_seen"])):
        return None
    return previous


def restore_extension(current, previous, left):
    """Restore only the newly documented part between the prior end and posting."""
    windows, remaining = [], []
    boundary = base.instant(previous.end)
    row = current.row
    for reason in left:
        if reason["reason"] != "before_posting":
            remaining.append(reason)
            continue
        a = datetime.fromisoformat(reason["start"]).astimezone(base.UTC)
        b = datetime.fromisoformat(reason["end"]).astimezone(base.UTC)
        if current.method == "outside_open_hours":
            # Open-hours complements were truncated at the old midnight bound.
            a = max(a, boundary)
        if a < boundary or a >= b:
            remaining.append(reason)
            continue
        windows.append(base.Window(current.ed, current.status, a, b,
                                   "documented_extension", row["notice_id"], row["first_seen"],
                                   row["last_seen"], row["section_text"]))
    return windows, remaining


def read_rows(records, period=None, *, history=(), links=None):
    """History can support an extension, but is never itself added to the run."""
    index, fixes = base.index_eds(), base.corrections()
    rows, windows, left = {}, [], []
    for r in records:
        key = r["notice_id"]
        if key in rows:
            raise ValueError("Expected distinct notice IDs")
        rows[key] = r
    # Look up predecessors by ED and explicit original start date. A later
    # ambiguous or different version breaks the chain even if an older one matches.
    groups = defaultdict(list)
    supporting = {r["notice_id"]: r for r in history if r["notice_id"] not in rows}
    for key, raw in sorted((supporting | rows).items(), key=lambda item: (item[1]["first_seen"], item[0])):
        r = base.corrected(raw, fixes[key])
        ed = facility(r, index)
        first = base.tokens(r["start_date_raw"], date.fromisoformat(r["first_seen"]))
        anchor = next((t.value for t in first if t.kind == "D"), None)
        group = groups[ed, anchor]
        current = schedule(r, ed)
        if key in rows:
            w, omitted = read_notice(r, ed)
            prior = [(old, s) for old, s in group if old["first_seen"] < r["first_seen"]]
            previous = extension(current, prior)
            if previous and previous.end < date.fromisoformat(r["first_seen"]):
                extra, omitted = restore_extension(current, previous, omitted)
                w.extend(extra)
                if links is not None and extra:
                    links.append(dict(ed_id=ed, previous_id=previous.row["notice_id"],
                                      extension_id=key, previous_end=previous.end.isoformat(),
                                      first_seen=r["first_seen"], intervals=len(extra)))
            windows.extend(w)
            left.extend(omitted)
        if anchor and ed:
            group.append((r, current))

    counted, changed = base.resolve(windows, rows)
    left.extend(changed)
    if period:
        low, high = map(base.instant, period)
        counted = [replace(w, start=max(w.start, low), end=min(w.end, high))
                   for w in counted if w.start < high and w.end > low]
    represented = {key for w in counted for key in w.notice_id.split("|")} | {e["notice_id"] for e in left}
    for key in sorted(rows.keys() - represented):
        omission = base.Exclusions(rows[key])
        omission("outside_study_year")
        left.extend(omission.items)
    if any(w.start >= w.end for w in counted):
        raise ValueError("Nonpositive closure duration")
    return counted, sorted(left, key=lambda r: (r["notice_id"], r["start"], r["reason"]))


def prior_versions(rows):
    """Include supporting earlier versions even when they predate the year."""
    index = base.index_eds()
    anchors = {(facility(r, index), r["start_date"]) for r in rows if r["start_date"]}
    with base.SOURCE.open(newline="") as f:
        for r in csv.DictReader(f):
            if (r["first_seen"] < base.YEAR[0].isoformat()
                    and (facility(r, index), r["start_date"]) in anchors):
                yield r


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", action="store_true", help="use the full study period")
    args = parser.parse_args()
    links = []
    if args.study:
        rows = list(base.study_rows())
        windows, left = read_rows(rows, base.YEAR, history=prior_versions(rows), links=links)
        directory = base.ROOT / "results/notices"
    else:
        with base.DEV.open(newline="") as f:
            windows, left = read_rows(csv.DictReader(f))
        directory = base.ROOT / "results/development_revised"
    base.save(directory, windows, left)
    for link in links:
        kept = [w for w in windows if w.method == "documented_extension"
                and link["extension_id"] in w.notice_id.split("|")]
        link["retained_segments"] = len(kept)
        link["retained_hours"] = sum(w.hours for w in kept)
    with (directory / "continuity.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, ["ed_id", "previous_id", "extension_id", "previous_end",
                                    "first_seen", "intervals", "retained_segments", "retained_hours"])
        writer.writeheader()
        writer.writerows(links)
    print(f"{len(windows)} intervals, {len(left)} exclusion records, {len(links)} extensions in {directory}")


if __name__ == "__main__":
    main()
