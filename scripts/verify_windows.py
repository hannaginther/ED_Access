"""Run the window-construction verification and keep the evidence (Task T2).

Compares built windows with the hand-derived expected results.
Criteria (exact, no tolerance): window count; each start_iso and end_iso
to the minute; each duration_min and the fixture total in whole minutes.
Evidence goes to results/verification/windows/<timestamp>/.

Run from the project root:
    python scripts/verify_windows.py
"""

import csv
import hashlib
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import windows as w


PROJECT_ROOT = Path.cwd()
FIXTURE_FOLDER = PROJECT_ROOT / "tests" / "fixtures" / "windows"
INPUTS_CSV = FIXTURE_FOLDER / "fixture_inputs.csv"
EXPECTED_WINDOWS_CSV = FIXTURE_FOLDER / "expected_windows.csv"
EXPECTED_TOTALS_CSV = FIXTURE_FOLDER / "expected_totals.csv"
EVIDENCE_ROOT = PROJECT_ROOT / "results" / "verification" / "windows"

WINDOW_FIELDS = ["fixture_id", "window_no", "start_iso", "end_iso", "duration_min"]
COMPARISON_FIELDS = ["fixture_id", "field", "expected", "actual", "match"]


def read_csv_rows(path):
    """Rows as dicts; blank rows and rows whose fixture_id starts with '#' are skipped."""
    with Path(path).open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return [
        r for r in rows
        if (r.get("fixture_id") or "").strip() and not r["fixture_id"].strip().startswith("#")
    ]


def group_by_fixture(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row["fixture_id"].strip(), []).append(row)
    return groups


def actual_rows_for_fixture(fixture_id, windows):
    rows = []
    for k, window in enumerate(windows, start=1):
        start_iso, end_iso = w.window_to_text(window)
        rows.append({
            "fixture_id": fixture_id,
            "window_no": str(k),
            "start_iso": start_iso,
            "end_iso": end_iso,
            "duration_min": str(w.duration_minutes(window)),
        })
    return rows


def compare(expected_windows, actual_windows, expected_totals):
    """Return one comparison row per fixture x field."""
    exp_by_fix = group_by_fixture(expected_windows)
    act_by_fix = group_by_fixture(actual_windows)
    totals = {r["fixture_id"].strip(): r for r in expected_totals}

    result = []
    for fixture_id in sorted(set(act_by_fix) | set(exp_by_fix) | set(totals)):
        exp = sorted(exp_by_fix.get(fixture_id, []), key=lambda r: int(r["window_no"]))
        act = act_by_fix.get(fixture_id, [])
        total = totals.get(fixture_id, {})

        checks = [
            ("n_windows", (total.get("n_windows") or "").strip(), str(len(act))),
            ("total_min", (total.get("total_min") or "").strip(),
             str(sum(int(r["duration_min"]) for r in act))),
        ]
        for k in range(max(len(exp), len(act))):
            e = exp[k] if k < len(exp) else {}
            a = act[k] if k < len(act) else {}
            for field in ("start_iso", "end_iso", "duration_min"):
                checks.append((f"window_{k + 1}_{field}",
                               (e.get(field) or "").strip(), a.get(field, "")))

        for field, expected, actual in checks:
            result.append({
                "fixture_id": fixture_id, "field": field,
                "expected": expected, "actual": actual,
                "match": expected == actual,
            })
    return result


def fixture_results(comparison_rows):
    """Return {fixture_id: "PASS" / "FAIL"}."""
    status = {}
    for row in comparison_rows:
        ok = status.get(row["fixture_id"], True) and row["match"]
        status[row["fixture_id"]] = ok
    return {f: ("PASS" if ok else "FAIL") for f, ok in status.items()}


def _write_csv(path, fieldnames, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _git(*args):
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True,
                              cwd=PROJECT_ROOT).stdout.strip()
    except OSError:
        return ""


def write_evidence(run_folder, actual_rows, comparison_rows, results):
    _write_csv(run_folder / "actual_windows.csv", WINDOW_FIELDS, actual_rows)
    _write_csv(run_folder / "comparison.csv", COMPARISON_FIELDS, comparison_rows)

    hashes = [
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(PROJECT_ROOT)}"
        for p in (INPUTS_CSV, EXPECTED_WINDOWS_CSV, EXPECTED_TOTALS_CSV)
    ]
    (run_folder / "inputs_sha256.txt").write_text("\n".join(hashes) + "\n", encoding="utf-8")

    dirty = bool(_git("status", "--porcelain"))
    info = [
        f"run_utc: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"git_commit: {_git('rev-parse', 'HEAD') or 'unknown'}",
        f"uncommitted_changes: {dirty}",
        f"python: {sys.version.split()[0]}",
        f"rule_version: {w.RULE_VERSION}",
        f"merge_touching: {w.MERGE_TOUCHING}",
        "criteria: exact match of window count, start/end (minute), durations and totals",
        "",
        "results:",
    ] + [f"  {f}: {r}" for f, r in sorted(results.items())]
    (run_folder / "run_info.txt").write_text("\n".join(info) + "\n", encoding="utf-8")


def main():
    inputs = read_csv_rows(INPUTS_CSV)
    expected_windows = read_csv_rows(EXPECTED_WINDOWS_CSV)
    expected_totals = read_csv_rows(EXPECTED_TOTALS_CSV)
    if not expected_windows or not expected_totals:
        print("Expected results are empty. Fill expected_windows.csv and "
              "expected_totals.csv by hand first.")
        return

    actual_rows = []
    for fixture_id, rows in group_by_fixture(inputs).items():
        actual_rows.extend(actual_rows_for_fixture(fixture_id, w.build_windows_for_fixture(rows)))

    comparison_rows = compare(expected_windows, actual_rows, expected_totals)
    results = fixture_results(comparison_rows)

    run_folder = EVIDENCE_ROOT / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_folder.mkdir(parents=True, exist_ok=True)
    write_evidence(run_folder, actual_rows, comparison_rows, results)

    for fixture_id, result in sorted(results.items()):
        print(f"{fixture_id}: {result}")
    for row in comparison_rows:
        if not row["match"]:
            print(f"  mismatch {row['fixture_id']} {row['field']}: "
                  f"expected {row['expected']!r}, actual {row['actual']!r}")
    print(f"Evidence written to {run_folder.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
