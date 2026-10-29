"""Collect archived AHS service disruption pages.

This version runs a three-page pilot: recent, middle, and earliest snapshots.
It preserves original HTML, logs downloads and failures, retries temporary
request failures, and skips saved snapshots whose hashes match the manifest.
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


# Paths are relative to this script. Place it in your ed-access project folder.
PROJECT_DIR = Path(__file__).resolve().parent
INDEX_DIR = PROJECT_DIR / "data" / "raw" / "ahs" / "index"
SNAPSHOT_DIR = PROJECT_DIR / "data" / "raw" / "ahs" / "snapshots"
PROVENANCE_DIR = PROJECT_DIR / "provenance"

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
]


def create_session():
    """Configure the user-agent and retries before making any requests."""
    session = requests.Session()
    session.headers.update({
        "User-Agent": "BMEN642-research-collector/0.1"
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
    content_hash = hashlib.sha256(response.content).hexdigest()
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

    if not output_path.exists():
        with output_path.open("xb") as file:
            file.write(response.content)

    return {
        "snapshot_date": record["snapshot_date"],
        "source_url": record["source_url"],
        "final_url": response.url,
        "retrieved_at_utc": retrieved_at.isoformat(),
        "http_status": response.status_code,
        "local_path": output_path.relative_to(PROJECT_DIR).as_posix(),
        "sha256": content_hash,
        "bytes": len(response.content),
        "outcome": "downloaded",
        "error": "",
    }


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

    current_hash = hashlib.sha256(saved_path.read_bytes()).hexdigest()
    return current_hash == previous_download["sha256"]


def main():
    for directory in [INDEX_DIR, SNAPSHOT_DIR, PROVENANCE_DIR]:
        directory.mkdir(parents=True, exist_ok=True)

    with create_session() as session:
        # Retrieve the index on every run so new links can be discovered.
        response = session.get(ARCHIVE_URL, timeout=(10, 30))
        response.raise_for_status()

        retrieved_at = datetime.now(timezone.utc)
        run_id = retrieved_at.strftime("%Y%m%dT%H%M%S%fZ")
        index_path = INDEX_DIR / f"archive_index_{run_id}.html"
        index_path.write_bytes(response.content)

        snapshots = discover_snapshots(response.content)
        if not snapshots:
            raise ValueError("No dated snapshot links were found.")

        snapshots.sort(
            key=lambda record: record["snapshot_date"], reverse=True)
        print(f"Found {len(snapshots)} unique snapshot links.")
        for snapshot in snapshots[:5]:
            print(snapshot)

        dates = [record["snapshot_date"] for record in snapshots]
        print(f"Earliest snapshot: {min(dates)}")
        print(f"Latest snapshot: {max(dates)}")

        inventory_path = PROVENANCE_DIR / f"archive_links_{run_id}.csv"
        write_link_inventory(snapshots, inventory_path)
        print(f"Saved link inventory to: {inventory_path}")

        manifest_path = PROVENANCE_DIR / "downloads.csv"
        completed = load_completed_downloads(manifest_path)

        # Pilot only: recent, middle, and earliest snapshots.
        pilot_records = [
            snapshots[0],
            snapshots[len(snapshots) // 2],
            snapshots[-1],
        ]

        downloaded = 0
        skipped = 0
        failed = 0

        for record in snapshots:
            if is_verified_download(record, completed):
                print(f"Already saved and verified: {record['snapshot_date']}")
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
                log_failed_download(record, error, manifest_path)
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
            append_manifest(download_metadata, manifest_path)
            completed[record["source_url"]] = download_metadata
            downloaded += 1
            print(f"Saved snapshot to: {download_metadata['local_path']}")

        print(
            f"Collection complete: {downloaded} downloaded, "
            f"{skipped} skipped, {failed} failed."
        )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped by user. Restart to resume verified downloads.")
        raise SystemExit(130)
