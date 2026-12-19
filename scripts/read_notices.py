"""Read dated and repeating AHS ED interruptions under the predeclared rules.

The library accepts rows from ed_notices.csv. Running this file alone is safe:
it only reads the development fixture. The study run requires completed answers.
"""
import argparse
import calendar
import csv
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from importlib.resources import files
from pathlib import Path
import re
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/interim/ahs/ed_notices.csv"
DEV = ROOT / "tests/fixtures/development_notices.csv"
CURATED = ROOT / "data/curated"
with (files("tzdata") / "zoneinfo/America/Edmonton").open("rb") as zone:
    LOCAL = ZoneInfo.from_file(zone, key="America/Edmonton")
DAY = timedelta(days=1)
YEAR = (date(2025, 12, 1), date(2026, 12, 1))


def read_clock(text):
    """(D) Turn one written clock time into (hour, minute), or None if it can't be read.

    "1600" -> (16, 0)   "8 pm" -> (20, 0)   "8 a.m." -> (8, 0)   "12 pm" -> (12, 0)
    "12 am" -> (0, 0)   "21:00" -> (21, 0)  "1700h" -> (17, 0)   "2400" -> (24, 0)
    "1130pm" -> (23, 30)
    (24, 0) is midnight at the END of the day; at() turns it into 00:00 the next day.
    """
    text = re.sub(r"[\s.]", "", text.lower())
    text = re.sub(r"h(rs?)?$", "", text)                 # "1700h", "2000hrs"

    if text == "noon":
        return (12, 0)
    if text == "midnight":
        return (0, 0)

    match = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?(am|pm)", text)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2) or 0)
        if hour > 12 or minute > 59:
            return None
        if hour == 0 and match.group(3) == "am":         # "0700 am" written as "07" + "00"
            pass
        elif hour < 1:
            return None
        hour = hour % 12                                  # 12 am -> 0, 12 pm -> 0 (+12 below)
        if match.group(3) == "pm":
            hour += 12
        return (hour, minute)

    if re.fullmatch(r"\d{1,2}:\d{2}", text):
        hour, minute = int(text.split(":")[0]), int(text.split(":")[1])
    elif re.fullmatch(r"\d{4}", text):
        hour, minute = int(text[:2]), int(text[2:])
    else:
        return None

    if (hour == 24 and minute == 0) or (hour < 24 and minute < 60):
        return (hour, minute)
    return None


# Consume complete dates before clocks, so a calendar year cannot become 20:26.
MONTHS = {m[:3].lower(): i for i, m in enumerate(calendar.month_name) if i}
MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DATE = rf"(?:20\d\d-\d{{2}}-\d{{2}}|{MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+20[12]\d(?!\s*[ap]\.?m))?)"
CLOCK = r"(?:\d{1,2}(?::?\d{2})?\s*[ap]\.?m\.?|(?:\d{1,2}:\d{2}|\d{4})(?:\s*h(?:rs?)?)?|noon|midnight)"
WEEKDAY = r"(?:Mon(?:day)?|Tue(?:sday)?|Wed(?:nesday)?|Thu(?:rsday)?|Fri(?:day)?|Sat(?:urday)?|Sun(?:day)?)s?"
TOKEN = re.compile(rf"(?<![\w#])(?:(?P<D>{DATE})|(?P<W>{WEEKDAY})|(?P<T>{CLOCK}))(?!\w)", re.I)
WEEK = {d[:3].lower(): i for i, d in enumerate(calendar.day_name)}
LINK = re.compile(r"(?:[\s(),.\-–—/]|\b(?:to|through|until|at|from|on|and|the|next|day|reopen(?:s|ing)?)\b)*", re.I)


def day_value(raw, posted):
    try:
        if raw[0].isdigit():
            return date.fromisoformat(raw)
        month = MONTHS[raw[:3].lower()]
        numbers = list(map(int, re.findall(r"\d+", raw)))
        if len(numbers) == 2:
            return date(numbers[1], month, numbers[0])
        possibilities = []
        for year in range(posted.year - 1, posted.year + 2):
            if numbers[0] in range(1, calendar.monthrange(year, month)[1] + 1):
                possibilities.append(date(year, month, numbers[0]))
        return min(possibilities, key=lambda d: abs(d - posted))
    except ValueError:
        return None


@dataclass(frozen=True)
class Token:
    kind: str
    value: object
    start: int
    end: int


def tokens(text, posted):
    values = []
    for m in TOKEN.finditer(text):
        raw = m.group()
        if m.lastgroup == "D":
            value = day_value(raw, posted)
        elif m.lastgroup == "W":
            value = WEEK[raw[:3].lower()]
        else:
            value = read_clock(raw)
        values.append(Token(m.lastgroup, value, *m.span()))
    return values


def instant(day, clock=(0, 0)):
    """Reject gaps and ambiguous local endpoints. Arithmetic uses UTC."""
    naive = datetime.combine(day, time()) + timedelta(hours=clock[0], minutes=clock[1])
    local = naive.replace(tzinfo=LOCAL)
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        raise ValueError("clock change at endpoint")
    return local.astimezone(UTC)


def display(value):
    return value.astimezone(LOCAL).isoformat(timespec="minutes")


@dataclass(frozen=True)
class Window:
    ed_id: str
    status: str
    start: datetime
    end: datetime
    method: str
    notice_id: str
    first_seen: str
    last_seen: str
    source_text: str

    @property
    def hours(self):
        return (self.end - self.start).total_seconds() / 3600


def classify(text):
    if re.search(r"\b(?:internal medicine|obstetrics|surgery)\b", text) and not re.search(
            r"\b(?:ed|emergency department)\s+(?:closed|on diversion|without)", text):
        return "not_ed"
    if re.search(r"\b(?:care spaces|\d+ (?:of|out of) \d+ (?:spaces|beds))\b", text):
        return "fewer_spaces"
    if re.search(r"\b(?:for |during )?some (?:of the )?disruption (?:times|periods)\b", text):
        return "not_continuous"
    virtual = re.search(r"\b(?:vep|virtual(?: emergency)?(?: physician)?)\b", text)
    uncertain = re.search(r"\b(?:may(?!\s+\d)|might|could|if available|as available|when available|not available|no virtual|no vep|not scheduled|not confirmed|not guaranteed)\b", text)
    fact = re.search(r"\b(?:scheduled|arranged|engaged|in place|available|covered by|supported by|provid(?:e|ing|ed)|with (?:vep|virtual)|will have|confirmed|virtual (?:physician )?coverage (?:is|will be) in effect)\b", text)
    conflict = re.search(r"\b(?:diversion|diverted|closed|closure)\b", text)
    if virtual and not uncertain and fact:
        return "conflicting" if conflict else "virtual"
    if conflict or (virtual and uncertain) or re.search(
            r"\b(?:(?:no|without|lack of) (?:an? )?(?:on[ -]?site )?(?:emergency )?(?:physician|doctor)|physician (?:shortage|unavailable)|hours of operation|open (?:daily|only|monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b", text):
        return "closed"
    return "no_clear_hours"


def recurring(first, stop, days, begin, finish, span=None, opened=False):
    """Build intervals by local calendar day, including carry-in for open schedules."""
    low, high = instant(first), instant(stop)
    intervals = []
    day = first - 7 * DAY if opened else first
    while day < stop:
        if day.weekday() in days:
            length = span if span is not None else int(finish < begin)
            a, b = instant(day, begin), instant(day + length * DAY, finish)
            if b <= a:
                raise ValueError("nonpositive interval")
            if b > low:
                intervals.append((max(low, a), min(high, b) if opened else b))
        day += DAY
    return intervals


def gaps(first, stop, opened):
    cursor = instant(first)
    for a, b in sorted(opened):
        if cursor < a:
            yield cursor, a
        cursor = max(cursor, b)
    if cursor < instant(stop):
        yield cursor, instant(stop)


def parse_shapes(body, posted, first, stop, omit):
    """Each token is consumed once or its unparsed block is recorded."""
    parts = tokens(body, posted)
    shapes = "".join(t.kind for t in parts)
    dated, rules, opened = [], [], []
    i = 0
    while i < len(parts):
        # A weekday before a calendar date is redundant.
        if shapes.startswith("WD", i) and LINK.fullmatch(body[parts[i].end:parts[i+1].start]):
            i += 1
            continue
        previous = parts[i-1].end if i else 0
        prefix = body[previous:parts[i].start].lower()
        is_open = bool(re.search(r"\bopen(?:ing)?\b(?!.*\bclosed\b)", prefix))
        for form in ("DTDT", "WTWT", "DTT", "WWTT", "WTT", "TT"):
            if not shapes.startswith(form, i):
                continue
            block = parts[i:i+len(form)]
            if not all(LINK.fullmatch(body[x.end:y.start]) for x, y in zip(block, block[1:])):
                continue
            break
        else:
            omit("unclear_typo" if parts[i].value is None else "no_clear_hours",
                 body[parts[i].start:parts[i].end])
            i += 1
            continue
        raw = body[block[0].start:block[-1].end]
        i += len(form)
        v = [t.value for t in block]
        if None in v:
            omit("unclear_typo", raw)
            continue
        try:
            if form in ("DTDT", "DTT"):
                if is_open:
                    omit("no_clear_hours", raw)
                    continue
                a = instant(v[0], v[1])
                b = instant(v[2] if form == "DTDT" else v[0], v[-1])
                if b <= a:
                    raise ValueError("ambiguous or reversed dates")
                dated.append((a, b, "dated"))
                continue
            if form == "TT" and first and stop and first == stop and not is_open:
                a, b = instant(first, v[0]), instant(stop, v[1])
                if b <= a:
                    raise ValueError("reversed clocks")
                dated.append((a, b, "date_and_time_lines"))
                continue
            if first is None or stop is None or first >= stop:
                omit("no_clear_hours", raw)
                continue
            span = None
            days = range(7)
            if form == "WTWT":
                days = [v[0]]
                span = (v[2] - v[0]) % 7
            elif form == "WWTT":
                days = [(v[0] + n) % 7 for n in range((v[1] - v[0]) % 7 + 1)]
            elif form == "WTT":
                days = [v[0]]
            elif not re.search(r"\b(?:daily|nightly|every (?:day|night)|each (?:day|night)|per day)\b", prefix):
                if first + DAY == stop and not is_open and v[1] < v[0]:
                    dated.append((instant(first, v[0]), instant(stop, v[1]), "date_and_time_lines"))
                else:
                    omit("no_clear_hours", raw)
                continue
            begin = v[1] if form == "WTWT" else v[-2]
            result = recurring(first, stop, days, begin, v[-1], span, is_open)
            if is_open:
                opened.extend(result)
            else:
                rules.extend((a, b, "repeating") for a, b in result)
        except ValueError:
            omit("unclear_typo", raw)
    if opened:
        # Inverting an incomplete schedule would invent closed hours.
        if not rules and not dated and not omit.incomplete:
            return [(a, b, "outside_open_hours") for a, b in gaps(first, stop, opened)]
        omit("no_clear_hours", body)
    if dated and rules:
        omit("no_clear_hours", "Repeating schedule alongside explicit dates")
    return dated or rules


class Exclusions:
    def __init__(self, row):
        self.row = row
        self.items = []
        self.incomplete = False

    def __call__(self, reason, fragment="", start="", end="", replacement=""):
        r = self.row
        self.incomplete |= reason in ("unclear_typo", "no_clear_hours")
        self.items.append(dict(notice_id=r["notice_id"], town=r["town"], reason=reason,
                               source_text=r["section_text"], fragment=fragment,
                               start=start or r["start_date_raw"], end=end or r["anticipated_end_raw"],
                               replacing_notice_id=replacement))


def read_notice(row, ed_id):
    posted = date.fromisoformat(row["first_seen"])
    omit = Exclusions(row)
    body = row["reduction"] + "\n" + row["reason"]
    status = classify(body.lower())
    if status not in ("closed", "virtual"):
        omit(status)
        return [], omit.items
    if re.search(r"\b(?:SU\s*#|(?:another|other|separate) notice)", body, re.I):
        omit("refers_elsewhere")
    start, end = [tokens(row[key], posted) for key in ("start_date_raw", "anticipated_end_raw")]
    def bound(field):
        dates = [t.value for t in field if t.kind == "D"]
        return dates[0] if len(dates) == 1 else None
    first, stop = bound(start), bound(end)
    if re.search(r"\bTBD\b|to be determined", row["anticipated_end_raw"], re.I):
        stop = date.fromisoformat(row["last_seen"])
    times = [[t.value for t in field if t.kind == "T"] for field in (start, end)]
    if any(t.value is None for t in start + end):
        omit("unclear_typo")
    windows = parse_shapes(body, posted, first, stop, omit)
    if any(sum(t.kind == "D" for t in field) > 1 for field in (start, end)):
        omit("unclear_typo", "multiple dates in one date line")
    if any(times):
        if all(len(t) == 1 for t in times) and first and stop and not windows and None not in times[0]+times[1]:
            try:
                a, b = instant(first, times[0][0]), instant(stop, times[1][0])
                if b <= a:
                    raise ValueError("inverted bounds")
                windows = [(a, b, "date_lines")]
            except ValueError:
                omit("unclear_typo")
        else:
            omit("no_clear_hours", "date lines")
    if not windows and not omit.items:
        omit("no_clear_hours")
    result = []
    for a, b, method in windows:
        if method in ("repeating", "outside_open_hours") and a < instant(posted):
            omit("before_posting", start=display(a), end=display(b))
            continue
        if not ed_id:
            omit("unmatched_ed", start=display(a), end=display(b))
            continue
        result.append(Window(ed_id, status, a, b, method, row["notice_id"],
                             row["first_seen"], row["last_seen"], row["section_text"]))
    return result, omit.items


def combine(windows):
    """Partition overlaps, retaining every contributing ID and exact source text."""
    by_ed = defaultdict(list)
    for w in windows:
        by_ed[w.ed_id].append(w)
    result = []
    for ed, group in sorted(by_ed.items()):
        points = sorted({t for w in group for t in (w.start, w.end)})
        for a, b in zip(points, points[1:]):
            active = [w for w in group if w.start <= a < w.end]
            if not active:
                continue
            ordered = sorted(active, key=lambda w: (w.status != "closed", w.first_seen, w.notice_id))
            # Include a simultaneous virtual source even where closed takes precedence.
            sources = {w.notice_id: w for w in ordered}
            piece = replace(ordered[0], start=a, end=b, notice_id="|".join(sources),
                            source_text="\n---\n".join(w.source_text for w in sources.values()),
                            first_seen=min(w.first_seen for w in active),
                            last_seen=max(w.last_seen for w in active))
            if (result and result[-1].ed_id == ed and result[-1].end == a
                    and result[-1].status == piece.status and result[-1].notice_id == piece.notice_id
                    and result[-1].method == piece.method):
                result[-1] = replace(result[-1], end=b)
            else:
                result.append(piece)
    return result


def resolve(windows, rows):
    """Compare original windows before clipping. Keep dates absent from later lists."""
    kept, left = [], []
    per_ed = defaultdict(list)
    for w in windows:
        per_ed[w.ed_id].append(w)
    for group in per_ed.values():
        group.sort(key=lambda w: (w.first_seen, w.notice_id))
        for w in group:
            newer = next((x for x in group if w.last_seen < x.first_seen
                          and x.start < w.end and w.start < x.end
                          and (w.start, w.end) != (x.start, x.end)), None)
            if newer:
                omit = Exclusions(rows[w.notice_id])
                omit("replaced", start=display(w.start), end=display(w.end), replacement=newer.notice_id)
                left.extend(omit.items)
            else:
                kept.append(w)
    return combine(kept), left


def index_eds():
    index = {}
    with (CURATED / "eds.csv").open() as f:
        for r in csv.DictReader(f):
            for key in r["notice_names"].split("|") + r["blank_name_notice_ids"].split("|"):
                if key:
                    if key in index and index[key] != r["ed_id"]:
                        raise ValueError(f"Ambiguous curated ED key: {key}")
                    index[key] = r["ed_id"]
    return index


def corrections():
    fixes = defaultdict(list)
    with (CURATED / "typo_fixes.csv").open() as f:
        for fix in csv.DictReader(f):
            if not all(fix.values()):
                raise ValueError("Each correction requires original, correction and reason")
            fixes[fix["notice_id"]].append(fix)
    return fixes


def corrected(row, fixes):
    copy = row.copy()
    for fix in fixes:
        old = fix["original_text"]
        fields = ("reduction", "reason", "start_date_raw", "anticipated_end_raw")
        if sum(copy[k].count(old) for k in fields) != 1:
            raise ValueError(f"Correction must match exactly once in {row['notice_id']}")
        for key in fields:
            copy[key] = copy[key].replace(old, fix["corrected_text"])
    return copy  # preserve verbatim section_text for both output tables


def read_rows(records, period=None):
    rows, windows, left = {}, [], []
    index, fixes = index_eds(), corrections()
    for r in records:
        key = r["notice_id"]
        if key in rows:
            raise ValueError("Expected distinct notice IDs")
        rows[key] = r
        ed = index.get(r["facility_name"] or key)
        w, e = read_notice(corrected(r, fixes[key]), ed)
        windows.extend(w)
        left.extend(e)
    counted, changed = resolve(windows, rows)
    left.extend(changed)
    if period:
        low, high = map(instant, period)
        counted = [replace(w, start=max(w.start, low), end=min(w.end, high))
                   for w in counted if w.start < high and w.end > low]
    represented = {i for w in counted for i in w.notice_id.split("|")} | {r["notice_id"] for r in left}
    for key in sorted(rows.keys() - represented):
        omit = Exclusions(rows[key])
        omit("outside_study_year")
        left.extend(omit.items)
    if any(w.end <= w.start for w in counted):
        raise ValueError("Nonpositive closure duration")
    return counted, sorted(left, key=lambda r: (r["notice_id"], r["start"], r["reason"]))


def save(directory, windows, left):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "closures.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["ed_id", "status", "start", "end", "elapsed_hours", "method",
                         "notice_id", "first_seen", "source_text"])
        for w in windows:
            writer.writerow([w.ed_id, w.status, display(w.start), display(w.end), w.hours,
                             w.method, w.notice_id, w.first_seen, w.source_text])
    with (directory / "left_out.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, ["notice_id", "town", "reason", "source_text", "fragment",
                                    "start", "end", "replacing_notice_id"])
        writer.writeheader()
        writer.writerows(left)


def study_rows():
    # Check the independent answers BEFORE opening the full source.
    answers = ROOT / "tests/audit_answers.csv"
    if not answers.exists():
        raise SystemExit("Independent answer sheet required")
    with answers.open(newline="", encoding="utf-8-sig") as f:
        sheet = list(csv.DictReader(f))
    if len(sheet) != 20 or any(not (r.get("closures", "").strip() and r.get("labels", "").strip()
                                  or r.get("left_out_reasons", "").strip()) for r in sheet):
        raise SystemExit("Finish all 20 independent answers before running the study reader")
    with SOURCE.open(newline="") as f:
        for row in csv.DictReader(f):
            first, last = row["first_seen"], row["last_seen"]
            start, end = row["start_date"], row["anticipated_end_date"]
            if ((last >= YEAR[0].isoformat() and first < YEAR[1].isoformat()) or
                    (start and end and start < YEAR[1].isoformat() and end >= YEAR[0].isoformat())):
                yield row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", action="store_true", help="requires the independent answers")
    args = parser.parse_args()
    if args.study:
        windows, left = read_rows(study_rows(), YEAR)
        directory = ROOT / "results/notices"
    else:
        with DEV.open(newline="") as f:
            windows, left = read_rows(csv.DictReader(f))
        directory = ROOT / "results/development"
    save(directory, windows, left)
    print(f"{len(windows)} counted intervals, {len(left)} exclusion records in {directory}")


if __name__ == "__main__":
    main()
