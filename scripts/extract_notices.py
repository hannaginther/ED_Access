"""Record the facility notices shown in each saved AHS archive snapshot.

For every snapshot listed in the download manifest, this records the archive
date and, for each facility named on that page, the facility's notice exactly
as written. Nothing is split, merged, cleaned, or interpreted.

    snapshots.csv  one row per archive date (snapshot page)
    notices.csv    one row per facility on each archive date

A facility's notice is everything under its name in the page's popup: every
paragraph up to the next facility name. It is stored two ways:
    notice_html_raw  the exact source HTML, sliced from the saved file
    notice_text_raw  the text of each paragraph, joined with newlines

Run from the project root:
    python scripts/extract_notices.py
"""

from pathlib import Path
import argparse
import csv
import hashlib
import re

from bs4 import BeautifulSoup, Tag


EXTRACTOR_VERSION = "1.0.0"


def find_project_root(start):
    """Return the nearest parent folder containing both .git and .dvc."""
    for folder in [start, *start.parents]:
        if (folder / ".git").exists() and (folder / ".dvc").exists():
            return folder
    raise FileNotFoundError(
        f"No project root (folder with .git and .dvc) above {start}"
    )


PROJECT_DIR = find_project_root(Path(__file__).resolve().parent)
PROVENANCE_DIR = PROJECT_DIR / "provenance"
DEFAULT_OUT_DIR = PROJECT_DIR / "data" / "interim" / "ahs"

PAGE_DATE_PATTERN = re.compile(r"^\s*(Archived|Last Updated)", re.IGNORECASE)

SNAPSHOT_FIELDS = [
    "snapshot_date",
    "snapshot_file",
    "snapshot_sha256",
    "source_url",
    "page_date_text_raw",
    "n_notices",
    "manifest_file",
    "extractor_version",
]
NOTICE_FIELDS = [
    "snapshot_date",
    "snapshot_sha256",
    "notice_ordinal",
    "town_raw",
    "facility_raw",
    "notice_text_raw",
    "notice_html_raw",
    "source_line",
]


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def default_manifest():
    v2 = PROVENANCE_DIR / "downloads_v2.csv"
    return v2 if v2.exists() else PROVENANCE_DIR / "downloads.csv"


def load_manifest_records(manifest_path):
    """Return the latest successful download row for each source URL."""
    latest = {}
    with manifest_path.open("r", newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            if row["outcome"] == "downloaded":
                latest[row["source_url"]] = row
    return sorted(latest.values(), key=lambda row: row["snapshot_date"])


class SourceText:
    """Decoded snapshot text with line offsets for exact source slicing."""

    def __init__(self, text):
        self.text = text
        self.lower = text.lower()
        self.line_starts = [0] + [
            match.end() for match in re.finditer("\n", text)
        ]

    def offset(self, tag):
        """Character offset of a tag's opening '<' in the decoded text."""
        return self.line_starts[tag.sourceline - 1] + tag.sourcepos

    def span(self, first_p, last_p):
        """Exact source HTML from the first <p> through the last </p>."""
        start = self.offset(first_p)
        end = self.lower.find("</p>", self.offset(last_p))
        return self.text[start:end + len("</p>")]


def page_date_text(soup):
    """The page's own 'Archived ...' or 'Last Updated ...' line, verbatim."""
    for p in soup.find_all("p"):
        if p.find_parent("div", class_="modal") is not None:
            continue
        if PAGE_DATE_PATTERN.match(p.get_text()):
            return p.get_text()
    return ""


def facility_notices(soup):
    """Yield (town, facility <h4>, [its <p> tags]) in page order.

    Each element is assigned to its nearest popup, so a popup the page forgot
    to close does not pull the next popup's paragraphs in twice.
    """
    for popup in soup.select("div.modal"):
        heading = popup.find("h1")
        town = heading.get_text() if heading is not None else ""
        facility = None
        paragraphs = []

        for element in popup.find_all(["h4", "p"]):
            if element.find_parent("div", class_="modal") is not popup:
                continue
            if element.name == "h4":
                if facility is not None:
                    yield town, facility, paragraphs
                facility = element
                paragraphs = []
            elif facility is not None:
                paragraphs.append(element)

        if facility is not None:
            yield town, facility, paragraphs


def extract_snapshot(path, sha, record, manifest_name):
    """Return the snapshot row and the notice rows for one saved page."""
    source = SourceText(path.read_bytes().decode("utf-8"))
    soup = BeautifulSoup(source.text, "html.parser")

    notice_rows = []
    for town, facility, paragraphs in facility_notices(soup):
        notice_rows.append({
            "snapshot_date": record["snapshot_date"],
            "snapshot_sha256": sha,
            "notice_ordinal": len(notice_rows) + 1,
            "town_raw": town,
            "facility_raw": facility.get_text(),
            "notice_text_raw": "\n".join(p.get_text() for p in paragraphs),
            "notice_html_raw": (
                source.span(paragraphs[0], paragraphs[-1])
                if paragraphs else ""
            ),
            "source_line": facility.sourceline,
        })

    snapshot_row = {
        "snapshot_date": record["snapshot_date"],
        "snapshot_file": record["local_path"],
        "snapshot_sha256": sha,
        "source_url": record["source_url"],
        "page_date_text_raw": page_date_text(soup),
        "n_notices": len(notice_rows),
        "manifest_file": manifest_name,
        "extractor_version": EXTRACTOR_VERSION,
    }
    return snapshot_row, notice_rows


def write_table(path, fieldnames, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--manifest", type=Path, default=default_manifest(),
        help="Download manifest listing the snapshots to read.",
    )
    parser.add_argument(
        "--out-dir", type=Path, default=DEFAULT_OUT_DIR,
        help="Folder for snapshots.csv and notices.csv.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    records = load_manifest_records(args.manifest)
    print(f"Manifest: {args.manifest.name} ({len(records)} snapshots)")

    snapshot_rows = []
    notice_rows = []
    for record in records:
        path = PROJECT_DIR / record["local_path"]
        sha = sha256_hex(path.read_bytes())
        if sha != record["sha256"]:
            raise ValueError(
                f"{record['local_path']} does not match its manifest hash. "
                "Stopping: the preserved source has changed."
            )

        snapshot, notices = extract_snapshot(
            path, sha, record, args.manifest.name
        )
        snapshot_rows.append(snapshot)
        notice_rows.extend(notices)

    write_table(args.out_dir / "snapshots.csv", SNAPSHOT_FIELDS, snapshot_rows)
    write_table(args.out_dir / "notices.csv", NOTICE_FIELDS, notice_rows)

    empty = sum(row["n_notices"] == 0 for row in snapshot_rows)
    print(
        f"Recorded {len(notice_rows)} facility notices across "
        f"{len(snapshot_rows)} archive dates "
        f"({empty} dates with no notices on the page)."
    )
    print(f"Tables written to: {args.out_dir}")


if __name__ == "__main__":
    main()
