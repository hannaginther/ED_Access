"""Check accepted, prepared evidence without road tiles or raw traffic reports.

This deliberately uses sorted matrix rows and integer milliminutes instead of
the production routing and aggregation routines. Run from the project root.
"""
from pathlib import Path
from random import Random
import numpy as np
import pandas as pd
from pyproj import Geod


def read(name):
    return pd.read_csv(Path("results")/(name+".csv"))


def annual():
    routes=pd.read_csv("data/processed/travel_times.csv").pivot(
        index="da_id",columns="ed_id",values="minutes")
    pop=pd.read_csv("data/interim/origins/origins.csv").set_index("da_id").loc[routes.index]
    csd=pop.csd_name+" ("+pop.csd_type+")"
    codes,names=pd.factorize(csd,sort=True)
    weights=pop.pop2021.to_numpy()
    assert routes.shape==(6108,102) and weights.sum()==4269797
    times=np.rint(routes.to_numpy()*1000).astype(int)
    order=times.argsort(axis=1,kind="stable")
    all_iv=read("year/intervals").fillna("")
    towns=read("year/municipalities")
    r1=read("year/municipal_r1")
    cases=read("validation/sample").set_index("da_id")
    def total(x):
        return np.bincount(codes,weights=x)
    for name in ("continuous","A","B","upper","B_bound"):
        internal=name=="B_bound"
        g=read("year/B_bound_intervals").fillna("") if internal else all_iv[all_iv.scenario==name]
        starts,ends=[pd.to_datetime(g[k],utc=True) for k in ("start","end")]
        assert starts.iloc[0]==pd.Timestamp("2025-12-01T07:00Z")
        assert ends.iloc[-1]==pd.Timestamp("2026-12-01T06:00Z")
        assert (starts.iloc[1:].to_numpy()==ends.iloc[:-1].to_numpy()).all()
        np.testing.assert_allclose(g.hours,(ends-starts).dt.total_seconds()/3600)
        states=g.groupby("state").unavailable_eds
        assert states.nunique().max()==1 and states.first().is_unique
        h=g.groupby("state").hours.sum().to_numpy()
        assert h.sum()==8759
        delta=[]; second=[]; chosen=[]
        for ids in states.first():
            off=routes.columns.isin(ids.split("|"))
            assert not off.all()
            dest=order[np.arange(len(times)),(~off[order]).argmax(axis=1)]
            delta.append((times[np.arange(len(times)),dest]-times.min(axis=1))/1000)
            second.append(off[order[:,1]])
            chosen.append(dest)
        d=np.array(delta)
        hit=d>=1
        ph=total((h@hit)*weights)
        m=towns[towns.scenario==("B" if internal else name)].set_index("municipality").loc[names]
        np.testing.assert_allclose(ph,m.possible_ph if internal else m.affected_ph)
        if internal:
            continue
        np.testing.assert_allclose(total((h@(d*hit))*weights),m.added_min_ph,rtol=1e-9)
        np.testing.assert_allclose(total((h@(hit&second))*weights),m.overlap_ph)
        y=np.array([total(a)>0 for a in hit])[g.state.to_numpy()]
        episodes=(y & ~np.vstack([np.zeros_like(y[:1]),y[:-1]])).sum(axis=0)
        assert (episodes[m.episodes.notna()]==m.episodes.dropna()).all()
        means=r1[r1.scenario==name].pivot(index="state",columns="municipality",values="r1_minutes")
        np.testing.assert_allclose(means[names],[total(weights*x)/total(weights) for x in d],atol=1e-9)
        if name=="A":
            any_hit=hit.any(axis=0)
            assert set(routes.index[any_hit])==set(cases.query("cohort=='affected'").index)
            pool=sorted(routes.index[~any_hit & csd.isin(csd[any_hit])])
            assert set(Random(642).sample(pool,100))==set(cases.query("cohort=='control'").index)
            for da,r in cases.iterrows():
                j=routes.index.get_loc(da)
                affected=hit[:,j] if any_hit[j] else hit[:,codes==codes[j]].any(axis=1)
                state=(h*affected).argmax()
                assert r.state==state and r.model_added==d[state,j]
                assert r.model_open_ed==routes.columns[chosen[state][j]]
                assert r.eds_60==(times[j]<=60000).sum()
    print("Matrix, elapsed time, municipal R1, person-hours, episodes, overlap and case selection verified.")


def validation():
    origins=pd.read_csv("data/interim/origins/origins.csv").set_index("da_id")
    eds=pd.read_csv("data/curated/eds.csv").set_index("ed_id")
    cases=read("validation/comparisons").set_index("da_id")
    trips=read("validation/routes")
    geod=Geod(ellps="WGS84")
    for da,r in cases.iterrows():
        o=origins.loc[da]
        g=trips[trips.da_id==da]
        dist=geod.inv([o.longitude]*len(eds),[o.latitude]*len(eds),eds.longitude.values,eds.latitude.values)[2]
        assert list(eds.index[np.argsort(dist,kind="stable")[:15]])==list(g.ed_id)
        valid=g[~g.ed_id.isin(r.unavailable.split("|"))]
        assert len(g)==15 and g.seconds.notna().all() and r.resolved
        base=g.loc[g.seconds.idxmin()]
        after=valid.loc[valid.seconds.idxmin()]
        assert (base.ed_id,after.ed_id)==(r.ref_base_ed,r.ref_open_ed)
        assert abs((after.seconds-base.seconds)/60-r.ref_added)<1e-8
    a=cases[cases.cohort=="affected"]
    ok=(a.model_added>=1)&(a.ref_added>=1)&((a.ref_added-a.model_added).abs()<=5)
    assert (ok==a.agrees).all()
    def bins(x,lo,hi):
        return np.where(x<lo,f"<{lo}",np.where(x>hi,f">{hi}",f"{lo}-{hi}"))
    labels={"overall":np.repeat("all",len(a)),
        "SAC":np.where(a.sac_type<4,"1-3",a.sac_type.astype(str)),
        "eds_60":np.where(a.eds_60<3,"0-2","3+"),
        "open_minutes":bins(a.model_open_min,30,60),
        "added_minutes":bins(a.model_added,10,20),
        "class22_share":np.where(a.share22<a.share22.median(),"below","at or above")}
    report=read("validation/agreement")
    for r in report.itertuples():
        keep=labels[r.variable]==r.group
        assert r.n==keep.sum() and r.agree==ok[keep].sum()
        assert r.verdict==("describe" if r.n<10 else "pass" if r.agree/r.n>=.9 else "fail")
    assert len(report)==sum(len(set(v)) for v in labels.values())
    print("Saved Valhalla candidates, choices, time differences and all agreement groups verified.")


def sensitivity():
    h=read("year/intervals").query("scenario=='A'").groupby("state").hours.sum()
    rows=read("sensitivity/origin_changes")
    origins=read("sensitivity/origins")
    municipalities=read("sensitivity/municipalities")
    pair=read("sensitivity/pair")
    for (road,speed),x in rows.groupby(["road_class","speed"]):
        def select(df):
            return df[(df.road_class==road)&(df.speed==speed)]
        o=select(origins).set_index("da_id")
        x=x.join(o[["municipality","pop2021","minutes"]].rename(columns={"minutes":"baseline"}),on="da_id")
        x=x[(x.minutes-x.baseline).round(3)>=1].copy()
        weights=x.pop2021*x.state.map(h)
        def total(field):
            return (weights*field).groupby(x.municipality).sum()
        m=select(municipalities).set_index("municipality")
        means=total(x.minutes-x.baseline)/total(1)
        for col,value in [("r1_affected_min",means),("open_km",total(x.km)/total(1)),
                          ("share21",total(x.class21_minutes)/total(x.minutes)),
                          ("share22",total(x.class22_minutes)/total(x.minutes))]:
            np.testing.assert_allclose(value.reindex(m.index),m[col],equal_nan=True)
        t,c=means.reindex(["Smoky Lake (T)","Smoky Lake County (MD)"])
        np.testing.assert_allclose(select(pair)[["town","county","gap"]].values,[[t,c,t-c]],equal_nan=True)
    tests=pair[pair.kind=="test"]
    assert set(zip(tests.road_class,tests.speed))=={(22,s) for s in (51,56,66,71)}|{(21,s) for s in (94,99,107)}
    cols=["town","county","gap"]
    base=pair[pair.kind=="median"].iloc[0]
    changes=tests[cols]-base[cols].astype(float)
    flags=tests[cols].isna().any(axis=1)|(changes.abs().max(axis=1)>=5)|(np.sign(tests.gap)!=np.sign(base.gap))
    assert (tests.material==flags).all()
    verdict="unstable" if flags.all() else "conditional" if flags.any() else "supported"
    assert verdict==read("sensitivity/verdict").verdict.item()
    print("Saved sweep responses, distances, shares and materiality verified.")


if __name__=="__main__":
    annual()
    validation()
    sensitivity()
