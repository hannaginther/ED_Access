"""Give every RNF road class a travel speed, measured from the TomTom July 2026 reports.

How (A4 U2: one speed per road class, informed by TomTom observations):
  1. read the 19 TomTom area reports (AB1-AB18, A19); count a segment once if two areas
     overlap; keep segments with a positive harmonic
     speed, travel time and sample size (same rule as the Consort pilot in A4)
  2. match each TomTom segment to the nearest RNF road at the segment's midpoint;
     only matches within MATCH_M metres count (match rates at 10 / 20 / 40 m are reported
     so the choice can be checked)
  3. per RNF class: distance-weighted median speed and quartiles of the matched segments
  4. classes with fewer than MIN_SEGMENTS matched segments take the median speed of their
     RNF rank instead (flagged)

Checks printed in the summary:
  - match quality: share of matches whose street names agree (where both have a name)
  - class correspondence: TomTom FRC x RNF class, matched km (A4 feedback: establish
    road-class correspondence before fixing the sensitivity values)
  - the Consort pilot numbers in A4 (2,211 segments, median 64.3, IQR 52.2-75.3) are
    reproduced from the pilot report, and compared with the class-22 distribution

The pilot report is used for that check only; speeds come from the 19 area reports.

    Reads:   data/raw/traffic/tomtom_alberta_2026-07/*_A*.json      19 area reports
             data/raw/traffic/tomtom_consort_pilot/*.json            Consort pilot (check only)
             data/interim/network/edges.gpkg                         RNF road segments
    Writes:  data/interim/network/class_speeds.csv     one row per (class, rank) in the
                                                       network: the speed used for routing
             results/speeds/class_summary.csv          speed distribution per class
             results/speeds/class_rank_speeds.csv      speeds by class and rank (diagnostic)
             results/speeds/frc_by_class_km.csv        TomTom FRC x RNF class, matched km
             results/speeds/match_rates.csv            matched share of km at 10 / 20 / 40 m

Run from the project folder (a few minutes; the two big reports are ~250 MB each):
    python scripts/build_speeds.py
"""

import json
import re
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

import report as r
import step_figures as fig


AREA_REPORTS = sorted(Path("data/raw/traffic/tomtom_alberta_2026-07").glob("*_results_A*.json"))
PILOT_REPORT = next(Path("data/raw/traffic/tomtom_consort_pilot").glob("*.json"))
EDGES_GPKG = "data/interim/network/edges.gpkg"
SPEEDS_CSV = Path("data/interim/network/class_speeds.csv")
RESULTS_DIR = Path("results/speeds")

CRS = "EPSG:3347"            # same projection as the road network, metres
MATCH_M = 20                 # TomTom midpoint must be this close to an RNF road
CHECK_DISTANCES_M = [10, 20, 40]
MIN_SEGMENTS = 100           # classes with fewer matched segments take their rank's speed

CLASS_NAMES = {10: "Highway", 11: "Expressway", 12: "Primary highway", 13: "Secondary highway",
               20: "Road", 21: "Arterial", 22: "Collector", 23: "Local", 24: "Alley / lane",
               25: "Ramp", 26: "Reserve / trail", 29: "Strata", 80: "Bridge / tunnel",
               90: "Unknown"}

# A4 pilot filter (Assignment 4, Q7B): FRC 6, speed limit 80, range / township roads
PILOT_NAME = re.compile(r"^(Range Road|Township Road)\b")


# ---------------------------------------------------------------------------
# Reading TomTom
# ---------------------------------------------------------------------------

def read_report(path):
    """One row per TomTom segment: ids, class, limit, name, length, speeds, midpoint."""
    with open(path) as f:
        data = json.load(f)
    rows = []
    for seg in data["network"]["segmentResults"]:
        result = seg["segmentTimeResults"][0]
        line = shapely.LineString([(p["longitude"], p["latitude"]) for p in seg["shape"]])
        rows.append({
            "segment_id": seg["segmentId"],
            "frc": seg["frc"],
            "speed_limit": seg["speedLimit"],
            "street_name": seg.get("streetName"),
            "distance_m": seg["distance"],
            "hvg_speed": result["harmonicAverageSpeed"],
            "travel_time_s": result["averageTravelTime"],
            "sample_size": result["normalizedSampleSize"],
            "geometry": line,
        })
    segments = gpd.GeoDataFrame(rows, crs="EPSG:4326")
    segments["report"] = data["jobName"]
    return segments, data["dateRanges"][0], data["network"]["mapsVersions"][0]


def valid(segments):
    """Same rule as the A4 pilot: positive harmonic speed, travel time and sample size."""
    return ((segments["hvg_speed"] > 0) & (segments["travel_time_s"] > 0)
            & (segments["sample_size"] > 0))


def midpoints(segments):
    """Midpoint of each segment, measured along the line, in the network projection."""
    projected = segments.geometry.to_crs(CRS)
    return gpd.GeoDataFrame(segments.drop(columns="geometry"),
                            geometry=projected.interpolate(0.5, normalized=True), crs=CRS)


# ---------------------------------------------------------------------------
# Matching to RNF
# ---------------------------------------------------------------------------

def load_edges():
    edges = pyogrio.read_dataframe(
        EDGES_GPKG, columns=["ngd_uid", "name", "type", "rnf_class", "rnf_rank"])
    return edges


def match(points, edges):
    """Nearest RNF road (within the largest check distance) for every TomTom midpoint."""
    matched = gpd.sjoin_nearest(points, edges, how="left",
                                max_distance=max(CHECK_DISTANCES_M), distance_col="match_m")
    # a midpoint exactly between two roads matches both: keep one
    matched = matched[~matched.index.duplicated(keep="first")]
    return matched.drop(columns="index_right")


def same_name(tomtom, rnf_name, rnf_type):
    """True if the RNF street name appears in the TomTom name (case and spacing ignored)."""
    def clean(s):
        return re.sub(r"\s+", " ", str(s)).strip().lower()
    if pd.isna(tomtom) or pd.isna(rnf_name):
        return np.nan
    t, n = clean(tomtom), clean(rnf_name)
    return n in t or (not pd.isna(rnf_type) and clean(f"{rnf_name} {rnf_type}") in t)


# ---------------------------------------------------------------------------
# Speeds
# ---------------------------------------------------------------------------

def weighted_quantiles(values, weights, qs):
    """Quantiles of `values`, each value counted in proportion to its weight (km)."""
    order = np.argsort(values)
    values, weights = np.asarray(values)[order], np.asarray(weights)[order]
    cum = np.cumsum(weights) / weights.sum()
    return [values[np.searchsorted(cum, q)] for q in qs]


def speed_summary(df, by):
    """Distance-weighted median and quartiles of harmonic speed, per group."""
    rows = []
    for key, g in df.groupby(by):
        p25, p50, p75 = weighted_quantiles(g["hvg_speed"], g["distance_m"], [0.25, 0.5, 0.75])
        # space-mean speed: total distance / total time (what a whole trip on the class sees)
        space_mean = g["distance_m"].sum() / (g["distance_m"] / g["hvg_speed"]).sum()
        rows.append({**dict(zip(by, key if isinstance(key, tuple) else (key,))),
                     "segments": len(g), "km": round(g["distance_m"].sum() / 1000, 1),
                     "p25": p25, "median": p50, "p75": p75,
                     "space_mean": round(space_mean, 1)})
    return pd.DataFrame(rows)


def class_speeds(matched, edges):
    """Speed for every (class, rank) pair in the network.

    A class with at least MIN_SEGMENTS matched segments gets its own median, the same for
    every rank (A4 U2: one speed per class). A thinner class (e.g. 13 secondary highway,
    80 bridge, 90 unknown) gets the median of all matched roads of the same RANK, because
    rank says how important the road is whatever its class (a rank-2 bridge is on a highway).
    """
    by_class = speed_summary(matched, ["rnf_class"]).set_index("rnf_class")
    by_rank = speed_summary(matched, ["rnf_rank"]).set_index("rnf_rank")

    pairs = edges[["rnf_class", "rnf_rank"]].drop_duplicates().sort_values(
        ["rnf_class", "rnf_rank"]).reset_index(drop=True)
    pairs["name"] = pairs["rnf_class"].map(CLASS_NAMES)
    own = pairs["rnf_class"].map(by_class["segments"]).fillna(0) >= MIN_SEGMENTS
    pairs["source"] = np.where(own, "class median", "rank median (thin class)")
    pairs["speed_kmh"] = np.where(own, pairs["rnf_class"].map(by_class["median"]),
                                  pairs["rnf_rank"].map(by_rank["median"]))
    return pairs, by_class.reset_index(), by_rank.reset_index()


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def pilot_check(edges):
    """Reproduce the A4 Consort numbers, and match the same pilot segments to RNF."""
    pilot, _, _ = read_report(PILOT_REPORT)
    subset = pilot[(pilot["frc"] == 6) & (pilot["speed_limit"] == 80)
                   & pilot["street_name"].fillna("").str.match(PILOT_NAME)]
    positive = subset[valid(subset)]
    speeds = positive["hvg_speed"].to_numpy()
    a4 = {"subset segments": len(subset), "positive observations": len(positive),
          "median": np.median(speeds), "p25": np.percentile(speeds, 25),
          "p75": np.percentile(speeds, 75)}

    pilot_matched = match(midpoints(positive), edges)
    pilot_matched = pilot_matched[pilot_matched["match_m"] <= MATCH_M]
    classes = (pilot_matched.groupby("rnf_class")["distance_m"].sum() / 1000).round(1)
    return a4, classes


def report(segments, kept, matched, speeds, by_class, by_rank, by_class_rank, frc_table,
           rates, names, a4, pilot_classes, period, maps):
    r.title("build_speeds", "one travel speed per RNF road class from TomTom July 2026")

    r.section("Inputs")
    r.line("area reports", len(AREA_REPORTS), "AB1-AB18 and A19")
    r.line("period", f"{period['from']} to {period['to']}", "all days, all hours")
    r.line("TomTom map", maps)
    r.line("segments", len(segments), f"{segments['distance_m'].sum() / 1000:,.0f} km")
    r.line("kept (positive speed, time, sample size)", len(kept),
           f"{kept['distance_m'].sum() / 1000:,.0f} km; same rule as the A4 pilot")

    r.section("Match to RNF (midpoint to nearest road)")
    r.table(rates)
    r.line("used", f"<= {MATCH_M} m", f"{len(matched):,} segments")
    r.line("street names agree", f"{names['agree']:.1%}",
           f"of {names['n']:,} matches where both have a name")

    r.section("TomTom FRC x RNF class, matched km")
    r.table(frc_table)

    r.section("Matched speeds per RNF class (km/h, distance-weighted)")
    show = by_class.copy()
    show.insert(1, "name", show["rnf_class"].map(CLASS_NAMES))
    r.table(show, left=["name"])

    r.section("Matched speeds per RNF rank (used for thin classes)")
    r.table(by_rank)

    r.section("Speed used for routing, per class and rank (km/h)")
    r.table(speeds, left=["name", "source"])

    r.section("Speed by class and rank (diagnostic: variation within a class, not used)")
    r.table(by_class_rank[by_class_rank["segments"] >= MIN_SEGMENTS])

    r.section("Check: A4 Consort pilot numbers")
    r.line("FRC 6, limit 80, range/township", a4["subset segments"], "A4: 2,921")
    r.line("positive observations", a4["positive observations"], "A4: 2,211")
    r.line("median / p25 / p75",
           f"{a4['median']:.1f} / {a4['p25']:.1f} / {a4['p75']:.1f}", "A4: 64.3 / 52.2 / 75.3")
    r.line("pilot segments matched, by RNF class (km)")
    r.table(pilot_classes.rename("km").reset_index())
    c22 = by_class.set_index("rnf_class").loc[22]
    r.line("class 22, all areas", f"{c22['median']:.1f}",
           f"p25 {c22['p25']:.1f}, p75 {c22['p75']:.1f}, {c22['km']:,.0f} km")

    print(f"\nWrote {SPEEDS_CSV}  ({len(speeds)} class-rank pairs)")
    print(f"Wrote {RESULTS_DIR}/class_summary.csv, class_rank_speeds.csv, frc_by_class_km.csv, "
          "match_rates.csv")


def show_steps(points, edges, rates, speeds, by_class):
    """Quick-look figures: the TomTom speeds, the match to RNF, and speed by road class."""
    at = points.geometry.to_crs("EPSG:4326")
    main_roads = edges[edges["rnf_class"].isin([10, 12, 21, 22])]
    fig.map_figure("build_speeds", "01_tomtom_speeds", "TomTom speeds matched to the road network",
                   layers=[{"df": pd.DataFrame({"latitude": at.y, "longitude": at.x}),
                            "values": points["hvg_speed"], "values_label": "Speed (km/h)",
                            "size": 1.5}],
                   roads=[(main_roads.geometry.values, "#c4c4c4", 0.35,
                           "Highways and rural roads with no TomTom measurement")],
                   note="One blue point per measured segment, July 2026. For routing, every road "
                        "uses the median speed of its class.")
    fig.bars("build_speeds", "02_match_distance", [f"within {d} m" for d in rates["within_m"]],
             rates["share_of_km"] * 100, "TomTom road length matched to a network road",
             f"Share of kilometres (%). {MATCH_M} m is the distance used.", fmt="{:.1f}%",
             xlim=(0, 110))
    used = by_class[by_class["segments"] >= MIN_SEGMENTS]
    fig.bars("build_speeds", "03_speed_by_class",
             [f"{c}  {CLASS_NAMES.get(c, '')}" for c in used["rnf_class"]], used["median"],
             "Speed used for each road class", "Median speed, weighted by distance (km/h)",
             fmt="{:.1f}")


def main():
    r.start("build_speeds", "Give each road class a driving speed, measured from TomTom, July 2026.")
    r.step("Loading the road network")
    edges = load_edges()

    r.step(f"Reading {len(AREA_REPORTS)} TomTom area reports (about 3 GB)")
    parts, period, maps = [], None, set()
    for path in AREA_REPORTS:
        segments, period, version = read_report(path)
        maps.add(version)
        parts.append(segments)
        print(f"  read {segments['report'].iat[0]}: {len(segments):,} segments")
    segments = pd.concat(parts, ignore_index=True)
    repeated = segments.duplicated("segment_id")
    segments = segments[~repeated].reset_index(drop=True)
    r.step(f"{int(repeated.sum()):,} segments were in two overlapping areas and are counted once")
    kept = segments[valid(segments)]

    r.step(f"{len(kept):,} of {len(segments):,} segments have a usable speed. "
           "Matching each to its nearest road")
    matched_all = match(midpoints(kept), edges)
    total_km = matched_all["distance_m"].sum()
    rates = pd.DataFrame({
        "within_m": CHECK_DISTANCES_M,
        "segments": [int((matched_all["match_m"] <= d).sum()) for d in CHECK_DISTANCES_M],
        "share_of_km": [round(matched_all.loc[matched_all["match_m"] <= d, "distance_m"].sum()
                              / total_km, 3) for d in CHECK_DISTANCES_M]})
    matched = matched_all[matched_all["match_m"] <= MATCH_M].copy()
    matched["rnf_class"] = matched["rnf_class"].astype(int)
    matched["rnf_rank"] = matched["rnf_rank"].astype(int)

    r.step(f"{len(matched):,} segments lie within {MATCH_M} m of a road. Comparing street names")
    agree = matched.apply(lambda m: same_name(m["street_name"], m["name"], m["type"]), axis=1)
    names = {"n": int(agree.notna().sum()), "agree": agree.dropna().astype(bool).mean()}

    r.step("Calculating the median speed of each road class")
    speeds, by_class, by_rank = class_speeds(matched, edges)
    by_class_rank = speed_summary(matched, ["rnf_class", "rnf_rank"])
    frc_table = (matched.pivot_table(index="frc", columns="rnf_class", values="distance_m",
                                     aggfunc="sum", fill_value=0) / 1000).round().astype(int)
    frc_table = frc_table.reset_index()
    frc_table.columns = [str(c) for c in frc_table.columns]

    r.step("Checking that the Assignment 4 Consort pilot numbers are reproduced")
    a4, pilot_classes = pilot_check(edges)

    r.step("Writing the speed tables")
    SPEEDS_CSV.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    speeds.to_csv(SPEEDS_CSV, index=False)
    by_class.to_csv(RESULTS_DIR / "class_summary.csv", index=False)
    by_class_rank.to_csv(RESULTS_DIR / "class_rank_speeds.csv", index=False)
    frc_table.to_csv(RESULTS_DIR / "frc_by_class_km.csv", index=False)
    rates.to_csv(RESULTS_DIR / "match_rates.csv", index=False)

    r.step("Drawing the quick-look figures")
    show_steps(matched, edges, rates, speeds, by_class)
    report(segments, kept, matched, speeds, by_class, by_rank, by_class_rank, frc_table,
           rates, names, a4, pilot_classes, period, ", ".join(sorted(maps)))


if __name__ == "__main__":
    main()
