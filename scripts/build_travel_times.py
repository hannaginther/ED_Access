"""Road travel time (minutes) from every populated DA to every ED: the reusable time table.

A3 method, part A: compute every origin-to-ED time once, under one fixed set of road speeds;
the nearest-ED step (build_access.py) then reuses this table for every interval.

How:
  1. edge minutes = length / speed of its class (data/interim/network/class_speeds.csv)
  2. routing graph = main connected network only; all roads two-way (build_network.py)
  3. each ED and each DA point is snapped to the nearest point on a main-network road
     (not just the nearest node, so long rural roads are handled fairly). The straight
     line from the point to the road is NOT given a time; its length is kept (snap_m).
  4. one shortest-path search (Dijkstra) from each of the 102 EDs. Roads are two-way, so
     ED-to-DA time = DA-to-ED time, and 102 searches give the whole table
  5. a DA whose nearest road is on a cut-off piece (no road link to the main network) gets
     status no_road_connection and no times (decision D9: never zero, never dropped)

The DA-side snap line does not matter for the response: both trips from a DA (to the
nearest ED and to the nearest open ED) start the same way, so it cancels in the
difference. The ED-side snap lines do not cancel (different EDs); they are reported.

    Reads:   data/interim/network/edges.gpkg        road segments (build_network.py)
             data/interim/network/class_speeds.csv  speed per class and rank (build_speeds.py)
             data/interim/origins/origins.csv       DA points (build_origins.py)
             data/curated/eds.csv                   ED points (build_eds.py)
    Writes:  data/processed/travel_times.csv   one row per DA x ED: da_id, ed_id, minutes
             data/processed/origin_status.csv  one row per DA: status, snap distance, road
             data/processed/ed_snaps.csv       one row per ED: snap distance, road

Run from the project folder (about 2 minutes):
    python scripts/build_travel_times.py
"""

import time
from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import pyogrio

import report as r
import step_figures as fig


EDGES_GPKG = "data/interim/network/edges.gpkg"
SPEEDS_CSV = "data/interim/network/class_speeds.csv"
ORIGINS_CSV = "data/interim/origins/origins.csv"
EDS_CSV = "data/curated/eds.csv"
OUT_DIR = Path("data/processed")
TIMES_CSV = OUT_DIR / "travel_times.csv"
ORIGIN_STATUS_CSV = OUT_DIR / "origin_status.csv"
ED_SNAPS_CSV = OUT_DIR / "ed_snaps.csv"

CRS = "EPSG:3347"   # network projection, metres


# ---------------------------------------------------------------------------
# Network
# ---------------------------------------------------------------------------

def load_edges():
    return pyogrio.read_dataframe(
        EDGES_GPKG, columns=["ngd_uid", "name", "rnf_class", "rnf_rank", "u", "v",
                             "length_m", "main_network"])


def edge_minutes(edges, speeds):
    """Minutes to drive each segment.

    speeds is either a per-segment table (columns ngd_uid, speed_kmh; e.g. the Driver's
    Guide defaults from build_default_speeds.py) or a class table (rnf_class, rnf_rank,
    speed_kmh; e.g. the TomTom speeds from build_speeds.py).
    """
    if "ngd_uid" in speeds.columns:
        lookup = speeds.assign(ngd_uid=speeds["ngd_uid"].astype(str)).set_index("ngd_uid")
        kmh = edges["ngd_uid"].astype(str).map(lookup["speed_kmh"])
    else:
        lookup = speeds.set_index(["rnf_class", "rnf_rank"])["speed_kmh"]
        kmh = pd.MultiIndex.from_frame(edges[["rnf_class", "rnf_rank"]]).map(lookup)
    if np.isnan(np.asarray(kmh, dtype=float)).any():
        raise ValueError("a road segment has no speed")
    return edges["length_m"].to_numpy() / 1000 / np.asarray(kmh, dtype=float) * 60


def build_graph(main):
    """Undirected graph of the main network; where two segments join the same two nodes,
    keep the faster one (shortest paths would use it anyway)."""
    graph = nx.Graph()
    ordered = main.sort_values("minutes", ascending=False)      # fastest added last wins
    graph.add_weighted_edges_from(
        zip(ordered["u"], ordered["v"], ordered["minutes"]), weight="minutes")
    return graph


# ---------------------------------------------------------------------------
# Snapping points onto roads
# ---------------------------------------------------------------------------

def to_points(df):
    return gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df["longitude"], df["latitude"]),
                            crs="EPSG:4326").to_crs(CRS)


def snap(points, roads, id_col):
    """Nearest road for each point, and how far along that road (0 = at u, 1 = at v)."""
    near = gpd.sjoin_nearest(points, roads, distance_col="snap_m").drop_duplicates(id_col)
    lines = roads.geometry.loc[near["index_right"]].to_numpy()
    along = np.array([line.project(pt) for line, pt in zip(lines, near.geometry)])
    near["frac"] = np.where(near["length_m"] > 0, along / near["length_m"], 0.0)
    near["frac"] = near["frac"].clip(0, 1)
    return near.drop(columns="index_right")


# ---------------------------------------------------------------------------
# Travel times
# ---------------------------------------------------------------------------

def times_from_ed(graph, ed):
    """Shortest minutes from one snapped ED to every node of the graph."""
    start = ("ED", ed["ed_id"])
    graph.add_edge(start, ed["u"], minutes=ed["frac"] * ed["minutes"])
    graph.add_edge(start, ed["v"], minutes=(1 - ed["frac"]) * ed["minutes"])
    try:
        return nx.single_source_dijkstra_path_length(graph, start, weight="minutes")
    finally:
        graph.remove_node(start)


def times_to_origins(dist, ed, origins):
    """Minutes from the ED to each snapped DA: reach either end of the DA's road, then
    drive along it to the DA's point. A DA on the ED's own road can also go straight."""
    du = origins["u"].map(dist).to_numpy(dtype=float)
    dv = origins["v"].map(dist).to_numpy(dtype=float)
    frac, minutes = origins["frac"].to_numpy(), origins["minutes"].to_numpy()
    t = np.fmin(du + frac * minutes, dv + (1 - frac) * minutes)
    same_road = (origins["ngd_uid"] == ed["ngd_uid"]).to_numpy()
    direct = np.abs(frac - ed["frac"]) * minutes
    return np.where(same_road, np.fmin(t, direct), t)


def travel_times(speeds, edges=None, origins=None, eds=None):
    """The whole DA x ED table for a given speed table (reused by the sensitivity sweep).

    Returns (times: DataFrame da_id x ed_id of minutes, origin_status, ed_snaps, seconds).
    """
    r.step("Turning road lengths and speeds into driving minutes")
    edges = load_edges() if edges is None else edges.copy()
    edges["minutes"] = edge_minutes(edges, speeds)
    main = edges[edges["main_network"]]
    graph = build_graph(main)

    roads_all = pyogrio.read_dataframe(EDGES_GPKG, columns=["ngd_uid", "main_network"])
    roads_main = roads_all[roads_all["main_network"]].merge(
        main[["ngd_uid", "u", "v", "length_m", "minutes"]], on="ngd_uid")

    origins = pd.read_csv(ORIGINS_CSV) if origins is None else origins
    eds = pd.read_csv(EDS_CSV) if eds is None else eds

    r.step(f"Placing {len(origins):,} origins and {len(eds)} EDs on their nearest road")
    # D9: a DA whose nearest road of any kind is a cut-off piece has no road connection
    nearest_any = gpd.sjoin_nearest(to_points(origins), roads_all[["main_network", "geometry"]],
                                    distance_col="any_road_m").drop_duplicates("da_id")
    connected = nearest_any.set_index("da_id")["main_network"]

    origin_snaps = snap(to_points(origins), roads_main, "da_id")
    origin_snaps["status"] = np.where(origin_snaps["da_id"].map(connected), "ok",
                                      "no_road_connection")
    ok = origin_snaps[origin_snaps["status"] == "ok"]
    ed_snaps = snap(to_points(eds), roads_main, "ed_id")

    r.step(f"Finding the fastest route from each ED to all {len(ok):,} connected origins")
    start = time.perf_counter()
    columns = {}
    for number, (_, ed) in enumerate(ed_snaps.iterrows(), 1):
        dist = times_from_ed(graph, ed)
        columns[ed["ed_id"]] = times_to_origins(dist, ed, ok)
        r.progress(number, len(ed_snaps), f"EDs done (latest: {ed['ed_name']})", every=10)
    seconds = time.perf_counter() - start

    times = pd.DataFrame(columns, index=ok["da_id"].to_numpy())
    times.index.name = "da_id"
    keep = ["da_id", "status", "snap_m", "ngd_uid"]
    return times, origin_snaps[keep], ed_snaps[["ed_id", "ed_name", "snap_m", "ngd_uid"]], seconds


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

def report(times, origin_status, ed_snaps, seconds, n_edges, origins, eds):
    r.title("build_travel_times", "road minutes from every populated DA to every ED")

    r.section("Network and points")
    r.line("main-network segments", n_edges)
    r.line("EDs", len(ed_snaps))
    r.line("DAs", len(origin_status))
    counts = origin_status["status"].value_counts()
    pop = origins.set_index("da_id")["pop2021"]
    for status, n in counts.items():
        people = int(pop.loc[origin_status.loc[origin_status["status"] == status, "da_id"]].sum())
        r.line(f"  {status}", int(n), f"{people:,} people")
    ok = origin_status[origin_status["status"] == "ok"]
    r.line("DA snap distance, median", f"{ok['snap_m'].median():.0f} m",
           "connected DAs; cancels in the additional-minutes response")
    r.line("DA snap distance, max", f"{ok['snap_m'].max():,.0f} m",
           f"{int((ok['snap_m'] > 2000).sum())} DAs > 2 km")
    r.line("ED snap distance, max", f"{ed_snaps['snap_m'].max():.0f} m",
           ed_snaps.loc[ed_snaps["snap_m"].idxmax(), "ed_name"])

    r.section("Feasibility (A3 feedback: can every DA-to-ED time be kept?)")
    r.line("shortest-path searches", len(ed_snaps), "one per ED")
    r.line("search time, total", f"{seconds:.1f} s", f"{seconds / len(ed_snaps):.2f} s per ED")
    r.line("table size", f"{times.size:,}", f"{times.shape[0]:,} DAs x {times.shape[1]} EDs")
    r.line("file size", f"{TIMES_CSV.stat().st_size / 1e6:.1f} MB", str(TIMES_CSV))
    r.line("unreachable pairs", int(np.isinf(times.to_numpy()).sum() + times.isna().sum().sum()))

    r.section("Nearest ED, all EDs open (minutes; population-weighted)")
    nearest = times.min(axis=1)
    w = pop.loc[nearest.index].to_numpy()
    order = np.argsort(nearest.to_numpy())
    cum = np.cumsum(w[order]) / w.sum()
    for q in [0.5, 0.75, 0.9, 0.95, 0.99]:
        r.line(f"  {int(q * 100)}% of people within", f"{nearest.to_numpy()[order][np.searchsorted(cum, q)]:.1f}")
    r.line("  longest", f"{nearest.max():.1f}")
    second = np.sort(times.to_numpy(), axis=1)[:, 1]
    r.line("second-nearest, median DA", f"{np.median(second):.1f}")

    r.section("Spot checks (plausibility only, not validation)")
    names = eds.set_index("ed_id")["ed_name"]
    towns = origins.set_index("da_id")["csd_name"]
    for da in [nearest.idxmin(), nearest.sub(nearest.median()).abs().idxmin(), nearest.idxmax()]:
        ed = times.loc[da].idxmin()
        r.line(f"DA {da} ({towns[da]})", f"{times.loc[da, ed]:.1f}", f"nearest: {names[ed]}")

    print(f"\nWrote {TIMES_CSV}  ({times.size:,} rows)")
    print(f"Wrote {ORIGIN_STATUS_CSV}  ({len(origin_status):,} rows)")
    print(f"Wrote {ED_SNAPS_CSV}  ({len(ed_snaps)} rows)")


def show_steps(times, origins, eds):
    """Quick-look figures: minutes to the nearest ED when every ED is open."""
    nearest = times.min(axis=1).rename("minutes").reset_index().merge(origins, on="da_id")
    fig.map_figure("build_travel_times", "01_minutes_to_nearest_ed",
                   "Driving time to the nearest ED, all EDs open", layers=[
        {"df": nearest, "values": nearest["minutes"], "values_label": "Minutes", "size": 8,
         "vmax": nearest["minutes"].quantile(0.99)},
        {"df": eds, "color": fig.ORANGE, "marker": "+", "size": 45, "label": "ED"}],
        note="One point per origin. The longest 1% of trips share the darkest shade.")
    ordered = nearest.sort_values("minutes")
    share = 100 * ordered["pop2021"].cumsum() / ordered["pop2021"].sum()
    at30 = share[ordered["minutes"] <= 30].iloc[-1]
    fig.line("build_travel_times", "02_people_by_driving_time", ordered["minutes"], share,
             "Share of residents within a given drive of an ED, all EDs open",
             "Minutes to the nearest ED", "Residents (%)",
             notes=[(30, at30, f"{at30:.1f}% within 30 minutes")])


def main():
    r.start("build_travel_times", "Calculate driving minutes from every origin to every ED.")
    r.step("Loading the road network, speeds, origins and EDs")
    speeds = pd.read_csv(SPEEDS_CSV)
    edges = load_edges()
    origins = pd.read_csv(ORIGINS_CSV)
    eds = pd.read_csv(EDS_CSV)

    times, origin_status, ed_snaps, seconds = travel_times(speeds, edges, origins, eds)

    r.step(f"Writing {times.size:,} travel times")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    long = times.stack().rename("minutes").reset_index()
    long.columns = ["da_id", "ed_id", "minutes"]
    long["minutes"] = long["minutes"].round(3)
    long.to_csv(TIMES_CSV, index=False)
    origin_status.round({"snap_m": 1}).to_csv(ORIGIN_STATUS_CSV, index=False)
    ed_snaps.round({"snap_m": 1}).to_csv(ED_SNAPS_CSV, index=False)

    r.step("Drawing the quick-look figures")
    show_steps(times, origins, eds)
    report(times, origin_status, ed_snaps, seconds, int(edges["main_network"].sum()),
           origins, eds)


if __name__ == "__main__":
    main()
