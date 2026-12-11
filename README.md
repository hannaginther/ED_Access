# ed-access

How much does road travel time to the nearest Alberta emergency department (ED)
go up when reported ED interruptions are taken into account?

This repository holds the code and data for the BMEN 642 final project.
The methods and decisions are written up in the course README and tracker,
which are kept outside this repository.

## What is in each folder

```text
ed-access/
├── README.md            this file
├── requirements.txt     Python packages
├── pytest.ini           lets the tests find the scripts/ folder
├── scripts/             all project code (one file per step)
├── tests/               tests, plus hand-made expected results in tests/fixtures/
├── data/
│   ├── raw/             downloaded files, never edited
│   │   ├── ahs/         saved AHS service-disruption pages (tracked by DVC)
│   │   ├── roads/       Statistics Canada road network file, 2025
│   │   ├── census/      2021 Census Geographic Attribute File (GAF)
│   │   ├── facility/    ODHF facility list + saved AHS ED list (2026-11-30)
│   │   └── traffic/     Alberta highway traffic volumes, 2025
│   ├── curated/         hand-made tables (eds.csv); see curated/README.md
│   ├── interim/         tables made from raw/ (can be rebuilt)
│   └── processed/       final tables used for results (empty for now)
├── provenance/          download records: what was fetched, when, and its hash
├── results/             outputs of each run (not in Git)
└── docs/
    └── dvc_explainer.md how DVC is set up and how to restore the data
```

## Scripts, in the order you run them

Run every command from the `ed-access` folder.

| Step | Command | Reads | Writes |
| --- | --- | --- | --- |
| 1. Download AHS pages (already done; rerun only for new dates) | `python scripts/collect_ahs.py` | AHS archive website | `data/raw/ahs/`, `provenance/downloads_v2.csv`, `provenance/archive_links_<time>.csv` |
| 2. Pull each facility's notice out of each page | `python scripts/extract_notices.py` | `data/raw/ahs/`, `provenance/downloads_v2.csv` | `data/interim/ahs/snapshots.csv`, `data/interim/ahs/notices.csv` |
| 3. Window rules (not run on its own) | used by step 4 and the tests | | |
| 4. Check the window rules against hand-worked cases W1–W5 | `python scripts/verify_windows.py` | `tests/fixtures/windows/` | `results/verification/windows/<time>/` |
| 5. Read ED windows out of the notice text (in progress) | `python scripts/build_windows.py` | `data/interim/ahs/notices.csv` | `data/interim/ahs/ed_windows.csv`, `data/interim/ahs/ed_blocks_unread.csv` |

Run all tests:

```bash
pytest
```

## First-time setup

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Next time, only `source .venv/bin/activate` is needed.

## Where things stand

- Done: AHS pages collected (666 dates, 2021-08-06 to 2026-10-27) and notices extracted.
- Done: window rules written and checked on five hand-worked cases.
- In progress: `build_windows.py`, which reads dated ED windows out of the notice text.
- Next: daily-rule notices, then the ED list and origins, then the road network.

Each new step gets one new file in `scripts/`. Keep each file to one job.
