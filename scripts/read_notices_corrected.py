"""December source audit. Preserve both historical readers and source strings."""
import argparse
import csv
from collections import defaultdict
from dataclasses import replace
from datetime import date
from hashlib import sha256
import re

import read_notices as base
import read_notices_revised as reviewed
from read_notices_revised import facility, prior_versions, schedule, extension, restore_extension


def load_repairs():
    with (base.CURATED/'notice_corrections_20261216.csv').open() as f:
        return {r['notice_id']:r for r in csv.DictReader(f)}


REPAIRS = load_repairs()
DAY = base.WEEKDAY
TIME = base.CLOCK
# Distinguish recurring weekend rules from incomplete statements such as "closed Fridays".
WEEKLY = re.compile(
    rf'closed each night ({DAY}) to ({DAY}) from (?:the hours of )?({TIME}) to ({TIME}),? '
    rf'and on ({DAY}) from ({TIME}) through the weekend \(opening ({DAY}) at ({TIME})\)', re.I)
OPEN = re.compile(
    rf'open ({TIME}) to ({TIME}) ({DAY}) to ({DAY}),? and 24[- ]hours throughout the weekends: '
    rf'({DAY}) at ({TIME}) to ({DAY}) at ({TIME})', re.I)
LIST = re.compile(rf'((?:{DAY},\s*)+{DAY}) ED will be closed from ({TIME}) to ({TIME})',re.I)
MIXED = re.compile(rf'no physician coverage ({TIME})\s*[-–]\s*({TIME})\.?\s*'
                    rf'virtual physician providing coverage ({TIME})\s*[-–]\s*({TIME})\.?$',re.I)


def dated_ranges(body, posted):
    """Read only complete dated pairs in a list, without inferring a service type."""
    omit = base.Exclusions(defaultdict(str))
    first = re.search(rf'{base.DATE}\s*\(\s*{TIME}',body,re.I)
    if first:
        return base.parse_shapes(body[first.start():],posted,None,None,omit)
    return []


def read_notice(row, ed):
    repair = REPAIRS.get(row['notice_id'])
    if repair:
        key = repair['field']
        if (sha256(row['section_text'].encode()).hexdigest()!=repair['source_sha256']
                or row[key].count(repair['original'])!=1):
            raise ValueError('Curated spelling repair no longer matches the original')
        row = dict(row, **{key:row[key].replace(repair['original'],repair['replacement'])})
    raw = row['reduction']
    posted = date.fromisoformat(row['first_seen'])
    bounds = reviewed.bounds(row)
    def interpret(text):
        return reviewed.read_notice(dict(row, reduction=text),ed)

    mixed = MIXED.search(raw)
    if mixed and bounds and bounds[1]-bounds[0]==base.DAY:
        a,b,c,d = map(base.read_clock,mixed.groups())
        if all(t is not None for t in (a,b,c,d)) and a<b==c and d<c:
            points = [base.instant(bounds[0],a),base.instant(bounds[0],b),base.instant(bounds[1],d)]
            return [base.Window(ed,s,points[k],points[k+1],'mixed_coverage',row['notice_id'],
                                row['first_seen'],row['last_seen'],row['section_text'])
                    for k,s in enumerate(['closed','virtual'])], []

    # Express fully specified patterns using the frozen reader's weekly grammar.
    text = WEEKLY.sub(r'closed \1 to \2 \3 to \4, closed \5 \6 to \7 \8',raw)
    text = OPEN.sub(r'open \3 to \4 \1 to \2, open \5 \6 to \7 \8',text)
    enumeration = LIST.search(text)
    if enumeration:
        dates = re.search(rf'{base.DATE}\s*\(',text,re.I)
        if dates:
            text = 'ED closed. '+text[dates.start():]
        else:
            days,a,b = enumeration.groups()
            text = ', '.join(f'closed {day} {a} to {b}' for day in days.split(', '))
    text = re.sub(r'\bclosures\b','closure',text,flags=re.I)
    text = re.sub(r'\bno (?:ER|ED) physician\b','no physician',text,flags=re.I)
    text = re.sub(r'\bopen with (?=(?:virtual|VEP)\b)','with ',text,flags=re.I)
    text = re.sub(r'virtual (?:emergency )?physician (?:is )?supporting\b',
                  'virtual physician providing support',text,flags=re.I)
    text = re.sub(r'\b(\d+ hour) VEP coverage only\b',r'\1 virtual physician coverage is in effect only',text,flags=re.I)
    text = re.sub(rf'Stroke services are available during VEP coverage effective {base.DATE}\.',
                  '',text,flags=re.I)
    # Remove a repeated starting clock only if the single dated pair confirms it.
    redundant = re.search(rf'starting early at ({TIME})',text,re.I)
    if redundant:
        pairs = dated_ranges(text,posted)
        if len(pairs)==1 and base.read_clock(redundant[1])==pairs[0][0].astimezone(base.LOCAL).timetuple()[3:5]:
            text = text[:redundant.start()]+text[redundant.end():]
    if re.search(r'closed 12 hours through the night',text,re.I):
        pairs = dated_ranges(text,posted)
        if pairs and all((b-a).total_seconds()==43200 for a,b,_ in pairs):
            text = re.sub(rf'closed 12 hours through the night {TIME}-{TIME}','closed',text,flags=re.I)

    # A damaged month must not let clocks consume the following entry.
    pieces = re.split(r',\s*(?=[A-Za-z]+ \d{1,2} ?\()',text)
    damaged = [k for k,p in enumerate(pieces)
               if any(not re.fullmatch(base.DATE,m,re.I) for m in
                      re.findall(r'\b[A-Za-z]+ \d{1,2}(?= ?\(\d)',p))]
    if damaged:
        omit = base.Exclusions(row)
        for k in damaged:
            omit('unclear_typo',pieces[k])
        status = base.classify(text.lower())
        if status not in ('closed','virtual'):
            return [],omit.items
        clean = ', '.join(p for k,p in enumerate(pieces) if k not in damaged)
        if not clean:
            return [],omit.items
        w,l = interpret(('ED closed. ' if status=='closed' else 'VEP scheduled. ')+clean)
        return w,l+omit.items

    w,left = interpret(text)
    if row['anticipated_end_raw'].strip().upper()=='TBD':
        stop = base.instant(date.fromisoformat(row['last_seen']))
        w = [replace(a,end=min(stop,a.end)) if a.method=='repeating' else a for a in w]
    if re.search(r'nights only',text,re.I):
        # Ignore a summary date only when it is a listed start date.
        starts = {a.start.astimezone(base.LOCAL).date() for a in w}
        left = [q for q in left if not (re.fullmatch(base.DATE,q['fragment'],re.I)
                and base.day_value(q['fragment'],posted) in starts)]
    # The dated list specifies the actual nights. A typical pattern alongside it
    # (including stated holiday exceptions) supplies no additional missing block.
    if w and re.search(r'reduced level .*Monday to Thursday',text,re.I):
        left = [q for q in left if q['fragment']!='Repeating schedule alongside explicit dates']
    if not w and len(left)==1 and left[0]['reason'] in {'conflicting','not_continuous','no_clear_hours'}:
        pairs = dated_ranges(text,posted)
        if not pairs and left[0]['reason']=='conflicting' and row['start_date']==row['anticipated_end_date']:
            pairs = [(a.start,a.end,a.method) for a in interpret('ED closed. '+text.split('arranged')[-1])[0]]
        if pairs:
            left = [dict(left[0],start=base.display(a),end=base.display(b),
                         fragment='Stated hours, unresolved service') for a,b,_ in pairs]
    return w,left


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
        directory = base.ROOT / "results/development_corrected"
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
