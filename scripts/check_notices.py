"""Transfer completed Excel answers with --prepare. After committing, use --compare.

Preparation does not import the reader. Only --compare can start the final check.
The 20-notice score excludes replacements and study-year clipping.
"""
import argparse
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BOOK = ROOT / "tests/audit_answers.xlsx"
SHEET = BOOK.with_suffix(".csv")
RESULT = ROOT / "results/verification/first_comparison.json"
COLUMNS = ["ed_name", "first_page_date", "last_page_date", "notice_text",
           "closures", "labels", "left_out_reasons"]
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
LOCAL_FORMAT = "%Y-%m-%d %H:%M"


def workbook_rows(path):
    """Read text cells including Excel's shared strings and multiline entries."""
    def string(node):
        return "".join(t.text or "" for t in node.iter(NS + "t"))

    with ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            shared = [string(item) for item in ET.fromstring(z.read("xl/sharedStrings.xml"))]
        xml = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    table = []
    for row in xml.find(NS + "sheetData"):
        values = [""] * len(COLUMNS)
        for cell in row.findall(NS + "c"):
            if cell.find(NS + "f") is not None:
                raise ValueError("Use text, not formulas, in the answer sheet")
            ref = cell.get("r")
            value = cell.findtext(NS + "v", "")
            if cell.get("t") == "s":
                value = shared[int(value)]
            elif cell.get("t") == "inlineStr":
                value = string(cell)
            if value:
                if not re.fullmatch(r"[A-G]\d+", ref):
                    raise ValueError(f"Unexpected cell {ref}")
                values[ord(ref[0])-65] = value.replace("\r\n", "\n")
        if any(values):
            table.append(values)
    if not table or table[0] != COLUMNS:
        raise ValueError("Unexpected column headers")
    return table[1:]


def answer(row):
    def lines(cell):
        return [s.strip() for s in cell.splitlines() if s.strip()]

    ranges, labels, reasons = map(lines, row[4:])
    if not ranges and not reasons:
        raise ValueError("Missing answer")
    if len(ranges) != len(labels) or not set(labels) <= {"closed", "virtual"}:
        raise ValueError("Pair each interval with one closed or virtual label")
    events = []
    for interval, label in zip(ranges, labels):
        a, b = [datetime.strptime(s.strip(), LOCAL_FORMAT) for s in interval.split("/")]
        if b <= a:
            raise ValueError("End must follow start")
        events.append((a.strftime(LOCAL_FORMAT), b.strftime(LOCAL_FORMAT), label))
    return sorted(events), sorted(set(reasons))


def load_answers(rows):
    if len(rows) != 20:
        raise ValueError("Expected 20 notices")
    answers = []
    for i, row in enumerate(rows, 2):
        try:
            answers.append(answer(row))
        except ValueError as exc:
            raise ValueError(f"Row {i}: {exc}") from exc
    return answers


def compare_one(record, expected):
    import read_notices as reader

    windows, left = reader.read_rows([record], period=None)
    events = sorted((w.start.astimezone(reader.LOCAL).strftime(LOCAL_FORMAT),
                     w.end.astimezone(reader.LOCAL).strftime(LOCAL_FORMAT),
                     w.status) for w in windows)
    actual = events, sorted({r["reason"] for r in left})
    return dict(notice_id=record["notice_id"], match=expected == actual,
                expected=expected, actual=actual)


def source_rows(rows):
    ids = re.findall(r"N[0-9a-f]{10}", (ROOT / "docs/predeclared.md").read_text())
    if len(ids) != 20 or len(set(ids)) != 20:
        raise ValueError("Check the predeclared IDs")
    names = {}
    with (ROOT / "data/curated/eds.csv").open(newline="") as f:
        for ed in csv.DictReader(f):
            for key in (ed["notice_names"] + "|" + ed["blank_name_notice_ids"]).split("|"):
                if key:
                    names[key] = ed["ed_name"]
    with (ROOT / "data/interim/ahs/ed_notices.csv").open(newline="") as f:
        records = {r["notice_id"]: r for r in csv.DictReader(f) if r["notice_id"] in ids}
    for key, row in zip(ids, rows, strict=True):
        r = records[key]
        name = names[r["facility_name"].strip() or key]
        if row[:4] != [name, r["first_seen"], r["last_seen"], r["section_text"]]:
            raise ValueError("Fixed columns or order changed")
    # Send the original records, unmodified, to the frozen reader.
    return [records[key] for key in ids]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--prepare", action="store_true")
    options.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    rows = workbook_rows(BOOK)
    answers = load_answers(rows)
    records = source_rows(rows)
    with SHEET.open(newline="", encoding="utf-8-sig") as f:
        current = list(csv.reader(f))
    if args.prepare:
        if current != [COLUMNS] + [row[:4] + ["", "", ""] for row in rows]:
            raise SystemExit("Expected the unchanged blank CSV. No answers overwritten.")
        with SHEET.open("w", newline="") as f:
            csv.writer(f, quoting=csv.QUOTE_ALL, lineterminator="\n").writerows([COLUMNS] + rows)
        print("Prepared the completed CSV. No reader run.")
        return
    if current != [COLUMNS] + rows:
        raise SystemExit("Workbook and CSV differ")
    for path in (SHEET, BOOK):
        committed = subprocess.check_output(["git", "show", "HEAD:" + path.relative_to(ROOT).as_posix()],
                                            cwd=ROOT)
        if committed != path.read_bytes():
            raise SystemExit("Commit completed answers before comparison")
    for line in (ROOT / "docs/reader_freeze.sha256").read_text().splitlines():
        sha, filename = line.split("  ", 1)
        if hashlib.sha256((ROOT / filename).read_bytes()).hexdigest() != sha:
            raise SystemExit(f"Frozen file changed: {filename}")
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    with RESULT.open("x") as f:
        results = [compare_one(r, a) for r, a in zip(records, answers, strict=True)]
        report = dict(scope="Individual notices before replacements and study-year clipping",
                      matched=sum(r["match"] for r in results), total=len(results), notices=results)
        json.dump(report, f, indent=2)
    print(f"{report['matched']}/20 individual notices matched. Replacements were not tested.")


if __name__ == "__main__":
    main()
