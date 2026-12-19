"""Build the local validation map, then verify one standard car route.

Run .venv/bin/python scripts/build_valhalla.py after installing pyvalhalla
and placing both dated Geofabrik files in data/interim/valhalla/ (or --inputs).
No downloads, live traffic, external routing calls or notice data.
"""
import argparse
import csv
from hashlib import file_digest
from importlib.metadata import PackageNotFoundError, version
import json
from math import isfinite
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import report as log

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "data/interim/valhalla"
PBF = ("alberta-261214.osm.pbf", "saskatchewan-261214.osm.pbf")
VERSION = "3.9.3"
PROVENANCE = ROOT / "provenance/valhalla_inputs.csv"


def inputs(folder):
    issues = []
    try:
        installed = version("pyvalhalla")
    except PackageNotFoundError:
        installed = "missing"
    if installed != VERSION:
        issues.append(
            f"pyvalhalla=={VERSION} required in {sys.executable} (found {installed})")
    paths = [folder.resolve() / name for name in PBF]
    for path in paths:
        if not path.is_file():
            issues.append(f"Missing {path}")
        else:
            with path.open("rb") as f:
                if b"OSMHeader" not in f.read(128):
                    issues.append(f"Invalid OSM PBF header in {path}")
    if issues:
        raise SystemExit("\n".join(issues))
    hashes = {}
    for path in paths:
        with path.open("rb") as f:
            hashes[path.name] = file_digest(f, "sha256").hexdigest()
    with PROVENANCE.open(newline="") as f:
        expected = {row["filename"]: row["sha256"]
                    for row in csv.DictReader(f)}
    if hashes != expected:
        raise SystemExit(
            "Map files do not match the recorded December 14 SHA-256 hashes.")
    return paths, {"pyvalhalla": VERSION, "sha256": hashes}


def point(file, column, key):
    with (ROOT / file).open(newline="") as f:
        row = next(r for r in csv.DictReader(f) if r[column] == key)
    return {"lat": float(row["latitude"]), "lon": float(row["longitude"])}


def one_trip(actor):
    # A check of the installation only. No model time or agreement score is computed.
    request = {"locations": [
        point("data/interim/origins/origins.csv", "da_id", "48120258"),
        point("data/curated/eds.csv", "ed_id", "ED068"),
    ], "costing": "auto", "units": "kilometers"}
    summary = actor.route(request)["trip"]["summary"]
    seconds, km = float(summary["time"]), float(summary["length"])
    if not all(isfinite(x) and x > 0 for x in (seconds, km)):
        raise ValueError("Local route has no usable time or distance")
    return {"da_id": "48120258", "ed_id": "ED068", "request": request,
            "elapsed_seconds": seconds, "distance_km": km}


def run_builder(command, config_path, paths):
    # pyvalhalla checks PATH even when invoked with the venv's Python by full path.
    env = os.environ.copy()
    env["PATH"] = str(Path(sys.executable).parent) + \
        os.pathsep + env.get("PATH", "")
    subprocess.run([sys.executable, "-m", "valhalla", command, "-c", str(config_path),
                    *map(str, paths)], check=True, cwd=config_path.parent, env=env)


def build(paths, manifest, work=WORK):
    from valhalla import Actor, get_config

    work.mkdir(parents=True, exist_ok=True)
    marker = work / "verified.json"
    if marker.exists():
        saved = json.loads(marker.read_text())
        if saved["inputs"] != manifest:
            raise SystemExit(
                "Inputs differ from the verified build. Preserve it and use a new --work folder.")
        config_path = work / saved["config"]
    else:
        log.step("No finished map found, so building one (about a minute)")
        # A failed build cannot invalidate a previous graph or be mistaken for a good graph.
        folder = Path(tempfile.mkdtemp(dir=work, prefix="graph-"))
        tiles = folder / "tiles"
        tiles.mkdir()
        config = get_config(tile_dir=str(tiles), tile_extract="")
        config["mjolnir"]["concurrency"] = 2
        config["mjolnir"]["traffic_extract"] = ""
        config["mjolnir"]["admin"] = str(folder / "admin.sqlite")
        config["mjolnir"]["timezone"] = ""
        config["mjolnir"]["transit_dir"] = str(folder / "transit")
        config_path = folder / "valhalla.json"
        config_path.write_text(json.dumps(config, indent=2))
        log.step("Step 1 of 2: province and country boundaries")
        run_builder("valhalla_build_admins", config_path, paths)
        log.step("Step 2 of 2: road tiles (the slowest step)")
        run_builder("valhalla_build_tiles", config_path, paths)
    log.step("Testing the map with one trip")
    trip = one_trip(Actor(str(config_path)))
    if not marker.exists():
        with marker.open("x") as f:
            json.dump({"inputs": manifest, "config": str(config_path.relative_to(work)),
                       "check_trip": trip}, f, indent=2)
    return trip


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, default=WORK)
    parser.add_argument("--work", type=Path, default=WORK)
    args = parser.parse_args()
    log.start("build_valhalla", "Build the separate Valhalla road map used for validation.")
    log.step("Checking the two OpenStreetMap files against their recorded hashes")
    result = build(*inputs(args.inputs), work=args.work.resolve())
    print(
        f"Smoky Lake to Redwater: {result['elapsed_seconds']/60:.2f} min, {result['distance_km']:.2f} km")
