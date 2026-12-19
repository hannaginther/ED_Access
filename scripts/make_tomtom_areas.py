"""Make the areas to upload to TomTom Traffic Stats (Area analysis): where to measure road speeds.

TomTom allows 20,000 km2 per report, measured as the convex hull of the area, and we have
18 reports to use (19 left, 1 kept spare). That covers ~320,000 km2, less than Alberta's
roaded land, so TomTom measures a sample of roads. Speeds measured inside the squares are
used to set speeds for roads outside them (by road class and rurality).

How the squares are placed (one at a time, no overlaps):
    each square goes where it adds the most of two things, counted equally:
      - share of Alberta's population not yet covered (DA points)
      - share of rural road km not yet covered: CLASS 21 (rural highways) and 22 (range /
        township roads), the roads that carry most rural travel time (explore_roads.ipynb, C5)
    each square is then clipped to Alberta, so no TomTom area is spent outside the province
    (Alberta = land whose nearest road is an Alberta road, cut at 49 N, 60 N, 110 W, 120 W)
    the one exception is Lloydminster: its Saskatchewan part (where its ED is, on the AHS ED
    list) is added to the area that covers the Alberta part of the city
    area_01 was already submitted to TomTom, so it is kept exactly where it is, as area_01

    Reads:   data/interim/origins/origins.csv                 DA points with population
             data/raw/roads/lrnf000r25a_e/lrnf000r25a_e.shp   Road Network File 2025
             data/curated/eds.csv                             ED locations
    Writes:  data/interim/tomtom_areas/area_01.geojson ...    one square per TomTom report, north first
             data/interim/tomtom_areas/areas_overview.png     map of the squares, DAs and EDs

Run from the project folder:
    python scripts/make_tomtom_areas.py
"""

from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyogrio
import shapely
from pyproj import Geod, Transformer

import report as r


ORIGINS_CSV = "data/interim/origins/origins.csv"
EDS_CSV = "data/curated/eds.csv"
RNF_SHP = "data/raw/roads/lrnf000r25a_e/lrnf000r25a_e.shp"
OUT_DIR = "data/interim/tomtom_areas"

EQUAL_AREA_CRS = "ESRI:102001"   # Canada Albers Equal Area: areas in true km2
N_SQUARES = 18                   # reports to use (19 left after the Consort pilot; 1 spare)
SIDE_M = 134_000                 # 134 km square = 17,956 km2; TomTom measured ~1.4% more than us
MAX_KM2 = 19_000                 # check against TomTom's 20,000 km2 limit, with a margin
STEP_M = 2_000                   # square corners are searched on a 2 km grid
RURAL_CLASSES = ["21", "22"]     # rural highways, range / township roads
NEIGHBOURS = ["59", "47", "61"]  # BC, Saskatchewan, NWT: used to find the provincial border
LLOYDMINSTER = "Lloydminster (Part)"   # road-file name of both halves of the city
LLOYDMINSTER_MARGIN_M = 1000            # margin around the Saskatchewan half
KEPT_CORNERS = [(-1415088, 1902258)]   # area_01, already run in TomTom (south-west corner, equal-area m)

SAC_LABELS = {
    "1": "CMA", "2": "CA, tracted", "3": "CA, not tracted", "4": "strong MIZ",
    "5": "moderate MIZ", "6": "weak MIZ", "7": "no MIZ",
}


def to_points(csv_path, dtype=None):
    """A CSV with latitude/longitude columns as points in the equal-area CRS."""
    table = pd.read_csv(csv_path, dtype=dtype)
    return gpd.GeoDataFrame(
        table, geometry=gpd.points_from_xy(table["longitude"], table["latitude"]), crs=4326
    ).to_crs(EQUAL_AREA_CRS)


def read_roads():
    """Alberta-touching road segments with class, km and midpoint, in the equal-area CRS."""
    roads = pyogrio.read_dataframe(RNF_SHP, columns=["CLASS", "RANK", "PRUID_L", "PRUID_R"],
                                   where="PRUID_L = '48' OR PRUID_R = '48'")
    roads = roads.set_crs(3347, allow_override=True).to_crs(EQUAL_AREA_CRS)
    roads["km"] = roads.length / 1000
    midpoints = roads.geometry.interpolate(0.5, normalized=True)
    roads["x"], roads["y"] = midpoints.x, midpoints.y
    return roads


class SquareScores:
    """Fast sums of a weight (people, km) inside every possible square on the search grid.

    The weights are added up in 2 km cells, then a summed-area table gives the total inside
    any 134 km square in one subtraction, instead of testing every point for every square.
    """

    def __init__(self, xmin, ymin, xmax, ymax):
        self.xmin, self.ymin = xmin - SIDE_M, ymin - SIDE_M
        self.nx = int((xmax - self.xmin) // STEP_M) + 2
        self.ny = int((ymax - self.ymin) // STEP_M) + 2
        self.k = SIDE_M // STEP_M                          # square side in grid cells

    def cell(self, x, y):
        return ((x - self.xmin) // STEP_M).astype(int), ((y - self.ymin) // STEP_M).astype(int)

    def corner(self, i, j):
        return self.xmin + i * STEP_M, self.ymin + j * STEP_M

    def totals(self, x, y, weight):
        """Total weight inside the square whose south-west corner is at each grid cell."""
        grid = np.zeros((self.nx, self.ny))
        i, j = self.cell(x, y)
        on_grid = (i >= 0) & (i < self.nx) & (j >= 0) & (j < self.ny)   # points beyond the grid can't matter
        np.add.at(grid, (i[on_grid], j[on_grid]), np.broadcast_to(weight, i.shape)[on_grid])
        s = np.pad(grid.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        k = self.k
        return s[k:, k:] - s[:-k, k:] - s[k:, :-k] + s[:-k, :-k]


def read_neighbour_roads():
    """Midpoints of road segments that lie only in BC, Saskatchewan or the NWT."""
    codes = ", ".join(f"'{c}'" for c in NEIGHBOURS)
    roads = pyogrio.read_dataframe(
        RNF_SHP, columns=["PRUID_L", "PRUID_R"],
        where=f"(PRUID_L IN ({codes}) OR PRUID_R IN ({codes})) AND PRUID_L <> '48' AND PRUID_R <> '48'")
    midpoints = roads.set_crs(3347, allow_override=True).to_crs(EQUAL_AREA_CRS).geometry.interpolate(
        0.5, normalized=True)
    return midpoints.x.to_numpy(), midpoints.y.to_numpy()


def alberta_shape(roads, neighbour_x, neighbour_y):
    """Alberta as a polygon, from the road file (there is no boundary file in the project).

    On a 2 km grid, a cell is in Alberta if the nearest road midpoint is an Alberta road
    rather than a BC / Saskatchewan / NWT one (this finds the border along the Rockies).
    The straight borders are then cut exactly: 49 N (US), 60 N (NWT), 110 W (Saskatchewan)
    and 120 W (BC, north of the Rockies).
    """
    xmin, ymin, xmax, ymax = roads[["x", "y"]].min().tolist() + roads[["x", "y"]].max().tolist()
    xs = np.arange(xmin - SIDE_M, xmax + SIDE_M, STEP_M) + STEP_M / 2
    ys = np.arange(ymin - SIDE_M, ymax + SIDE_M, STEP_M) + STEP_M / 2
    cx, cy = [a.ravel() for a in np.meshgrid(xs, ys)]

    all_x = np.concatenate([roads["x"].to_numpy(), neighbour_x])
    all_y = np.concatenate([roads["y"].to_numpy(), neighbour_y])
    is_alberta_road = np.arange(len(all_x)) < len(roads)
    tree = shapely.STRtree(shapely.points(all_x, all_y))
    nearest = tree.query_nearest(shapely.points(cx, cy), return_distance=False, all_matches=False)
    in_alberta = np.zeros(len(cx), dtype=bool)
    in_alberta[nearest[0]] = is_alberta_road[nearest[1]]

    cells = shapely.box(cx[in_alberta] - STEP_M / 2, cy[in_alberta] - STEP_M / 2,
                        cx[in_alberta] + STEP_M / 2, cy[in_alberta] + STEP_M / 2)
    by_roads = shapely.union_all(cells)
    straight_borders = gpd.GeoSeries([shapely.segmentize(shapely.box(-120, 49, -110, 60), 0.02)],
                                     crs=4326).to_crs(EQUAL_AREA_CRS).iloc[0]
    return by_roads.intersection(straight_borders)


def lloydminster_halves():
    """Midpoints of Lloydminster's Alberta-side roads, and the Saskatchewan half as a polygon."""
    roads = pyogrio.read_dataframe(RNF_SHP, columns=["CSDNAME_L", "PRUID_L"],
                                   where=f"CSDNAME_L = '{LLOYDMINSTER}'")
    roads = roads.set_crs(3347, allow_override=True).to_crs(EQUAL_AREA_CRS)
    alberta_side = roads.loc[roads["PRUID_L"] == "48"].geometry.interpolate(0.5, normalized=True)
    sask_half = shapely.union_all(roads.loc[roads["PRUID_L"] == "47"].geometry.values).convex_hull
    return alberta_side, sask_half.buffer(LLOYDMINSTER_MARGIN_M)


def add_lloydminster(areas):
    """Add Lloydminster's Saskatchewan half to the area covering most of its Alberta half."""
    alberta_side, sask_half = lloydminster_halves()
    counts = [alberta_side.within(area).sum() for area in areas.geometry]
    target = int(np.argmax(counts))
    if counts[target] == 0:
        raise ValueError("no area covers the Alberta side of Lloydminster")
    areas.loc[areas.index[target], "geometry"] = shapely.union_all([areas.geometry.iloc[target], sask_half])
    return areas, areas["area_id"].iloc[target]


def polygons_only(shape, min_km2=1):
    """Keep only the area pieces of a clipped shape (clipping can leave stray lines and points),
    dropping slivers smaller than min_km2."""
    pieces = [p for p in shapely.get_parts(shape)
              if p.geom_type == "Polygon" and p.area >= min_km2 * 1e6]
    return shapely.union_all(pieces)


def inside(x, y, corner):
    return (x >= corner[0]) & (x < corner[0] + SIDE_M) & (y >= corner[1]) & (y < corner[1] + SIDE_M)


def choose_squares(origins, roads):
    """Pick N_SQUARES non-overlapping squares, each adding the most uncovered people + rural road km.
    The KEPT_CORNERS squares are placed first, unchanged."""
    rural = roads[roads["CLASS"].isin(RURAL_CLASSES)]
    ox, oy, pop = origins.geometry.x.to_numpy(), origins.geometry.y.to_numpy(), origins["pop2021"].to_numpy()
    rx, ry, km = rural["x"].to_numpy(), rural["y"].to_numpy(), rural["km"].to_numpy()
    grid = SquareScores(*roads[["x", "y"]].min(), *roads[["x", "y"]].max())

    covered_people = np.zeros(len(ox), dtype=bool)
    covered_roads = np.zeros(len(rx), dtype=bool)
    chosen = []
    for corner in KEPT_CORNERS:
        chosen.append(corner)
        covered_people |= inside(ox, oy, corner)
        covered_roads |= inside(rx, ry, corner)

    while len(chosen) < N_SQUARES:
        score = (grid.totals(ox[~covered_people], oy[~covered_people], pop[~covered_people]) / pop.sum()
                 + grid.totals(rx[~covered_roads], ry[~covered_roads], km[~covered_roads]) / km.sum())

        # no overlaps: block every corner whose square would overlap a chosen square
        k = grid.k
        for c in chosen:
            i, j = grid.cell(np.array([c[0]]), np.array([c[1]]))
            score[max(0, i[0] - k + 1):i[0] + k, max(0, j[0] - k + 1):j[0] + k] = -1

        best = grid.corner(*np.unravel_index(np.argmax(score), score.shape))
        chosen.append(best)
        covered_people |= inside(ox, oy, best)
        covered_roads |= inside(rx, ry, best)
    return chosen


def squares_to_geodataframe(corners, alberta):
    """The squares clipped to Alberta. Kept squares keep their numbers (area_01 ...); the rest
    are numbered north to south after them."""
    kept = [c for c in corners if c in KEPT_CORNERS]
    new = sorted([c for c in corners if c not in KEPT_CORNERS], key=lambda c: -c[1])
    squares = [shapely.box(x, y, x + SIDE_M, y + SIDE_M) for x, y in kept + new]
    # extra points along each edge keep the square's true shape after converting to lat/lon
    squares = [polygons_only(shapely.segmentize(square, 1000).intersection(alberta)) for square in squares]
    return gpd.GeoDataFrame({"area_id": [f"area_{i + 1:02d}" for i in range(len(squares))]},
                            geometry=squares, crs=EQUAL_AREA_CRS)


def write_areas(areas, origins, eds):
    """One GeoJSON per square in longitude/latitude (what TomTom expects), plus an overview map."""
    Path(OUT_DIR).mkdir(parents=True, exist_ok=True)
    for old in Path(OUT_DIR).glob("area_*.geojson"):
        old.unlink()

    areas_ll = areas.to_crs(4326)
    geod = Geod(ellps="WGS84")
    rows = []
    for area, area_ea in zip(areas_ll.itertuples(), areas.itertuples()):
        path = Path(OUT_DIR) / f"{area.area_id}.geojson"
        gpd.GeoDataFrame({"area_id": [area.area_id]}, geometry=[area.geometry], crs=4326).to_file(
            path, driver="GeoJSON", COORDINATE_PRECISION=6)
        centre = area.geometry.centroid
        rows.append({
            "file": path.name,
            "km2": abs(geod.geometry_area_perimeter(area.geometry.convex_hull)[0]) / 1e6,
            "centre lat": centre.y,
            "centre lon": centre.x,
            "population": origins.loc[origins.within(area_ea.geometry), "pop2021"].sum(),
            "EDs": eds.within(area_ea.geometry).sum(),
        })

    ax = areas_ll.boundary.plot(color="black", linewidth=1, figsize=(7, 10))
    origins.to_crs(4326).plot(ax=ax, markersize=1, color="grey")
    eds.to_crs(4326).plot(ax=ax, markersize=12, color="red")
    for area in areas_ll.itertuples():
        point = area.geometry.centroid
        ax.annotate(area.area_id[-2:], (point.x, point.y), ha="center", fontsize=9, weight="bold")
    ax.set_title("TomTom areas (black), DA points (grey), EDs (red)")
    plt.savefig(Path(OUT_DIR) / "areas_overview.png", dpi=150, bbox_inches="tight")
    return pd.DataFrame(rows)


def main():
    origins = to_points(ORIGINS_CSV, dtype={"sac_type": str})
    eds = to_points(EDS_CSV)
    roads = read_roads()

    alberta = alberta_shape(roads, *read_neighbour_roads())
    areas = squares_to_geodataframe(choose_squares(origins, roads), alberta)
    areas, lloyd_area = add_lloydminster(areas)
    table = write_areas(areas, origins, eds)

    too_big = table.loc[table["km2"] > MAX_KM2, "file"].tolist()
    if too_big:
        raise ValueError(f"areas over {MAX_KM2:,} km2: {too_big}")

    union = shapely.union_all(areas.geometry.values)
    origins["covered"] = origins.within(union)
    roads["covered"] = shapely.contains(union, shapely.points(roads["x"], roads["y"]))
    interrupted = (eds["notice_names"].fillna("") != "") | (eds["blank_name_notice_ids"].fillna("") != "")
    total_pop = origins["pop2021"].sum()

    r.title("make_tomtom_areas", "where TomTom measures speeds: squares covering people and rural roads")

    r.section("Inputs")
    r.line(ORIGINS_CSV, note=f"{len(origins):,} DAs, {total_pop:,} people")
    r.line(RNF_SHP, note=f"{roads['km'].sum():,.0f} km of road touching Alberta")
    r.line(EDS_CSV, note=f"{len(eds)} EDs, {int(interrupted.sum())} with at least one interruption notice")

    r.section("Squares")
    r.line("number (TomTom reports)", N_SQUARES, "1 report kept spare")
    r.line("side", f"{SIDE_M / 1000:.0f} km", f"limit 20,000 km2 as convex hull; checked at {MAX_KM2:,}")
    r.line("placed by", "", "uncovered population share + uncovered class 21/22 km share")
    r.line("kept", "area_01", "already run in TomTom; unchanged")
    r.line("clipped to Alberta", "", "only the Alberta part of each square is uploaded")
    r.line("plus Lloydminster", lloyd_area, "Saskatchewan half of the city (its ED is on the AHS list)")

    r.section("Coverage")
    r.line("population", f"{origins.loc[origins['covered'], 'pop2021'].sum() / total_pop:.1%}",
           f"{origins['covered'].sum():,} of {len(origins):,} DAs")
    r.line("EDs", f"{int(eds.within(union).sum())} of {len(eds)}")
    r.line("EDs with interruptions", f"{int(eds[interrupted].within(union).sum())} of {int(interrupted.sum())}")
    for c, label in [("21", "rural highways"), ("22", "range / township"), ("23", "local streets")]:
        d = roads[roads["CLASS"] == c]
        r.line(f"road km, CLASS {c}", f"{d.loc[d['covered'], 'km'].sum() / d['km'].sum():.0%}", label)

    r.section("Population covered by SAC type (rurality)")
    by_sac = origins.groupby("sac_type").apply(
        lambda d: pd.Series({"DAs": f"{d['covered'].sum()} of {len(d)}",
                             "population": f"{d.loc[d['covered'], 'pop2021'].sum() / d['pop2021'].sum():.0%}"}),
        include_groups=False)
    by_sac.insert(0, "meaning", by_sac.index.map(SAC_LABELS))
    r.table(by_sac.reset_index().rename(columns={"sac_type": "SAC"}), left=["meaning"])

    r.section(f"Wrote {OUT_DIR}/  (upload each file as one Area analysis)")
    table["km2"] = table["km2"].map("{:,.0f}".format)
    table["centre lat"] = table["centre lat"].map("{:.2f}".format)
    table["centre lon"] = table["centre lon"].map("{:.2f}".format)
    table["population"] = table["population"].map("{:,}".format)
    r.table(table, left=["file"])
    r.line(f"map: {OUT_DIR}/areas_overview.png")
    print()


if __name__ == "__main__":
    main()
