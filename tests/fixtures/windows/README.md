# Window-construction fixtures (Task T2)

Plan: pre-A4 minimal coding plan, section 4 (kept with the course notes, outside this repo).

## Files

| File | You fill it | Content |
|---|---|---|
| `fixture_inputs.csv` | Yes | Transcribed boundaries for each case |
| `expected_windows.csv` | Yes, **by hand, before writing code** | The windows you expect after merging |
| `expected_totals.csv` | Yes, by hand | Window count and total minutes per fixture |
| `mismatch_log.md` | Only if something fails | Diagnosis of every mismatch |

## Column formats

**`fixture_inputs.csv`**

| Column | Meaning | Example |
|---|---|---|
| `fixture_id` | W1 … W5 | `W4` |
| `row_type` | `window` or `daily_rule` | `window` |
| `published_in_snapshot` | Snapshot date that reported it (information only; used to show repeats in W3) | `2024-06-03` |
| `start_date` | Local date the window starts. For `daily_rule`: the first night | `2024-06-03` |
| `start_hhmm` | Local start time, 24-hour, 4 digits | `0700` |
| `end_date` | Local date the window ends. For `daily_rule`: the last night | `2024-06-05` |
| `end_hhmm` | Local end time | `0700` |
| `note` | Where the values came from | `A3 Smoky Lake, window 2` |

**`expected_windows.csv`**

| Column | Format | Example |
|---|---|---|
| `fixture_id` | | `W5` |
| `window_no` | 1, 2, … in time order | `1` |
| `start_iso` | Local time with offset, to the minute | `2024-03-09T21:00-07:00` |
| `end_iso` | Same | `2024-03-10T09:00-06:00` |
| `duration_min` | Whole elapsed minutes | (derive it yourself) |

**`expected_totals.csv`**: `fixture_id, n_windows, total_min`

## The five cases

Write the **inputs** first, then work out the **expected outputs** on paper. Write down how you derived each value, in a notebook or in the `note` column.

| ID | What to put in the inputs | What to work out by hand |
|---|---|---|
| W1 | The three windows in the real Smoky Lake notice from snapshot 2023-08-11 ("August 10 (0800) - August 11 (0800), August 11 (1600) - August 14 (0800), August 17 (0800) - August 18 (0800)"), one `window` row each | Three windows (the gaps stay open); durations; total |
| W2 | One `daily_rule` row: 21:00–09:00, 7 nights, in a month with no DST change (for example June 2024) | Seven windows of equal length; the last one ends the morning after the last night |
| W3 | One window (any dates) repeated in **5 rows**, each with a different `published_in_snapshot` date | One window, not five |
| W4 | (a) Mon 07:00 → Wed 07:00 and Tue 19:00 → Thu 07:00 of the same week. (b) A separate pair later where the first ends exactly when the second starts | (a) one merged window. (b) one or two windows, depending on decision Z-2 |
| W5 | Two `window` rows: 2024-03-09 21:00 → 2024-03-10 09:00, and 2024-11-02 21:00 → 2024-11-03 09:00 | Use the offsets: MST = UTC−7, MDT = UTC−6. Clocks went forward at 02:00 on 2024-03-10 and back at 02:00 on 2024-11-03. |

**Working out W5 by hand (method only):** write each boundary in UTC by subtracting its offset, then subtract the UTC times. Check which offset applies on each side of the change.

## Faults to inject (one at a time; undo afterwards)

| Fault | Temporary change | Should fail |
|---|---|---|
| F-fill | `merge_windows` returns one window from the earliest start to the latest end | W1 |
| F-nomerge | `merge_windows` returns the windows unchanged (sorted only) | W3, W4 |
| F-naive | `duration_minutes` subtracts without converting to UTC | W5 |

Record the result here after you run them:

| Fault | Fixtures that failed | Detected? |
|---|---|---|
| F-fill | | |
| F-nomerge | | |
| F-naive | | |
