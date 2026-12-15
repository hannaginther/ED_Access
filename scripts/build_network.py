"""Turn the Road Network File into a road graph for routing: nodes and edges.

Decisions come from scripts/explore_roads.ipynb (findings log Q1 to C6):
  - roads: every segment touching Alberta, plus BC / SK / NWT segments within 25 km of an
    Alberta road (Q1: Lloydminster Hospital is on the Saskatchewan side; border trips)
  - drop CLASS 27 (rapid transit busways) and 28 (planned, not built)                  (Q2)
  - keep 26 (reserve / trail), 29 (strata), 90 (unknown): real drivable roads          (Q2)
  - every road can be driven both ways: the file has no one-way information (DIR is the
    direction in the street name)                                                     (Profile)
  - nodes = segment end points; segments that meet share an end point exactly        (Q5)
  - routing uses the main connected network only; the cut-off pieces (Fort Chipewyan,
    Fox Lake, ...) are kept in the file but marked, and reported                      (Q5, C6)
Speeds are NOT set here (build_speeds.py); DAs and EDs are snapped in the routing step.

    Reads:   data/raw/roads/lrnf000r25a_e/lrnf000r25a_e.shp   Road Network File 2025
             data/interim/origins/origins.csv                 DA points (for the check only)
             data/curated/eds.csv                             ED points (for the check only)
    Writes:  data/interim/network/edges.gpkg   one row per road segment: ids, class, rank,
                                               length, from / to node, main network yes/no
             data/interim/network/nodes.csv    one row per node: node_id, x, y (EPSG:3347)

Run from the project folder (about 2 minutes):
    python scripts/build_network.py
"""

from pathlib import Path

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import pyogrio
import shapely

import report as r
import step_figures as fig


RNF_SHP = "data/raw/roads/lrnf000r25a_e/lrnf000r25a_e.shp"
ORIGINS_CSV = "data/interim/origins/origins.csv"
EDS_CSV = "data/curated/eds.csv"
NETWORK_DIR = Path("data/interim/network")
EDGES_GPKG = NETWORK_DIR / "edges.gpkg"
NODES_CSV = NETWORK_DIR / "nodes.csv"

CRS = "EPSG:3347"            # the road file's own projection (Statistics Canada Lambert), metres
ALBERTA = "48"
NEIGHBOURS = ["59", "47", "61"]   # British Columbia, Saskatchewan, Northwest Territories
BUFFER_M = 25_000            # neighbour roads kept within this distance of an Alberta road
DROP_CLASSES = [27, 28]      # rapid transit, planned
NODE_PRECISION_M = 0.01      # end points are matched to the centimetre (exact in this file)

COLUMNS = ["NGD_UID", "NAME", "TYPE", "CLASS", "RANK", "PRUID_L", "PRUID_R",
           "CSDNAME_L", "CSDNAME_R"]

CLASS_NAMES = {10: "Highway", 11: "Expressway", 12: "Primary highway", 13: "Secondary highway",
               20: "Road", 21: "Arterial", 22: "Collector", 23: "Local", 24: "Alley / lane",
               25: "Ramp", 26: "Reserve / trail", 29: "Strata", 80: "Bridge / tunnel",
               90: "Unknown"}


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------

def load_roads():
    """Alberta roads plus neighbour roads within BUFFER_M of an Alberta road."""
    alberta = pyogrio.read_dataframe(
        RNF_SHP, columns=COLUMNS,
        where=f"PRUID_L = '{ALBERTA}' OR PRUID_R = '{ALBERTA}'")

    in_list = ", ".join(f"'{p}'" for p in NEIGHBOURS)
    neighbours = pyogrio.read_dataframe(
        RNF_SHP, columns=COLUMNS,
        where=f"(PRUID_L IN ({in_list}) OR PRUID_R IN ({in_list})) "
              f"AND PRUID_L <> '{ALBERTA}' AND PRUID_R <> '{ALBERTA}'")

    # keep a neighbour segment if any Alberta segment is within BUFFER_M of it
    tree = shapely.STRtree(alberta.geometry.values)
    pairs = tree.query(neighbours.geometry.values, predicate="dwithin", distance=BUFFER_M)
    near = np.unique(pairs[0])
    neighbours = neighbours.iloc[near]

    roads = pd.concat([alberta, neighbours], ignore_index=True)
    roads["CLASS"] = roads["CLASS"].astype(int)
    roads["RANK"] = roads["RANK"].astype(int)
    roads["province"] = np.where((roads["PRUID_L"] == ALBERTA) | (roads["PRUID_R"] == ALBERTA),
                                 "AB", roads["PRUID_L"].map({"59": "BC", "47": "SK", "61": "NT"}))
    return roads, len(alberta), len(neighbours)


def drop_classes(roads):
    keep = ~roads["CLASS"].isin(DROP_CLASSES)
    return roads[keep].reset_index(drop=True), roads[~keep]


def add_nodes(roads):
    """Give every segment a from-node and a to-node (its two end points).

    End points that are the same to the centimetre get the same node id.
    Returns (roads with u / v columns, nodes table).
    """
    coords = shapely.get_coordinates(roads.geometry.values, return_index=True)
    points, segment = coords[0], coords[1]
    first = np.r_[0, np.flatnonzero(np.diff(segment)) + 1]      # first point of each segment
    last = np.r_[first[1:] - 1, len(segment) - 1]                 # last point of each segment

    ends = np.vstack([points[first], points[last]])
    keys = np.round(ends / NODE_PRECISION_M).astype(np.int64)
    unique_keys, node_of_end = np.unique(keys, axis=0, return_inverse=True)

    n = len(roads)
    roads = roads.copy()
    roads["u"] = node_of_end[:n]
    roads["v"] = node_of_end[n:]
    nodes = pd.DataFrame({"node_id": np.arange(len(unique_keys)),
                          "x": unique_keys[:, 0] * NODE_PRECISION_M,
                          "y": unique_keys[:, 1] * NODE_PRECISION_M})
    return roads, nodes


def mark_main_network(roads):
    """Mark the segments in the largest connected piece; number the pieces by size."""
    graph = nx.Graph()
    graph.add_edges_from(zip(roads["u"], roads["v"]))
    pieces = sorted(nx.connected_components(graph), key=len, reverse=True)

    piece_of_node = {}
    for number, nodes in enumerate(pieces):
        for node in nodes:
            piece_of_node[node] = number

    roads = roads.copy()
    roads["piece"] = roads["u"].map(piece_of_node)
    roads["main_network"] = roads["piece"] == 0
    return roads


def people_off_network(roads):
    """DAs and EDs whose nearest road is NOT on the main network (no road access)."""
    origins = pd.read_csv(ORIGINS_CSV)
    origins = gpd.GeoDataFrame(origins, geometry=gpd.points_from_xy(
        origins["longitude"], origins["latitude"]), crs="EPSG:4326").to_crs(CRS)
    eds = pd.read_csv(EDS_CSV)
    eds = gpd.GeoDataFrame(eds, geometry=gpd.points_from_xy(
        eds["longitude"], eds["latitude"]), crs="EPSG:4326").to_crs(CRS)

    lines = roads[["piece", "main_network", "geometry"]]
    da = gpd.sjoin_nearest(origins, lines, distance_col="road_m").drop_duplicates("da_id")
    ed = gpd.sjoin_nearest(eds, lines, distance_col="road_m").drop_duplicates("ed_id")

    # distance from each off-network DA to the main network (a gap, or really no road?)
    off = da[~da["main_network"]].copy()
    if len(off):
        main = lines[lines["main_network"]]
        off = gpd.sjoin_nearest(off.drop(columns=["index_right"]), main[["geometry"]],
                                distance_col="to_main_m").drop_duplicates("da_id")
    return da, ed, off


def write_outputs(roads, nodes):
    NETWORK_DIR.mkdir(parents=True, exist_ok=True)
    roads["length_m"] = roads.geometry.length.round(2)
    out = roads[["NGD_UID", "NAME", "TYPE", "CLASS", "RANK", "province", "CSDNAME_L",
                 "u", "v", "length_m", "piece", "main_network", "geometry"]]
    out = out.rename(columns={"NGD_UID": "ngd_uid", "NAME": "name", "TYPE": "type",
                              "CLASS": "rnf_class", "RANK": "rnf_rank", "CSDNAME_L": "csd_name"})
    pyogrio.write_dataframe(out, EDGES_GPKG, layer="edges")
    nodes.to_csv(NODES_CSV, index=False)
    return out


def report(roads, nodes, n_alberta, n_neighbours, dropped, da, ed, off):
    r.title("build_network", "road graph for routing (nodes + edges), Alberta + 25 km border")

    r.section("Inputs")
    r.line(RNF_SHP, note="Road Network File 2025")
    r.line("Alberta segments", n_alberta, "touching Alberta on either side")
    r.line("neighbour segments", n_neighbours, f"BC / SK / NWT within {BUFFER_M // 1000} km")
    r.line("dropped (class 27, 28)", len(dropped), "rapid transit, planned")

    r.section("Network")
    main = roads[roads["main_network"]]
    r.line("segments", len(roads))
    r.line("nodes", len(nodes))
    r.line("km", int(roads["length_m"].sum() / 1000))
    r.line("main network km", int(main["length_m"].sum() / 1000),
           f"{main['length_m'].sum() / roads['length_m'].sum():.1%} of all km")
    r.line("cut-off pieces", int(roads["piece"].nunique() - 1),
           f"{int(roads.loc[~roads['main_network'], 'length_m'].sum() / 1000)} km")
    dead_ends = (pd.concat([roads["u"], roads["v"]]).value_counts() == 1).sum()
    r.line("dead-end nodes", int(dead_ends), f"{dead_ends / len(nodes):.0%} of nodes")

    r.section("Main network by class")
    by_class = main.groupby("rnf_class").agg(segments=("ngd_uid", "size"),
                                             km=("length_m", "sum")).reset_index()
    by_class["km"] = (by_class["km"] / 1000).round().astype(int)
    by_class["name"] = by_class["rnf_class"].map(CLASS_NAMES).fillna("")
    r.table(by_class[["rnf_class", "name", "segments", "km"]], left=["name"])

    r.section("Main network by province")
    by_province = main.groupby("province").agg(km=("length_m", "sum")).reset_index()
    by_province["km"] = (by_province["km"] / 1000).round().astype(int)
    r.table(by_province, left=["province"])

    r.section("Check: can DAs and EDs reach the main network?")
    r.line("DAs nearest to a main road", int(da["main_network"].sum()), f"of {len(da):,}")
    r.line("DA distance to road, median", f"{da['road_m'].median():.0f} m")
    r.line("DAs > 2 km from any road", int((da["road_m"] > 2000).sum()))
    r.line("EDs nearest to a main road", int(ed["main_network"].sum()), f"of {len(ed):,}")
    r.line("ED distance to road, max", f"{ed['road_m'].max():.0f} m",
           ed.loc[ed["road_m"].idxmax(), "ed_name"])
    if len(off):
        r.line("DAs on cut-off pieces", len(off), f"{int(off['pop2021'].sum()):,} people")
        off = off.sort_values("pop2021", ascending=False)
        off["to_main_km"] = (off["to_main_m"] / 1000).round(1)
        r.table(off[["da_id", "csd_name", "pop2021", "piece", "to_main_km"]],
                left=["csd_name"])

    print(f"\nWrote {EDGES_GPKG}  ({len(roads):,} segments, layer 'edges')")
    print(f"Wrote {NODES_CSV}  ({len(nodes):,} nodes)")


def show_steps(roads, off):
    """Quick-look figures: the roads used for routing, and how much road each class has."""
    main = roads[roads["main_network"]]
    highways = main[main["rnf_class"].between(10, 13)]
    others = main[main["rnf_class"].isin([21, 22])]
    fig.map_figure("build_network", "01_road_network", "Roads used for routing", layers=[
        {"df": off, "color": fig.ORANGE, "size": 34,
         "label": f"Origins with no road link ({len(off)})"}] if len(off) else [], roads=[
        (others.geometry.values, "#9dc8f7", 0.3, "Arterial and collector (classes 21, 22)"),
        (highways.geometry.values, "#0e3d7e", 0.9, "Highways (classes 10 to 13)")],
        note="Local streets are used for routing too, but are left off this map.")
    km = main.groupby("rnf_class")["length_m"].sum().div(1000).sort_values(ascending=False)
    fig.bars("build_network", "02_km_by_class",
             [f"{c}  {CLASS_NAMES.get(c, '')}" for c in km.index], km,
             "Length of road in each class, main network", "Kilometres")


def main():
    r.start("build_network", "Turn the Road Network File into a connected road graph for routing.")
    r.step("Reading Alberta roads, plus neighbouring roads within 25 km (the slowest step)")
    roads, n_alberta, n_neighbours = load_roads()
    r.step(f"{len(roads):,} road segments read. Dropping transit and planned roads")
    roads, dropped = drop_classes(roads)
    r.step("Joining segments wherever their end points meet")
    roads, nodes = add_nodes(roads)
    r.step(f"{len(nodes):,} junctions and end points. Finding the main connected network")
    roads = mark_main_network(roads)
    r.step(f"{roads['main_network'].mean():.1%} of segments are connected. Writing the network files")
    roads = write_outputs(roads, nodes)
    r.step("Checking that origins and EDs can reach the main network")
    da, ed, off = people_off_network(roads)
    r.step("Drawing the quick-look figures")
    show_steps(roads, off)
    report(roads, nodes, n_alberta, n_neighbours, dropped, da, ed, off)


if __name__ == "__main__":
    main()
