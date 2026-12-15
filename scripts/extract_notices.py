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
import pandas as pd

import report as r
import step_figures as fig


EXTRACTOR_VERSION = "1.1.0"   # 1.1.0: list items (<li>) kept in the notice text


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
        """Exact source HTML from the first <p> through the end of the last <p> or <li>."""
        start = self.offset(first_p)
        closing = f"</{last_p.name}>"
        end = self.lower.find(closing, self.offset(last_p))
        return self.text[start:end + len(closing)]


def page_date_text(soup):
    """The page's own 'Archived ...' or 'Last Updated ...' line, verbatim."""
    for p in soup.find_all("p"):
        if p.find_parent("div", class_="modal") is not None:
            continue
        if PAGE_DATE_PATTERN.match(p.get_text()):
            return p.get_text()
    return ""


def facility_notices(soup):
    """Yield (town, facility <h4>, [its <p> and <li> tags]) in page order.

    Each element is assigned to its nearest popup, so a popup the page forgot
    to close does not pull the next popup's paragraphs in twice.
    """
    for popup in soup.select("div.modal"):
        heading = popup.find("h1")
        town = heading.get_text() if heading is not None else ""
        facility = None
        paragraphs = []

        for element in popup.find_all(["h4", "p", "li"]):
            if element.find_parent("div", class_="modal") is not popup:
                continue
            # a list item that holds its own <p> is already read through that <p>
            if element.name == "li" and element.find("p") is not None:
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


def notice_text(elements):
    """Plain text of a notice: one line per <p>.

    List items (<li>) are added to the end of the line above them, joined with "; ",
    so a field such as "Bed or Space Reduction: Adjusted hours of operation:" keeps
    the hours listed under it on the same line.
    """
    lines = []
    for element in elements:
        text = element.get_text().strip()
        if element.name == "li" and lines:
            lines[-1] = lines[-1].rstrip() + (" " if lines[-1].rstrip().endswith(":") else "; ") + text
        else:
            lines.append(element.get_text())
    return "\n".join(lines)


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
            "notice_text_raw": notice_text(paragraphs),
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


def show_steps(snapshot_rows):
    """Quick-look figure: how many facility notices each saved page held."""
    pages = pd.DataFrame(snapshot_rows)
    fig.line("extract_notices", "01_notices_per_page",
             pd.to_datetime(pages["snapshot_date"]), pages["n_notices"],
             "Facility notices on each saved AHS page", "", "Notices on the page", step=True)


def main():
    r.start("extract_notices", "Copy every facility notice out of each saved AHS page, word for word.")
    args = parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    records = load_manifest_records(args.manifest)

    r.step(f"Reading {len(records):,} saved pages (each is checked against its download hash)")
    snapshot_rows = []
    notice_rows = []
    for number, record in enumerate(records, 1):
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
        r.progress(number, len(records), f"pages read, up to {record['snapshot_date']} "
                   f"({len(notice_rows):,} notices so far)", every=100)

    r.step("Writing snapshots.csv and notices.csv")
    write_table(args.out_dir / "snapshots.csv", SNAPSHOT_FIELDS, snapshot_rows)
    write_table(args.out_dir / "notices.csv", NOTICE_FIELDS, notice_rows)

    r.step("Drawing the quick-look figure")
    show_steps(snapshot_rows)
    report(args, records, snapshot_rows, notice_rows)


def report(args, records, snapshot_rows, notice_rows):
    """Print what was read and what was written."""
    snapshots = pd.DataFrame(snapshot_rows, columns=SNAPSHOT_FIELDS)
    notices = pd.DataFrame(notice_rows, columns=NOTICE_FIELDS)
    out_dir = args.out_dir.resolve().relative_to(PROJECT_DIR)

    r.title("extract_notices", "every facility notice on every saved AHS snapshot page, as written")

    r.section("Inputs")
    r.line(str(args.manifest.resolve().relative_to(PROJECT_DIR)),
           note=f"{len(records):,} snapshots listed, all sha256 hashes verified")

    r.section("Snapshots")
    r.line("pages read", len(snapshots))
    r.line("first date", snapshots["snapshot_date"].min())
    r.line("last date", snapshots["snapshot_date"].max())
    r.line("pages with no notices", int((snapshots["n_notices"] == 0).sum()))

    r.section("Notices (all services, one row per facility per page)")
    r.line("facility notices", len(notices))
    r.line("distinct towns", notices["town_raw"].nunique())
    r.line("distinct facility names", notices["facility_raw"].nunique(), "spellings as written")

    r.head(out_dir / "snapshots.csv", snapshots,
           ["snapshot_date", "n_notices", "page_date_text_raw"], left=["page_date_text_raw"])
    r.head(out_dir / "notices.csv", notices,
           ["snapshot_date", "notice_ordinal", "town_raw", "facility_raw", "notice_text_raw"],
           left=["town_raw", "facility_raw", "notice_text_raw"])


if __name__ == "__main__":
    main()
