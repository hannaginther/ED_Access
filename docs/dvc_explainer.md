# Data version control (DVC) in this project

## 1. Purpose

The raw evidence for this project is about 67 MB of archived AHS HTML pages, and later stages will add extracted tables, interpreted records, and spatial inputs. Git is built for text files that change line by line, so it handles data of this size poorly. DVC keeps the data outside Git and puts a small pointer file in Git. That ties every committed version of the code to the exact version of the data it used.

This document is the working record for the data-version-control choice in the project tracker (sheet 10, Data Management).

## 2. What is tracked where

| Tracked by | What | Examples |
|---|---|---|
| Git | Code, manifests, link inventories, hand-curated files, DVC pointer files, documentation | `scripts/collect_ahs.py`, `provenance/downloads_v2.csv`, `provenance/archive_links_*.csv`, `data/raw/ahs.dvc`, `requirements.txt` |
| DVC | Raw source files (now); extracted and interpreted tables (planned) | `data/raw/ahs/index/`, `data/raw/ahs/snapshots/` |
| Neither (local only) | Python environment, machine-specific DVC settings, course tracker | `.venv/`, `.dvc/config.local`, `.dvc/cache/` |

DVC writes its own ignore rules. For example, `data/raw/.gitignore` contains `/ahs`, so Git ignores the data bytes but tracks `data/raw/ahs.dvc`.

## 3. Current data version

| Field | Value |
|---|---|
| DVC output | `data/raw/ahs` |
| Directory hash (md5) | `37d8f3e940058ec6b544ce0952df1107.dir` |
| Files | 678 (665 dated snapshot pages + 13 saved copies of the archive index page) |
| Size | 66,872,193 bytes |
| Snapshot dates covered | 2021-08-06 to 2026-10-23 |
| Retrieved | 2026-10-28 (UTC), by `collect_ahs.py` |
| Recorded in Git commit | `27123f3` |
| Excluded | `.DS_Store` (macOS folder metadata), via `.dvcignore` |
| Tool versions | DVC 3.67.1, Python 3.14.4 (full list in `requirements.txt`) |

## 4. How integrity is checked

There are two independent checks, at different levels:

- **Per file (sha256), in `provenance/downloads_v2.csv` (`downloads.csv` holds the first, 2026-10-28 run).** The collector computes a sha256 hash of each page as it downloads it and records it alongside the source URL and retrieval time. On every later run, a saved file is accepted only if its current hash matches the recorded one.
- **Whole folder (md5), in `data/raw/ahs.dvc`.** DVC hashes every file and combines the results into one directory hash. If any byte of any file changes, or a file is added or removed, the hash and `nfiles` no longer match.

To check that the working copy matches the committed version:

```bash
dvc status        # "Data and pipelines are up to date." means no changes
dvc status -c     # compares the local cache with the remote
```

## 5. How to reproduce the raw data

From a fresh machine or folder:

```bash
git clone https://github.com/hannaginther/ED_Access.git
cd ED_Access

python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

# Point DVC at the storage location. --local keeps the path out of Git.
dvc remote add --local -d localstore <path-to-dvc-storage>/ed-access

dvc pull
ls data/raw/ahs/snapshots | wc -l   # expect 665
dvc status                          # expect no changes
```

Restore test on a clean clone: **not yet run.** Record the date and result here once it has been done.

## 6. How to update the data

When the collector saves new files (new snapshots, or a changed index page), the DVC-tracked folder changes and `dvc status` reports it as modified. That is expected: a new collection is a new data version.

```bash
python scripts/collect_ahs.py
dvc add data/raw/ahs          # records the new directory hash in ahs.dvc
dvc push                      # copies new files to the remote
git add data/raw/ahs.dvc provenance/downloads_v2.csv provenance/archive_links_*.csv
git commit -m "Collect AHS snapshots through <date>"
```

Earlier versions stay recoverable:

```bash
git checkout <commit>   # restores the ahs.dvc pointer from that commit
dvc checkout            # restores the matching data files from the cache
```

## 7. Remote storage

- **Current:** a local folder (`~/dvc-storage/ed-access`). It is configured in `.dvc/config.local`, which is not committed, so no machine-specific path enters the repository.
- **Limitation:** a local remote on the same computer protects against accidental edits and deletions inside the project, but it is not a backup if the computer fails.
- **Open decision:** the long-term location (external drive or cloud storage). Changing it only means adding or modifying a remote; the history and hashes stay the same.

## 8. Planned pipeline (not yet implemented)

Later processing steps will be declared as stages in `dvc.yaml`:

1. `extract`: raw snapshots → verbatim entry tables (`data/interim/ahs/`)
2. `link_notices`: entry tables → notices and notice versions (`data/processed/ahs/`)
3. `parse_windows`: ED notice versions → interruption windows and review queue

`dvc repro` reruns only the stages whose inputs or code changed. `dvc.lock` records the hashes of every stage's inputs and outputs, which is the evidence that a given output came from specific inputs and a specific version of the code.

## 9. Why DVC

DVC was chosen because it preserves the exact data state used for each continuous-versus-intermittent comparison, and earlier states can be recovered. If AHS notices, origins, road coverage, or aggregation rules change, it can then be shown whether a change in results came from new evidence or from a change in method. DVC also works with ordinary files and links them to Git-tracked code, which fits a project built on HTML pages, CSV tables, and spatial files.

DVC records *which* data state was used. It is not scientific provenance: it does not record how a source entry was interpreted, by whom, or under which rule. That is covered separately with W3C PROV records (Python `prov`), planned for each processing step.
