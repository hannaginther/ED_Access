# Hand-made tables

Files in this folder hold hand decisions and are tracked by Git (not DVC).
Scripts read them on every run, so rerunning a script never erases a decision.
Every row records where its value came from or why it was decided.

| File | Made by | Read by | What it holds |
| --- | --- | --- | --- |
| `eds.csv` | `build_eds.py` (from the AHS list, ODHF and the two fix files below) | `build_ed_windows.py`, `build_network.py`, later steps | The 102 Alberta EDs with coordinates and notice spellings |
| `ed_fixes.csv` | hand | `build_eds.py` | Per-ED fixes: coordinates matched or geocoded by hand, and notes (23 rows) |
| `notice_name_fixes.csv` | hand | `build_eds.py` | Notice spellings that don't match an AHS name, and the ED they belong to (22 rows) |
| `ed_review_decisions.csv` | hand | nobody (record only) | The review behind the two fix files: part A ED coordinates (21), part B notice spellings (25), each with its evidence and status |
| `notice_text_fixes.csv` | hand | `build_ed_windows.py` | Reviewed rewrites and exclusions, with a reason for each notice |
| `notice_revisions.csv` | hand | `build_ed_windows.py` | Earlier and replacement notice IDs, the first affected local time, and the basis for retiring the earlier schedule from that time onward |
| `alberta_outline.geojson` | simplified from the OpenStreetMap extract in `provenance/valhalla_inputs.csv` (© OpenStreetMap contributors, ODbL) | `step_figures.py`, `make_figures.py` | Alberta's border, drawn behind maps only. Never used in a calculation |
| `notice_review_decisions.csv` | hand | `build_ed_windows.py` | Review flags checked by hand and accepted as read: `notice_id`, `check`, `reason` |

## eds.csv: Alberta emergency departments

One row per ED (102). Do not edit by hand: change `ed_fixes.csv` or
`notice_name_fixes.csv` and rerun `python scripts/build_eds.py`.

| Column | What it holds |
| --- | --- |
| `ed_id` | Short ID: ED001, ED002, ... Never reused or renumbered |
| `ahs_id` | Facility ID on the AHS "Find Healthcare" list |
| `ed_name` | Name exactly as on the AHS ED list |
| `town` | Town or city |
| `latitude`, `longitude` | Decimal degrees (hospital building, not the ED entrance) |
| `coord_source` | `ODHF v1.1` (100 EDs), or how the address was geocoded by hand (2) |
| `odhf_index`, `odhf_name` | Matching ODHF row and its name; blank if none |
| `notice_names` | Every spelling of this ED in the AHS notices, `\|`-separated; blank if it never had a notice |
| `blank_name_notice_ids` | Notices with no facility name, assigned to this ED by town |
| `open_from`, `open_to` | Only if the ED opened, closed for good or moved in the study period (none did) |
| `notes` | Name mismatches, border location, decisions |

Sources:

- **AHS ED list:** `data/raw/facility/ahs_ed_list/ed_service_list_all_da4d913f8fa6.html`
  (AHS "Find Healthcare" Emergency service list, retrieved 2026-11-30; see
  `retrieval_record.csv` in that folder).
- **Coordinates:** `data/raw/facility/odhf_v1.1/odhf_v1.1.csv`, Alberta hospitals.
- **Notice names:** `facility_name` in `data/interim/ahs/ed_notices.csv`.

Decisions recorded in `notes`:

- **Lloydminster Hospital (Saskatchewan side)** is on the AHS list, so it is kept for now (revisit).
- University of Alberta Hospital and Stollery share one site, so they share coordinates.

## notice_text_fixes.csv: hand rewrites of ED notices

For ED notices whose wording no rule in `scripts/build_ed_windows.py` can read. Each row
rewrites one notice's "Bed or Space Reduction" text into wording the script reads; the
original text stays unchanged in `data/interim/ahs/ed_notices.csv`.

| Column | What to put |
| --- | --- |
| `notice_id` | ID from `ed_notices.csv`. Several rows for one notice (two statuses or two periods) are each read on their own. |
| `reduction_as_read` | The rewritten text, e.g. `Emergency department closed from 1800 to 0700 daily`. `DROP` = the notice gives no ED window (say why in `reason`). |
| `start_date`, `end_date` | Optional (YYYY-MM-DD). Replace the notice's own dates when the text gives its own period. End date = the day service returns. |
| `reason` | What the notice says and why it was rewritten this way |
