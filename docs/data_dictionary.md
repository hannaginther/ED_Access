# Data dictionary

Tables made by the project's scripts. Raw downloads are described in `provenance/`.

## How the AHS tables connect

```text
snapshots.csv ──< notices.csv ──> ed_notices.csv ──< ed_windows.csv
 one per page     one per facility   one per distinct    one per dated
                  per page           ED notice           window
```

`──<` means "one to many". Join `ed_windows` to `ed_notices` on `notice_id`.
Join anything to `snapshots` on `snapshot_date` to get the page's sha256.

---

## ed_notices.csv

`data/interim/ahs/ed_notices.csv`, made by `scripts/build_ed_notices.py`.

One row per **distinct** Emergency Department notice. AHS copies a notice onto
every snapshot page until it is taken down, so 4,786 ED sections reduce to about
1,060 notices. Two sections count as the same notice when town, facility and the
full section text (ignoring leading and trailing spaces) are identical. A notice
that AHS edits, even by one word, becomes a new row.

| Column | Type | Description | Source / rule |
| --- | --- | --- | --- |
| `notice_id` | text | Stable ID, e.g. `N3fa91c02be`. Does not change when new snapshots are added. | `"N"` + first 10 characters of sha256 of `town\|facility_name\|section_text` |
| `town` | text | Town or city the notice is listed under | `town_raw` (page heading, not the notice text) |
| `facility_name` | text | Facility as AHS wrote it | `facility_raw` |
| `program_service` | text | Service named in the notice, e.g. `Emergency Department` | first line after "Program or Service:" |
| `first_seen` | date | First snapshot the notice appeared on | min `snapshot_date` |
| `last_seen` | date | Last snapshot the notice appeared on. Best estimate of when it actually ended. | max `snapshot_date` |
| `n_snapshots` | integer | Number of snapshots showing the notice | count |
| `start_date` | date | Notice start date; blank if unreadable | parsed from `start_date_raw` |
| `start_date_raw` | text | "Start Date" as written | |
| `anticipated_end_date` | date | Expected end date; blank if `TBD`, `TBC` or unreadable | parsed from `anticipated_end_raw` |
| `anticipated_end_raw` | text | "Anticipated End Date" as written | also reads the `* Anticipated End Date` label |
| `end_status` | text | `still_active`, `no_anticipated_end_date`, `early`, `on_time` or `extended` | `last_seen` vs `anticipated_end_date`, ±7 days counts as on time |
| `reduction` | text | What was reduced and when; holds the dates and times | "Bed or Space Reduction", or "Number of Closures" (older label for the same field) |
| `has_times` | true/false | Whether `reduction` gives any clock time | four-digit time or am/pm |
| `reason` | text | Reason given | "Reason" |
| `pct_in_operation` | integer | % of beds or spaces still operating; blank if `N / A` or missing | "Percentage of Beds or Spaces in Operation" or "Percentage of Beds in Operation" |
| `historical_avg_occupancy` | text | AHS's context note, usually recent monthly ED visit counts. Free text, not one number. | "Historical Average Occupancy" |
| `section_text` | text | The full ED section, for checking any value above | |

**Notes**

- `pct_in_operation` and `historical_avg_occupancy` only appear in 2021–2022.
  AHS dropped them from the template in 2023. Use them as context, not as variables.
- Snapshots are about 3 days apart (up to 14), so `first_seen` and `last_seen`
  are accurate to within a few days.
- Typos in dates (`Septmber 1, 2026`, `January 7, 20222`) leave the parsed date
  blank. The raw text is kept for review.

---

## ed_windows.csv (planned)

`data/interim/ahs/ed_windows.csv`, made by `scripts/build_windows.py` once it is
changed to read `ed_notices.csv`.

One row per dated interruption window read from a notice's `reduction` text. A
notice can have none or up to about 30 windows.

| Column | Type | Description |
| --- | --- | --- |
| `notice_id` | text | Links to `ed_notices.csv` |
| `window_text` | text | The exact piece of `reduction` the window came from, e.g. `June 2 (1700) to June 6 (1700)` |
| `start` | datetime | Window start, Alberta time with UTC offset, e.g. `2025-06-02T17:00-06:00` |
| `end` | datetime | Window end, same format. The end is not included: [start, end). |
| `duration_min` | integer | Elapsed minutes; counts daylight-saving changes correctly |

Windows that can't be read are written to `ed_windows_skipped.csv`
(`notice_id`, `window_text`, `reason`) instead of only being printed.
