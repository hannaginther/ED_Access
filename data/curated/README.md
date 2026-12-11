# Hand-made tables

Files in this folder are filled in by hand and tracked by Git (not DVC).
Record where every value came from.

## eds.csv: Alberta emergency departments

One row per ED. Four example rows are filled in (Consort, Coronation,
Foothills and Hardisty). Keep them and add the rest.

| Column | What to put | Example |
| --- | --- | --- |
| `ed_id` | Short ID: ED001, ED002, ... Never reuse or renumber one. | `ED002` |
| `ed_name` | Name exactly as on the AHS ED list (see Sources) | `Coronation Hospital and Care Centre` |
| `notice_names` | Every spelling of this ED in `facility_raw` of `data/interim/ahs/notices.csv`, separated by `\|`. Blank if it never had an ED notice. | `Coronation Hospital and Care Centre\|Coronation Hospital & Care Centre` |
| `town` | Town or city | `Coronation` |
| `latitude`, `longitude` | Decimal degrees | `52.0962638`, `-111.459203` |
| `coord_source` | `ODHF v1.1`, or how you got it if not from ODHF | `manual: map lookup of AHS street address` |
| `odhf_index` | `index` column of the matching ODHF row; blank if none | `76` |
| `open_from`, `open_to` | Only if the ED opened, closed for good or moved during the study period (YYYY-MM-DD). Leave blank if it operated throughout. | |
| `notes` | Anything odd: name mismatches, border location, a decision you made | `ODHF name has a typo` |

## Sources

- **AHS ED list:** `data/raw/facility/ahs_ed_list/ed_service_list_all_da4d913f8fa6.html`
  (AHS "Find Healthcare" Emergency service list, retrieved 2026-11-30; see
  `retrieval_record.csv` in that folder). It lists **102 EDs**. Open the file in a browser to read it.
- **Coordinates:** `data/raw/facility/odhf_v1.1/odhf_v1.1.csv`. Use rows where
  `province` is `ab` and `odhf_facility_type` is `Hospitals`.
- **Notice names:** `facility_raw` in `data/interim/ahs/notices.csv`.

## Suggested order

1. Copy the 102 names from the AHS ED list into `ed_name` and number them.
2. Find each one in ODHF and copy `index`, `latitude` and `longitude`.
   About 74 names match exactly, about 17 nearly match (typos, "&" vs "and"),
   and about 11 have no clear match. Searching by town is easier than by name.
3. Some Alberta hospitals in ODHF have **blank coordinates** (27 of them).
   For those, get the address from the AHS facility page, find it on a map,
   and write how you did it in `coord_source`.
4. Fill in `notice_names`. 70 different facility names have ED notices; only 44
   are spelled exactly as on the ED list. Every one of the 70 must end up in
   exactly one row.
5. A name in the notices that is not on the current ED list is either a spelling
   variant or an ED that closed or was renamed. If it closed, add a row for it and
   fill in `open_to`. Explain the evidence in `notes`.

## Things to decide (write each decision in `notes`)

- **Lloydminster Hospital (Saskatchewan)** is on the AHS list but sits on the
  Saskatchewan side of the border. Your scope is Alberta EDs: include it or not?
- **Fort Saskatchewan Community Hospital** is in Alberta. Don't confuse it with the one above.
- ODHF gives the building location, not the ED entrance. That's fine; it is a
  stated simplification for the report (ED access points).

## How to check it

- 102 rows, or more if you added closed EDs. No duplicate `ed_id` and no blank coordinates.
- Every latitude is between 49 and 60, and every longitude between -120 and -110.
- Every one of the 70 notice names appears in exactly one row.
- Save as **CSV UTF-8** if you edit in Excel or Numbers, then open the file in a
  text editor once to check it still looks like the example rows.
