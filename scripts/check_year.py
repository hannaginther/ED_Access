"""Reconstruct annual totals from the exported intervals and origin changes."""
import numpy as np
import pandas as pd
import report as log
from run_year import OUT, HOURS, START, END, FEATURED, windows, inputs


def check_uncertainty(w, extra, m, o, eds, times):
    """Check exported B stress independently using sets at atomic boundaries."""
    seg = pd.read_csv(OUT/"stress_segments.csv")
    bound = pd.read_csv(OUT/"B_bound_intervals.csv").fillna("")
    src = pd.read_csv(OUT/"exclusion_sources.csv").dropna(subset=["start","end"])
    for frame in (seg,bound,src):
        for key in ("start","end"):
            frame[key]=pd.to_datetime(frame[key],utc=True)
    assert set(zip(src.ed_id,src.start,src.end))==set(zip(extra.ed_id,extra.start,extra.end))
    assert bound.start.iloc[0]==START and bound.end.iloc[-1]==END
    assert (bound.start.iloc[1:].to_numpy()==bound.end.iloc[:-1].to_numpy()).all()
    np.testing.assert_allclose(bound.hours,(bound.end-bound.start).dt.total_seconds()/3600)
    assert bound.hours.sum()==HOURS
    cuts=sorted(set(w.start)|set(w.end)|set(src.start)|set(src.end)|{START,END})
    assert set(bound.start)<=set(cuts)
    def active(frame,point):
        return set(frame.ed_id[(frame.start<=point)&(point<frame.end)])
    closed=w[w.status=="closed"]
    virtual=w[w.status=="virtual"]
    for a,b in zip(cuts,cuts[1:]):
        mid=a+(b-a)/2
        c,v,x=active(closed,mid),active(virtual,mid),active(src,mid)
        g=seg[(seg.start<=mid)&(mid<seg.end)]
        assert g.ed_id.is_unique and set(g.ed_id)==c|v|x
        assert set(g.ed_id[g.B_bound])==c|(x-v)
        assert bound.unavailable_eds.iloc[bound.start.searchsorted(mid)-1]=="|".join(sorted(c|(x-v)))
    b=m[m.scenario=="B"].set_index("municipality")
    ph=np.zeros(len(o))
    for unavailable,g in bound.groupby("unavailable_eds"):
        eligible=~eds.ed_id.isin(unavailable.split("|"))
        best=times[:,eligible].min(axis=1)
        baseline=times.min(axis=1)
        assert np.array_equal(np.isfinite(best),np.isfinite(baseline))
        ok=np.isfinite(best)
        ph[ok]+=g.hours.sum()*(np.rint(best[ok]*1000)-np.rint(baseline[ok]*1000)>=1000)
    expected=(o.pop2021*ph).groupby(o.municipality).sum()
    np.testing.assert_allclose(expected.loc[b.index],b.possible_ph)
    for name in ["A","B"]:
        a=m[m.scenario==name]
        assert (a.possible_ph>=a.affected_ph).all()
        assert ((a.r3_status=="not assessable")==((2*a.affected_ph<a.possible_ph)&(a.covered_pop>0))).all()
        assert a.loc[a.possible_ph==0,"retained"].isna().all()
        assert a.loc[a.covered_pop==0,"r3_status"].eq("insufficient coverage").all()


def check():
    def read(name):
        return pd.read_csv(OUT / (name+".csv"))
    log.start("check_year", "Rebuild the year's totals a second way and stop if anything disagrees.")
    log.step("Loading the closures and the tables written by run_year")
    o, eds, t = inputs()
    w = windows(eds)
    iv, da, r1, changes, m = map(read, ["intervals","origins","municipal_r1","origin_changes","municipalities"])
    extra = read("excluded_windows")
    for c in ["start","end"]:
        extra[c] = pd.to_datetime(extra[c],utc=True)
    assert len(o) == 6119 and len(eds) == 102
    for name, g in iv.groupby("scenario"):
        log.step(f"Scenario {name}: checking intervals, unavailable EDs, trips and totals")
        a, b = (pd.to_datetime(g[k],utc=True) for k in ("start","end"))
        assert a.iloc[0] == START and b.iloc[-1] == END and (a.to_numpy()[1:] == b.to_numpy()[:-1]).all()
        assert g.hours.sum() == HOURS
        np.testing.assert_allclose((b-a).dt.total_seconds()/3600,g.hours)
        active = {"continuous":w.iloc[:0], "A":w, "B":w[w.status=="closed"],
                  "upper":pd.concat([w,extra])}[name]
        # Independently check each interval midpoint against the source windows.
        for mid, text in zip(a+(b-a)/2,g.unavailable_eds.fillna("")):
            assert set(active.ed_id[(active.start<=mid)&(active.end>mid)]) == set(text.split("|"))-{""}
        annual = m[m.scenario==name].set_index("municipality")
        assert len(annual)==414 and set(FEATURED) <= set(annual.index)
        times = g.groupby("state").hours.sum()
        base = da[da.scenario==name].set_index("da_id")
        assert len(base)==len(o) and base.minutes.isna().sum()==11
        np.testing.assert_allclose(base.minutes.fillna(np.inf),t.min(axis=1))
        r = r1[r1.scenario==name]
        assert len(r)==414*len(times)
        x = changes[changes.scenario==name].join(base[["municipality","pop2021","minutes"]],on="da_id",suffixes=("", "_base"))
        assert not x.duplicated(["state","da_id"]).any()
        np.testing.assert_allclose(x.minutes-x.minutes_base,x.added_minutes,atol=1e-9)
        by_state = (x.pop2021*x.added_minutes).groupby([x.state,x.municipality]).sum()
        expected = r.set_index(["state","municipality"])
        np.testing.assert_allclose(by_state.reindex(expected.index,fill_value=0),
            (expected.r1_minutes*expected.contributing_pop).fillna(0),atol=1e-6)
        hit = x[x.added_minutes>=1]
        ph = hit.pop2021*hit.state.map(times)
        for val, col in [(ph,"affected_ph"),(ph*hit.added_minutes,"added_min_ph"),
                         (ph*hit.second_out,"overlap_ph")]:
            np.testing.assert_allclose(val.groupby(hit.municipality).sum().reindex(annual.index,fill_value=0),annual[col])
        print(name, len(g), "intervals,",len(times),"states verified")
    assert (m[m.r3_status=="not assessable"][["episodes","hours_per_resident"]].isna().all().all())
    check_uncertainty(w,extra,m,o,eds,t)
    log.step("All checks passed")


if __name__=="__main__":
    check()
