"""Check the nearest-ED and aggregation rules (A3 obligations O2 and O3) on small cases
whose answers are worked out by hand, plus the interval and routing helpers they rely on.

Every expected value below is an oracle: computed by hand from the case, not copied from
the code's output.

  O2  eligibility filtering -> nearest-ED selection (A3: one DA, EDs at 10 / 18 / 27 min)
  O3  origin changes -> municipal R1 and coverage (A3 four-DA case, revised per D15)
  Fault table: each plausible fault, applied to the same cases, gives a different answer
  than the oracle, so the cases can detect it (A3 feedback: justify the values)

    pytest tests/test_build_access.py
"""

from itertools import product

import networkx as nx
import numpy as np
import pandas as pd
import pytest

import build_access as a
import build_travel_times as bt


INF = np.inf


# ---------------------------------------------------------------------------
# O2: one DA, three EDs. Columns are deliberately NOT in time order (C, A, B), so a fault
# that "takes the first open ED in the list" gives a different answer from the nearest.
# ---------------------------------------------------------------------------

O2_EDS = ["C", "A", "B"]
O2_TIMES = np.array([[27.0, 10.0, 18.0]])
O2_MINUTES = {"A": 10, "B": 18, "C": 27}


def o2_expected(closed):
    """Hand oracle: nearest open ED; additional minutes = its time - 10."""
    open_eds = [e for e in "ABC" if e not in closed]
    if not open_eds:
        return None, "no_eligible_ed", None
    best = min(open_eds, key=O2_MINUTES.get)
    return best, "ok", O2_MINUTES[best] - 10


@pytest.mark.parametrize("closed", [set(c) for n in range(4)
                                    for c in __import__("itertools").combinations("ABC", n)])
def test_o2_all_eight_configurations(closed):
    unavailable = np.array([e in closed for e in O2_EDS])
    changes = a.origin_changes(O2_TIMES, np.ones(3, bool), unavailable)
    best, status, extra = o2_expected(closed)
    assert changes.at[0, "status"] == status
    assert changes.at[0, "t_c"] == 10                       # continuous: always A
    assert O2_EDS[changes.at[0, "ed_c"]] == "A"
    if best is None:
        assert np.isnan(changes.at[0, "delta"]) and changes.at[0, "ed_i"] == -1
    else:
        assert O2_EDS[changes.at[0, "ed_i"]] == best
        assert changes.at[0, "delta"] == pytest.approx(extra, abs=1e-6)


def test_o2_removing_eds_never_lowers_the_nearest_time():
    """Property: a smaller eligible set can only keep or raise the nearest time."""
    configs = list(product([False, True], repeat=3))
    t_i = {}
    for closed in configs:
        t_i[closed] = a.origin_changes(O2_TIMES, np.ones(3, bool), np.array(closed)).at[0, "t_i"]
    for c1 in configs:
        for c2 in configs:
            if all(x <= y for x, y in zip(c1, c2)):              # c2 closes a superset
                assert t_i[c2] >= t_i[c1]


def test_o2_reduced_virtual_depends_on_scenario():
    """A is reduced_virtual: unavailable under A (on-site physician), available under B."""
    start, end = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-02")
    windows = pd.DataFrame({"ed_id": ["A"], "status": ["reduced_virtual"],
                            "start": [start], "end": [end]})
    eds = pd.DataFrame({"ed_id": O2_EDS, "open_from": pd.NaT, "open_to": pd.NaT})
    for scenario, best, extra in [("A", "B", 8), ("B", "A", 0)]:
        iv = a.availability_intervals(windows, eds, start, end, a.SCENARIOS[scenario])
        assert len(iv) == 1
        changes = a.origin_changes(O2_TIMES, iv.at[0, "operating"], iv.at[0, "unavailable"])
        assert O2_EDS[changes.at[0, "ed_i"]] == best
        assert changes.at[0, "delta"] == extra


# ---------------------------------------------------------------------------
# O3: one municipality, EDs X and Y, X interrupted. Revised from A3 (D15) so that every
# plausible fault in the table below changes the answer:
#   A pop 100: X 20, Y 50          -> +30, contributes
#   B pop 300: X 40, Y 15          -> 0 (nearest is Y), contributes
#   C pop  50: no road connection  -> left out, counted
#   D pop  ? : X 25, Y 46          -> +21, but no population: left out, counted
#   E pop 200: X 10, Y unreachable -> no eligible ED while X is out: left out, counted
# R1 = (100 x 30 + 300 x 0) / (100 + 300) = 7.5
# ---------------------------------------------------------------------------

O3_TIMES = pd.DataFrame({"X": [20.0, 40.0, 25.0, 10.0], "Y": [50.0, 15.0, 46.0, INF]},
                        index=pd.Index(["A", "B", "D", "E"], name="da_id"))
O3_ORIGINS = pd.DataFrame({
    "da_id": ["A", "B", "C", "D", "E"],
    "municipality": "Town",
    "pop": [100, 300, 50, np.nan, 200],
    "road_status": ["ok", "ok", "no_road_connection", "ok", "ok"]})
O3_EXPECTED = {"r1": 7.5, "n_das": 5, "n_contributing": 2, "pop_known": 650,
               "pop_contributing": 400, "n_missing_pop": 1, "n_no_road": 1,
               "n_no_eligible": 1, "n_affected": 1}


def o3_run(unavailable_x=True):
    changes = a.origin_changes(O3_TIMES.to_numpy(), np.ones(2, bool),
                               np.array([unavailable_x, False]))
    changes.index = O3_TIMES.index
    return changes, a.municipal_r1(changes, O3_ORIGINS).iloc[0]


def test_o3_origin_level_results():
    changes, _ = o3_run()
    assert changes.loc["A", "delta"] == 30 and changes.loc["A", "status"] == "ok"
    assert changes.loc["B", "delta"] == 0 and changes.loc["B", "status"] == "ok"
    assert changes.loc["D", "delta"] == 21                  # computed, but has no weight
    assert changes.loc["E", "status"] == "no_eligible_ed"
    assert np.isnan(changes.loc["E", "delta"])              # never 0
    assert "C" not in changes.index                         # no road: not in the time table


def test_o3_municipal_r1_and_coverage():
    _, row = o3_run()
    for column, expected in O3_EXPECTED.items():
        assert row[column] == pytest.approx(expected), column


def test_o3_reduced_virtual_scenarios():
    """Same case with X reduced_virtual: A -> 7.5 as above; B -> X stays eligible, so every
    contributing DA (A, B, E) has 0 extra minutes and R1 = 0 (a true 0, not missing)."""
    start, end = pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-02")
    windows = pd.DataFrame({"ed_id": ["X"], "status": ["reduced_virtual"],
                            "start": [start], "end": [end]})
    eds = pd.DataFrame({"ed_id": ["X", "Y"], "open_from": pd.NaT, "open_to": pd.NaT})
    results = {}
    for scenario in "AB":
        iv = a.availability_intervals(windows, eds, start, end, a.SCENARIOS[scenario])
        changes = a.origin_changes(O3_TIMES.to_numpy(), iv.at[0, "operating"],
                                   iv.at[0, "unavailable"])
        changes.index = O3_TIMES.index
        results[scenario] = a.municipal_r1(changes, O3_ORIGINS).iloc[0]
    assert results["A"]["r1"] == pytest.approx(7.5)
    assert results["B"]["r1"] == 0
    assert results["B"]["pop_contributing"] == 600 and results["B"]["n_no_eligible"] == 0


def test_r1_unavailable_not_zero_when_nobody_contributes():
    origins = pd.DataFrame({"da_id": ["C"], "municipality": "Island", "pop": [50],
                            "road_status": ["no_road_connection"]})
    changes = pd.DataFrame({"delta": [], "status": []}, index=pd.Index([], name="da_id"))
    row = a.municipal_r1(changes, origins).iloc[0]
    assert np.isnan(row["r1"]) and row["n_no_road"] == 1


# ---------------------------------------------------------------------------
# Fault table: each plausible fault, run on the same cases, must give a different
# answer from the oracle. If a fault gave the same answer, the case could not detect it.
# ---------------------------------------------------------------------------

def o3_inputs():
    t = O3_TIMES
    return {"t_c": t.min(axis=1), "t_i": t["Y"],        # X out: only Y is eligible
            "pop": O3_ORIGINS.set_index("da_id")["pop"]}


def fault_unweighted_mean_with_missing_pop():
    d = (o3_inputs()["t_i"] - o3_inputs()["t_c"]).loc[["A", "B", "D"]]
    return d.mean()                                            # (30 + 0 + 21) / 3 = 17


def fault_unweighted_mean():
    d = (o3_inputs()["t_i"] - o3_inputs()["t_c"]).loc[["A", "B"]]
    return d.mean()                                            # (30 + 0) / 2 = 15


def fault_aggregate_then_subtract():
    x = o3_inputs()
    pop = x["pop"]
    c = ["A", "B", "E"]                                        # valid under continuous
    i = ["A", "B"]                                             # valid under intermittent
    mean_c = (x["t_c"][c] * pop[c]).sum() / pop[c].sum()
    mean_i = (x["t_i"][i] * pop[i]).sum() / pop[i].sum()
    return mean_i - mean_c                                     # 23.75 - 14.17 = 9.58


def fault_no_eligible_counted_as_zero():
    return (100 * 30 + 300 * 0 + 200 * 0) / 600                # 5.0


def fault_no_road_counted_as_zero():
    return (100 * 30 + 300 * 0 + 50 * 0) / 450                 # 6.67


def fault_continuous_set_used_for_both():
    return 0.0                                                 # every DA looks unaffected


def fault_reduced_virtual_available_in_scenario_a():
    return 0.0                                                 # X counted as open


O3_R1_FAULTS = {
    "unweighted mean incl. missing population": fault_unweighted_mean_with_missing_pop,
    "unweighted mean": fault_unweighted_mean,
    "aggregate, then subtract": fault_aggregate_then_subtract,
    "no eligible ED counted as 0": fault_no_eligible_counted_as_zero,
    "no road connection counted as 0": fault_no_road_counted_as_zero,
    "continuous ED set passed to both conditions": fault_continuous_set_used_for_both,
    "reduced_virtual available in scenario A": fault_reduced_virtual_available_in_scenario_a,
}


@pytest.mark.parametrize("fault", O3_R1_FAULTS)
def test_o3_faults_change_r1(fault):
    assert O3_R1_FAULTS[fault]() != pytest.approx(O3_EXPECTED["r1"])


def test_o3_faults_are_told_apart():
    """The two unweighted-mean faults give different answers (D15: D's Y time 40 -> 46)."""
    assert fault_unweighted_mean_with_missing_pop() != pytest.approx(fault_unweighted_mean())


@pytest.mark.parametrize("fault, wrong", [
    ("C silently dropped", {"n_das": 4}),
    ("missing population counted as 0 and contributing", {"n_contributing": 3}),
])
def test_o3_faults_only_coverage_can_catch(fault, wrong):
    """These faults leave R1 at 7.5, so the coverage counts must be asserted too."""
    for column, value in wrong.items():
        assert value != O3_EXPECTED[column]


@pytest.mark.parametrize("fault, extra_when_a_closed", [
    ("first open ED in list order", 17),       # C (27) listed first -> +17, not +8
    ("farthest open ED", 17),
    ("second-nearest of all EDs, not nearest open", 8),
])
def test_o2_faults_change_the_answer(fault, extra_when_a_closed):
    """With A closed the oracle is B, +8; with A and B closed it is C, +17. Each fault
    below differs from the oracle in at least one of the eight configurations."""
    oracle = {frozenset(c): o2_expected(set(c))[2] for n in range(3)
              for c in __import__("itertools").combinations("ABC", n)}

    def faulty(closed):
        open_eds = [e for e in O2_EDS if e not in closed]
        if fault == "first open ED in list order":
            pick = open_eds[0]
        elif fault == "farthest open ED":
            pick = max(open_eds, key=O2_MINUTES.get)
        else:
            pick = "B"                                   # fixed second-nearest, ignores closures
        return O2_MINUTES[pick] - 10

    assert any(faulty(c) != oracle[c] for c in oracle)


# ---------------------------------------------------------------------------
# Intervals (node 1 -> node 3): clipping, overlap, scenarios, ED lifetimes
# ---------------------------------------------------------------------------

def ts(text):
    return pd.Timestamp(text)


def test_intervals_overlap_touch_and_clip():
    start, end = ts("2026-01-01 00:00"), ts("2026-01-03 00:00")
    windows = pd.DataFrame({
        "ed_id": ["X", "X", "X", "Y"],
        "status": ["closed", "reduced_virtual", "closed", "reduced_capacity"],
        "start": [ts("2025-12-31 20:00"), ts("2026-01-01 06:00"), ts("2026-01-01 12:00"),
                  ts("2026-01-01 00:00")],
        "end": [ts("2026-01-01 08:00"), ts("2026-01-01 12:00"), ts("2026-01-01 18:00"),
                ts("2026-01-03 00:00")]})
    eds = pd.DataFrame({"ed_id": ["X", "Y"], "open_from": pd.NaT, "open_to": pd.NaT})

    a_iv = a.availability_intervals(windows, eds, start, end, a.SCENARIOS["A"])
    # A: closed 00-08 (clipped), rv 06-12 and closed 12-18 overlap/touch -> X out 00-18
    assert list(zip(a_iv["start"], a_iv["end"])) == [
        (ts("2026-01-01 00:00"), ts("2026-01-01 18:00")),
        (ts("2026-01-01 18:00"), ts("2026-01-03 00:00"))]
    assert [list(u) for u in a_iv["unavailable"]] == [[True, False], [False, False]]
    assert a_iv["hours"].sum() == 48

    b_iv = a.availability_intervals(windows, eds, start, end, a.SCENARIOS["B"])
    # B: reduced_virtual is available, so X is open 08-12 between the two closures
    assert [(s.hour, e.hour) for s, e in zip(b_iv["start"], b_iv["end"])][:3] == [
        (0, 8), (8, 12), (12, 18)]
    assert [u[0] for u in b_iv["unavailable"]][:3] == [True, False, True]
    # reduced_capacity never makes Y unavailable
    assert not any(u[1] for u in a_iv["unavailable"]) and not any(u[1] for u in b_iv["unavailable"])


def test_intervals_respect_ed_lifetimes():
    """An old site that closes and a new one that opens (Grande Prairie case, D10)."""
    start, end = ts("2021-01-01"), ts("2021-01-11")
    eds = pd.DataFrame({"ed_id": ["OLD", "NEW"],
                        "open_from": [pd.NaT, ts("2021-01-05")],
                        "open_to": [ts("2021-01-05"), pd.NaT]})
    windows = pd.DataFrame({"ed_id": ["NEW"], "status": ["closed"],
                            "start": [ts("2021-01-01")], "end": [ts("2021-01-11")]})
    iv = a.availability_intervals(windows, eds, start, end, a.SCENARIOS["A"])
    assert [list(o) for o in iv["operating"]] == [[True, False], [False, True]]
    # NEW's window before it opened does not count as an interruption
    assert [list(u) for u in iv["unavailable"]] == [[False, False], [False, True]]


def test_episodes_count_runs():
    assert a.episodes([False, True, True, False, True, False, False, True]) == 3
    assert a.episodes([True]) == 1 and a.episodes([]) == 0


# ---------------------------------------------------------------------------
# Routing helpers (build_travel_times.py): partial roads at both ends
# ---------------------------------------------------------------------------

def test_times_along_partial_roads():
    """Road 0-1 (10 min), 1-2 (20 min). ED halfway along 0-1; DA a quarter of the way
    from 1 to 2. Hand answer: ED -> node 1 = 5 min, then 0.25 x 20 = 5 min: 10 min."""
    graph = nx.Graph()
    graph.add_edge(0, 1, minutes=10.0)
    graph.add_edge(1, 2, minutes=20.0)
    ed = pd.Series({"ed_id": "E", "u": 0, "v": 1, "frac": 0.5, "minutes": 10.0,
                    "ngd_uid": "road01"})
    dist = bt.times_from_ed(graph, ed)
    assert dist[0] == 5 and dist[1] == 5 and dist[2] == 25
    assert ("ED", "E") not in graph                              # temporary node removed

    origins = pd.DataFrame({"u": [1, 0], "v": [2, 1], "frac": [0.25, 0.9],
                            "minutes": [20.0, 10.0], "ngd_uid": ["road12", "road01"]})
    t = bt.times_to_origins(dist, ed, origins)
    assert t[0] == pytest.approx(10.0)
    # second DA on the ED's own road: straight along it, 0.4 x 10 = 4 min
    assert t[1] == pytest.approx(4.0)
