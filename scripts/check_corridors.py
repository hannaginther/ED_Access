"""Reconstruct representative fastest paths for two observed substitution errors.
Road segment times are model costs. Valhalla maneuvers are not speed-limit observations.
"""
import json
import networkx as nx
import pandas as pd
from valhalla import Actor
import build_valhalla as v
import build_travel_times as routing
from route_metrics import inputs
from run_validation import OUT, save


def main():
    origins, eds, _ = inputs()
    cases = pd.read_csv(OUT/"comparisons.csv").set_index("da_id")
    marker = json.loads((v.WORK/"verified.json").read_text())
    actor = Actor(str(v.WORK/marker["config"]))
    edges = routing.load_edges().query("main_network").copy()
    edges["minutes"] = routing.edge_minutes(edges,pd.read_csv(routing.SPEEDS_CSV))
    edges = edges.set_index("ngd_uid")
    graph = nx.Graph()
    for e in edges.itertuples():
        if not graph.has_edge(e.u,e.v) or e.minutes < graph[e.u][e.v]["minutes"]:
            graph.add_edge(e.u,e.v,minutes=e.minutes,km=e.length_m/1000,
                           name=e.name,road_class=e.rnf_class)
    rows = []
    for da in [48170384,48040046]:
        case = cases.loc[da]
        assert case.model_open_ed == case.ref_open_ed
        locations, snaps = [], {}
        for node, points, file, key, ident in [
            ("origin",origins,routing.ORIGIN_STATUS_CSV,"da_id",da),
            ("ed",eds,routing.ED_SNAPS_CSV,"ed_id",case.model_open_ed)]:
            point = points[points[key]==ident]
            snap = pd.read_csv(file,dtype={"ngd_uid":str}).set_index(key).loc[ident]
            snaps[node+"_snap_m"] = snap.snap_m
            e = edges.loc[snap.ngd_uid]
            f = min(1,e.geometry.project(routing.to_points(point).geometry.iloc[0])/e.length_m)
            assert e.u != e.v
            for endpoint,part in [(e.u,f),(e.v,1-f)]:
                graph.add_edge(node,endpoint,minutes=part*e.minutes,km=part*e.length_m/1000,
                               name=e["name"],road_class=e.rnf_class)
            locations.append(dict(lat=point.latitude.item(),lon=point.longitude.item()))
        path = nx.shortest_path(graph,"origin","ed",weight="minutes")
        legs = [graph[a][b] for a,b in zip(path,path[1:])]
        assert abs(sum(x['minutes'] for x in legs)-case.model_open_min)<=.001
        assert abs(sum(x['km'] for x in legs)-case.model_open_km)<.001
        graph.remove_nodes_from(["origin","ed"])
        trip = actor.route(dict(locations=locations,costing="auto",units="kilometers"))["trip"]
        assert abs(trip["summary"]["time"]/60-case.ref_open_min)<.001
        assert abs(trip["summary"]["length"]-case.ref_open_km)<.001
        maneuvers = [dict(name=" / ".join(m.get("street_names",[])),km=m["length"],
                          minutes=m["time"]/60,road_class=None) for m in trip["legs"][0]["maneuvers"]]
        for tool,parts in [("RNF",legs),("Valhalla",maneuvers)]:
            for n,part in enumerate(parts):
                speed=60*part['km']/part['minutes'] if part['minutes'] else None
                rows.append(dict(da_id=da,ed_id=case.model_open_ed,tool=tool,sequence=n,
                                 effective_kmh=speed,**snaps,**part))
    save(pd.DataFrame(rows),"corridor_diagnostics",OUT)


if __name__=="__main__":
    main()
