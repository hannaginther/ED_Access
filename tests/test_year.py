import numpy as np
import pandas as pd
import pytest

from run_year import assess, events, run, HOURS, START, END


def test_union_and_utc():
    eds = pd.DataFrame({"ed_id": ["a", "b"]})
    w = pd.DataFrame(dict(ed_id=["a"]*3, status=["closed", "excluded", "excluded"],
                          start=[START]*3, end=[START+pd.Timedelta(hours=h) for h in [2,3,3]]))
    iv = events(w, eds, {"closed", "excluded"})
    assert iv.hours.tolist() == [3, 8756]
    assert HOURS == 8759 and iv.iloc[-1].end.startswith("2026-12-01T00:00-06:00")


def test_threshold_weighting_overlap_episodes_and_missing_data():
    eds = pd.DataFrame({"ed_id": list("abc")})
    o = pd.DataFrame(dict(da_id=range(5), municipality=["Town"]*4+["Island"],
        pop2021=[1, 3, np.nan, 2, 5], pop_source="census", sac_type=5,
        status=["ok"]*4+["no_road_connection"]))
    paths = np.zeros((5, 3, 5))
    paths[:,:,0] = [[2, 3, 7], [1, 1.999, 3], [1, 8, 10], [7, 8, 1], [np.inf]*3]
    w = pd.DataFrame(dict(ed_id=["a","b"], status="closed", start=[START, START+pd.Timedelta(hours=1)],
                          end=[START+pd.Timedelta(hours=3)]*2))
    m, da, r1, r2 = run(o, eds, paths, events(w, eds, {"closed"}))
    town = m.set_index("municipality").loc["Town"]
    assert town.affected_ph == 9 and town.overlap_ph == 8
    assert town.r1_affected_min == pytest.approx(23/9)
    assert town.episodes == 1 and town.hours_per_resident == 1.5
    assert town.missing_pop_das == 1
    assert r1.query("state==0 and municipality=='Town'").r1_minutes.item() == pytest.approx(3.997/6)
    assert np.isnan(da.iloc[-1].affected_hours)
    assert np.isnan(m.set_index("municipality").loc["Island"].episodes)
    assert da.iloc[2].affected_hours == 3
    assert not r2.query("state==0 and da_id==1").affected.item()


def test_no_eligible_and_virtual():
    o = pd.DataFrame(dict(da_id=[1], municipality="A", pop2021=2, pop_source="census",
                          sac_type=3, status="ok"))
    eds = pd.DataFrame({"ed_id": ["a", "b"]})
    paths = np.zeros((1, 2, 5))
    paths[0, :, 0] = [3, np.inf]
    w = pd.DataFrame(dict(ed_id=["a"], status="virtual", start=START, end=END))
    m, da, r1, r2 = run(o, eds, paths, events(w, eds, {"virtual"}))
    assert np.isnan(r1.r1_minutes.item()) and r2.status.item() == "no_eligible_ed"
    assert np.isnan(m.hours_per_resident.item()) and np.isnan(da.affected_hours.item())
    assert run(o, eds, paths, events(w, eds, {"closed"}))[0].hours_per_resident.item() == 0


def test_half_is_assessable_and_minutes_survive():
    m = pd.DataFrame(dict(municipality=list("abc"), affected_ph=[5,4,0], episodes=[1,1,0],
                          hours_per_resident=[1.,1.,0.], r3_status=["affected"]*2+["unaffected"],
                          r1_affected_min=[3.,4.,np.nan]))
    a = assess(m, m.assign(affected_ph=[10,10,0]))
    assert a.r3_status.tolist() == ["affected","not assessable","unaffected"]
    assert np.isnan(a.episodes[1]) and a.r1_affected_min[1] == 4
