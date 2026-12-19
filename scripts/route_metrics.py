"""Recover fastest-path diagnostics without changing the saved travel table."""
from pathlib import Path
import subprocess
import tempfile

import numpy as np
import pandas as pd
import pyogrio
import shapely

import build_travel_times as routing


def road_points(points, snaps, edges, key):
    # Preserve the original choice at junctions and equidistant segments.
    links = pd.read_csv(snaps, dtype={"ngd_uid": str}).set_index(key).loc[points[key]]
    rows = pd.Index(edges.ngd_uid).get_indexer(links.ngd_uid)
    if (rows < 0).any():
        raise ValueError("Unknown snap road")
    roads = edges.iloc[rows]
    geometry = routing.to_points(points).geometry.to_numpy()
    lines = roads.geometry.to_numpy()
    if not np.allclose(shapely.distance(lines, geometry), links.snap_m, atol=.051, rtol=0):
        raise ValueError("Saved snap distance changed")
    along = shapely.line_locate_point(lines, geometry)
    return np.column_stack((rows, np.clip(along / roads.length_m.to_numpy(), 0, 1)))


class Network:
    def __init__(self, origins, eds):
        edges = pyogrio.read_dataframe(routing.EDGES_GPKG, columns=[
            "ngd_uid", "u", "v", "length_m", "province", "main_network", "rnf_class", "rnf_rank"])
        self.edges = edges[edges.main_network].reset_index(drop=True)
        self.base = pd.read_csv(routing.SPEEDS_CSV)
        self.connected = origins.status.eq("ok").to_numpy()
        self.origins = road_points(origins[self.connected], routing.ORIGIN_STATUS_CSV,
                                   self.edges, "da_id")
        self.eds = road_points(eds, routing.ED_SNAPS_CSV, self.edges, "ed_id")
        self.exe = Path(tempfile.mkdtemp(prefix="ed-routes-")) / "paths"
        subprocess.run(["c++", "-O3", "-std=c++17", str(Path(__file__).with_suffix(".cpp")),
                        "-o", str(self.exe)], check=True)

    def run(self, cls=None, speed=None):
        speeds = self.base.copy()
        if cls is not None:
            speeds.loc[speeds.rnf_class == cls, "speed_kmh"] = speed
        e = self.edges
        with np.errstate(divide="ignore"):
            minutes = routing.edge_minutes(e, speeds)
        roads = np.column_stack((e.u, e.v, minutes, e.length_m / 1000, e.rnf_class,
                                 e.province == "BC"))
        raw = search(self.exe, roads, self.eds, self.origins)
        result = np.full((len(self.connected), len(self.eds), 5), np.nan)
        result[:, :, 0] = np.inf
        result[self.connected] = raw
        return result


def search(exe, roads, eds, origins):
    chunks = [np.asarray(x, dtype=np.float64, order="C") for x in (roads, eds, origins)]
    if [x.shape[1] for x in chunks] != [6, 2, 2] or (roads[:, :2] < 0).any():
        raise ValueError("Invalid routing arrays")
    result = subprocess.run([str(exe), *[str(len(x)) for x in chunks]],
                            input=b"".join(x.tobytes() for x in chunks),
                            capture_output=True, check=True)
    return np.frombuffer(result.stdout, dtype=np.float64).reshape(len(eds), len(origins), 5).swapaxes(0, 1)


def inputs():
    origins = pd.read_csv(routing.ORIGINS_CSV).merge(
        pd.read_csv(routing.ORIGIN_STATUS_CSV), on="da_id", validate="1:1", how="outer")
    origins["municipality"] = origins.csd_name + " (" + origins.csd_type + ")"
    eds = pd.read_csv(routing.EDS_CSV)
    times = pd.read_csv(routing.TIMES_CSV).pivot(index="da_id", columns="ed_id", values="minutes")
    if (set(times.index) != set(origins.loc[origins.status == "ok", "da_id"])
            or set(times.columns) != set(eds.ed_id) or not np.isfinite(times).all().all()
            or origins.municipality.isna().any() or not origins.status.isin(["ok", "no_road_connection"]).all()
            or eds[["open_from", "open_to"]].notna().any().any()):
        raise ValueError("Route, ED or origin coverage changed")
    times = times.reindex(index=origins.da_id, columns=eds.ed_id, fill_value=np.inf)
    return origins, eds, times.to_numpy()


def baseline(network, saved):
    paths = network.run()
    np.testing.assert_allclose(paths[:, :, 0], saved, atol=.001, rtol=0)
    ok = np.isfinite(saved)
    diff = np.abs(paths[:, :, 0][ok] - saved[ok])
    print(f"Checked {ok.sum()} routes. Largest time difference {diff.max():.8f} min.")
    paths[:, :, 0] = saved
    return paths


if __name__ == "__main__":
    o, e, t = inputs()
    baseline(Network(o, e), t)
