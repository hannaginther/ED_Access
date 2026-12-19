"""Collect archived AHS service disruption pages.

Fetches the AHS archive index, discovers every dated snapshot link, and
downloads each snapshot that is not already saved and verified. Original HTML
bytes are preserved unchanged under data/raw/ahs/. Every attempt, successful or
failed, is appended to the download manifest with its retrieval time, HTTP
status, server headers, project-relative path, and sha256 hash.

The script does not interpret page content. Entry-level extraction is a
separate step (scripts/extract_notices.py) that reads the saved files.

Run from the project root:
    python scripts/collect_ahs.py
"""

from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
import csv
import hashlib
import re
import time

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import report as r


def find_project_root(start):
    """Return the nearest parent folder containing both .git and .dvc."""
    for folder in [start, *start.parents]:
        if (folder / ".git").exists() and (folder / ".dvc").exists():
            return folder
    raise FileNotFoundError(
        f"No project root (folder with .git and .dvc) above {start}"
    )


PROJECT_DIR = find_project_root(Path(__file__).resolve().parent)
INDEX_DIR = PROJECT_DIR / "data" / "raw" / "ahs" / "index"
SNAPSHOT_DIR = PROJECT_DIR / "data" / "raw" / "ahs" / "snapshots"
PROVENANCE_DIR = PROJECT_DIR / "provenance"

# downloads.csv (v1) is kept unchanged as the record of the 2026-10-28 run.
# v2 adds server header columns, so it starts as a new file.
MANIFEST_PATH = PROVENANCE_DIR / "downloads_v2.csv"

ARCHIVE_URL = "https://www.albertahealthservices.ca/br/Page17634.aspx"

MANIFEST_FIELDS = [
    "snapshot_date",
    "source_url",
    "final_url",
    "retrieved_at_utc",
    "http_status",
    "local_path",
    "sha256",
    "bytes",
    "outcome",
    "error",
    # Server headers, stored exactly as received; blank when not sent.
    "header_date",
    "header_last_modified",
    "header_etag",
]


def create_session():
    """Configure the user-agent and retries before making any requests."""
    session = requests.Session()
    session.headers.update({
        "User-Agent": "BMEN642-research-collector/0.2"
    })

    retry_policy = Retry(
        total=3,
        connect=3,
        read=3,
        status=3,
        other=0,
        backoff_factor=1,
        allowed_methods={"GET"},
        status_forcelist=[429, 500, 502, 503, 504],
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry_policy))
    return session


def sha256_hex(data):
    """Return the sha256 hex digest of a bytes object."""
    return hashlib.sha256(data).hexdigest()


def relative_path(path):
    """Return a project-relative POSIX path for storing in manifests."""
    return path.relative_to(PROJECT_DIR).as_posix()


def header_values(response):
    """Return the recorded server headers, blank when the server omits one."""
    return {
        "header_date": response.headers.get("Date", ""),
        "header_last_modified": response.headers.get("Last-Modified", ""),
        "header_etag": response.headers.get("ETag", ""),
    }


def latest_saved_index():
    """Return the most recently saved index file, or None on a first run.

    Index names embed a UTC run_id (YYYYMMDDTHHMMSSffffffZ), so sorting the
    names sorts them chronologically.
    """
    saved = sorted(INDEX_DIR.glob("archive_index_*.html"))
    return saved[-1] if saved else None


def discover_snapshots(index_html):
    """Extract unique dated snapshot links from the archive index."""
    soup = BeautifulSoup(index_html, "html.parser")
    records = []
    seen_urls = set()

    for link in soup.find_all("a", href=True):
        label = link.get_text(" ", strip=True)

        try:
            snapshot_date = datetime.strptime(label, "%B %d, %Y").date()
        except ValueError:
            continue

        absolute_url = urljoin(ARCHIVE_URL, link["href"])
        parsed_url = urlparse(absolute_url)

        if parsed_url.scheme not in {"http", "https"}:
            continue

        if parsed_url.hostname not in {
            "www.albertahealthservices.ca",
            "albertahealthservices.ca",
        }:
            continue

        if not re.fullmatch(
            r"/br/Page\d+\.aspx",
            parsed_url.path,
            flags=re.IGNORECASE,
        ):
            continue

        if absolute_url in seen_urls:
            continue

        seen_urls.add(absolute_url)
        records.append({
            "snapshot_date": snapshot_date.isoformat(),
            "page_id": Path(parsed_url.path).stem,
            "source_url": absolute_url,
        })

    return records


def write_link_inventory(records, output_path):
    """Save the discovered snapshot links to a CSV."""
    with output_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=["snapshot_date", "page_id", "source_url"],
        )
        writer.writeheader()
        writer.writerows(records)


def download_snapshot(session, record, output_directory):
    """Download one snapshot, preserve its bytes, and return its metadata."""
    time.sleep(1)

    response = session.get(record["source_url"], timeout=(10, 30))
    response.raise_for_status()

    content_type = response.headers.get("Content-Type", "")
    if "text/html" not in content_type.lower():
        raise ValueError(f"Expected HTML, received: {content_type}")
    if not response.content:
        raise ValueError("The server returned an empty HTML response.")

    retrieved_at = datetime.now(timezone.utc)
    content_hash = sha256_hex(response.content)
    filename = (
        f"{record['snapshot_date']}_"
        f"{record['page_id']}_"
        f"{content_hash[:12]}.html"
    )
    output_path = output_directory / filename

    # Preserve any existing file whose contents differ from the new response.
    if output_path.exists():
        if output_path.read_bytes() != response.content:
            retrieval_id = retrieved_at.strftime("%Y%m%dT%H%M%S%fZ")
            output_path = output_directory / (
                f"{record['snapshot_date']}_"
                f"{record['page_id']}_"
                f"{content_hash[:12]}_"
                f"{retrieval_id}.html"
            )

    # Identical bytes already on disk are not rewritten, so the DVC-tracked
    # folder only changes when AHS serves different content.
    if not output_path.exists():
        with output_path.open("xb") as file:
            file.write(response.content)

    return {
        "snapshot_date": record["snapshot_date"],
        "source_url": record["source_url"],
        "final_url": response.url,
        "retrieved_at_utc": retrieved_at.isoformat(),
        "http_status": response.status_code,
        "local_path": relative_path(output_path),
        "sha256": content_hash,
        "bytes": len(response.content),
        "outcome": "downloaded",
        "error": "",
        **header_values(response),
    }


def check_manifest_header(manifest_path):
    """Stop if an existing manifest was written with different columns.

    Appending rows under a header with different columns would misalign the
    CSV, so a schema change needs a new manifest file instead.
    """
    if not manifest_path.exists() or manifest_path.stat().st_size == 0:
        return

    with manifest_path.open("r", newline="", encoding="utf-8") as file:
        existing_fields = next(csv.reader(file), [])

    if existing_fields != MANIFEST_FIELDS:
        raise ValueError(
            f"{relative_path(manifest_path)} has columns {existing_fields}, "
            f"expected {MANIFEST_FIELDS}. Start a new manifest file."
        )


def append_manifest(metadata, manifest_path):
    """Append one successful or failed download record."""
    needs_header = (
        not manifest_path.exists()
        or manifest_path.stat().st_size == 0
    )

    with manifest_path.open("a", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=MANIFEST_FIELDS)
        if needs_header:
            writer.writeheader()
        writer.writerow(metadata)


def log_failed_download(record, error, manifest_path):
    """Record a failed request or response-validation failure."""
    metadata = {field: "" for field in MANIFEST_FIELDS}
    metadata.update({
        "snapshot_date": record["snapshot_date"],
        "source_url": record["source_url"],
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "outcome": "failed",
        "error": f"{type(error).__name__}: {error}",
    })

    response = getattr(error, "response", None)
    if response is not None:
        metadata["http_status"] = response.status_code
        metadata["final_url"] = response.url
        metadata.update(header_values(response))

    append_manifest(metadata, manifest_path)


def load_completed_downloads(manifest_path):
    """Read the latest successful download record for each URL."""
    completed = {}
    if not manifest_path.exists():
        return completed

    with manifest_path.open("r", newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            if row["outcome"] == "downloaded":
                completed[row["source_url"]] = row

    return completed


def is_verified_download(record, completed):
    """Check that a saved file exists and matches its recorded hash."""
    previous_download = completed.get(record["source_url"])
    if previous_download is None:
        return False

    saved_path = PROJECT_DIR / previous_download["local_path"]
    if not saved_path.is_file():
        return False

    return sha256_hex(saved_path.read_bytes()) == previous_download["sha256"]


def save_index_if_changed(index_bytes, run_id):
    """Save the index page and link inventory only when the index changed.

    Returns True when a new index was saved, False when it matched the most
    recent saved copy byte for byte.
    """
    previous_index = latest_saved_index()
    if previous_index is not None:
        if sha256_hex(previous_index.read_bytes()) == sha256_hex(index_bytes):
            print(
                "Index unchanged since "
                f"{relative_path(previous_index)}; no new copy saved."
            )
            return False

    index_path = INDEX_DIR / f"archive_index_{run_id}.html"
    index_path.write_bytes(index_bytes)
    print(f"Saved new index to: {relative_path(index_path)}")
    return True


def main():
    for directory in [INDEX_DIR, SNAPSHOT_DIR, PROVENANCE_DIR]:
        directory.mkdir(parents=True, exist_ok=True)

    check_manifest_header(MANIFEST_PATH)

    with create_session() as session:
        # Retrieve the index on every run so new links can be discovered.
        response = session.get(ARCHIVE_URL, timeout=(10, 30))
        response.raise_for_status()

        retrieved_at = datetime.now(timezone.utc)
        run_id = retrieved_at.strftime("%Y%m%dT%H%M%S%fZ")

        snapshots = discover_snapshots(response.content)
        if not snapshots:
            raise ValueError("No dated snapshot links were found.")

        snapshots.sort(
            key=lambda record: record["snapshot_date"], reverse=True)
        dates = [record["snapshot_date"] for record in snapshots]
        print(f"Found {len(snapshots)} snapshot links, {min(dates)} to {max(dates)}.")

        # Downloads still run when the index is unchanged, so earlier failures
        # are retried and every snapshot is re-verified against the manifest.
        index_saved = save_index_if_changed(response.content, run_id)
        if index_saved:
            inventory_path = PROVENANCE_DIR / f"archive_links_{run_id}.csv"
            write_link_inventory(snapshots, inventory_path)
            print(f"Saved link inventory to: {relative_path(inventory_path)}")

        completed = load_completed_downloads(MANIFEST_PATH)

        downloaded = 0
        skipped = 0
        failed = 0

        for record in snapshots:
            if is_verified_download(record, completed):
                skipped += 1
                continue

            print(f"Downloading: {record['source_url']}", flush=True)

            try:
                download_metadata = download_snapshot(
                    session,
                    record,
                    SNAPSHOT_DIR,
                )
            except (requests.RequestException, ValueError) as error:
                log_failed_download(record, error, MANIFEST_PATH)
                failed += 1
                print(f"Failed: {record['snapshot_date']} - {error}")

                # Stop if access is denied or rate limiting persists.
                error_response = getattr(error, "response", None)
                if error_response is not None:
                    if error_response.status_code in {403, 429}:
                        print("Collection stopped. Inspect the server response.")
                        raise

                continue

            # These lines run only after a successful download.
            append_manifest(download_metadata, MANIFEST_PATH)
            completed[record["source_url"]] = download_metadata
            downloaded += 1

        r.title("collect_ahs", "every dated snapshot of the AHS service disruption archive")

        r.section("Archive index")
        r.line(ARCHIVE_URL)
        r.line("snapshot links found", len(snapshots))
        r.line("earliest", min(dates))
        r.line("latest", max(dates))
        r.line("index changed since last run", "yes" if index_saved else "no")

        r.section("Downloads")
        r.line("new pages downloaded", downloaded)
        r.line("already saved and verified", skipped, "sha256 matches the manifest")
        r.line("failed", failed, "logged in the manifest; rerun to retry" if failed else "")

        r.section("Written")
        r.line(relative_path(SNAPSHOT_DIR), note="raw HTML, never edited")
        r.line(relative_path(MANIFEST_PATH), note="one row per download attempt")
        print()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped by user. Restart to resume verified downloads.")
        raise SystemExit(130)
