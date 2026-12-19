"""Section 6. Compare one prespecified closure state per DA using local car routes."""
import json
from pathlib import Path
from random import Random

import numpy as np
import pandas as pd
from pyproj import Geod

import build_valhalla as v
from run_year import OUT as YEAR, inputs, save
import report as log
import step_figures as fig

OUT = Path("results/validation")
GEOD = Geod(ellps="WGS84")


def cases():
    def primary(name):
        f = pd.read_csv(YEAR / (name+".csv"))
        return f[f.scenario=="A"]
    o, eds, times = inputs()
    da = primary("origins").set_index("da_id")
    iv = primary("intervals")
    states = iv.groupby("state").agg(hours=("hours","sum"), first=("interval","min"),
                                      unavailable=("unavailable_eds","first"))
    x = primary("origin_changes").join(states, on="state")
    x = x.sort_values(["hours","first"], ascending=[False,True])
    hit = x[x.affected].copy()
    hit["municipality"] = hit.da_id.map(da.municipality)
    chosen = hit.drop_duplicates("da_id").set_index("da_id").state.to_dict()
    local = hit.drop_duplicates("municipality").set_index("municipality").state
    pool = da[(da.affected_hours==0)&(da.covered_hours==iv.hours.sum())&da.municipality.isin(local.index)]
    controls = Random(642).sample(sorted(pool.index),100)
    selected = chosen | {i:int(local[da.at[i,"municipality"]]) for i in controls}
    changes = x.set_index(["da_id","state"])
    count = dict(zip(o.da_id, (times<=60).sum(axis=1)))
    rows = []
    for i,s in sorted(selected.items()):
        before = da.loc[i]
        after = changes.loc[i,s] if (i,s) in changes.index else before
        rows.append(dict(da_id=i, cohort="affected" if i in chosen else "control",
            municipality=before.municipality, sac_type=before.sac_type, state=s,
            state_hours=states.at[s,"hours"], unavailable=states.at[s,"unavailable"],
            model_base_ed=before.ed_id, model_open_ed=after.ed_id, model_base_min=before.minutes,
            model_open_min=after.minutes, model_added=round(after.minutes-before.minutes,3),
            model_base_km=before.km, model_open_km=after.km,
            via_bc=before.bc_km>0 or after.bc_km>0, eds_60=count[i],
            share22=after.class22_minutes/after.minutes if after.minutes>0 else np.nan))
    cases = pd.DataFrame(rows)
    assert ((cases.model_added>=1)==(cases.cohort=="affected")).all()
    assert len(chosen)==da.affected_hours.gt(0).sum()
    return cases, o.set_index("da_id"), eds.set_index("ed_id")


def routes(cases, origins, eds):
    from valhalla import Actor
    marker = json.loads((v.WORK/"verified.json").read_text())
    actor = Actor(str(v.WORK/marker["config"]))
    if v.one_trip(actor) != marker["check_trip"]:
        raise ValueError("Saved map did not reproduce its installation check")
    rows = []
    for k,i in enumerate(cases.da_id):
        p = origins.loc[i]
        _,_,dist = GEOD.inv(np.full(len(eds),p.longitude), np.full(len(eds),p.latitude),
                             eds.longitude.to_numpy(), eds.latitude.to_numpy())
        for rank,j in enumerate(np.argsort(dist, kind="stable")[:15],1):
            q = eds.iloc[j]
            request = dict(locations=[dict(lat=p.latitude,lon=p.longitude),
                                      dict(lat=q.latitude,lon=q.longitude)],
                           costing="auto", units="kilometers")
            try:
                summary = actor.route(request)["trip"]["summary"]
                seconds, km, error = float(summary["time"]), float(summary["length"]), ""
            except RuntimeError as exc:
                seconds, km, error = np.nan, np.nan, str(exc)
            rows.append(dict(da_id=i, ed_id=q.name, rank=rank, straight_km=dist[j]/1000,
                             seconds=seconds, km=km, error=error))
        log.progress(k+1, len(cases), "origins routed", every=50)
    return pd.DataFrame(rows)


def compare(cases, routes):
    rows = []
    for c in cases.itertuples():
        group = routes[routes.da_id==c.da_id].sort_values(["seconds","ed_id"])
        eligible = group[~group.ed_id.isin(c.unavailable.split("|"))]
        valid = len(group)==15 and group.seconds.notna().all() and len(eligible)>0
        row = dict(da_id=c.da_id, resolved=valid,
                   model_ed_outside_15=not {c.model_base_ed,c.model_open_ed} <= set(group.ed_id))
        if valid:
            b, a = group.iloc[0], eligible.iloc[0]
            row.update(ref_base_ed=b.ed_id, ref_open_ed=a.ed_id, ref_base_min=b.seconds/60,
                       ref_open_min=a.seconds/60, ref_base_km=b.km, ref_open_km=a.km,
                       ref_added=(a.seconds-b.seconds)/60)
        rows.append(row)
    f = cases.merge(pd.DataFrame(rows),on="da_id",validate="1:1")
    f["abs_error"] = (f.model_added-f.ref_added).abs()
    f["ref_affected"] = f.ref_added.ge(1)
    f["agrees"] = f.resolved & f.model_added.ge(1) & f.ref_affected & f.abs_error.le(5)
    return f


def groups(f):
    a = f[f.cohort=="affected"].copy()
    def bins(x,lo,hi):
        return np.select([x<lo,x>hi],[f"<{lo}",f">{hi}"],default=f"{lo}-{hi}")
    median = a.share22.median()
    splits = {"overall":np.repeat("all",len(a)),
              "SAC":np.where(a.sac_type<=3,"1-3",a.sac_type.astype(str)),
              "open_minutes":bins(a.model_open_min,30,60),
              "eds_60":np.where(a.eds_60<=2,"0-2","3+"),
              "added_minutes":bins(a.model_added,10,20),
              "class22_share":np.where(a.share22.isna(),"missing",
                                      np.where(a.share22<median,"below","at or above"))}
    rows = []
    for variable, labels in splits.items():
        for label,g in a.groupby(labels):
            n, matches = len(g), int(g.agrees.sum())
            rows.append(dict(variable=variable, group=label, n=n, agree=matches,
                unresolved=(~g.resolved).sum(), fraction=matches/n,
                verdict="describe" if n<10 else ("pass" if 10*matches>=9*n else "fail"),
                median22=median if variable=="class22_share" else np.nan))
    return pd.DataFrame(rows)


def show_sample(sample, o, e):
    """Quick-look map: which origins are being checked."""
    place = o.loc[sample.da_id, ["latitude", "longitude"]].reset_index(drop=True)
    layers = [dict(df=o, color=fig.FAINT, size=3, label="Other origins")]
    for cohort, colour, label in [("control", fig.AQUA, "Unaffected, for comparison"),
                                  ("affected", fig.BLUE, "Affected")]:
        here = (sample.cohort==cohort).to_numpy()
        layers.append(dict(df=place[here], color=colour, size=16, label=f"{label} ({here.sum()})"))
    layers.append(dict(df=e, color=fig.ORANGE, marker="+", size=45, label="ED"))
    fig.map_figure("run_validation", "01_origins_checked", "Origins checked against Valhalla", layers)


def show_agreement(a, g):
    """Quick-look figures: the two added times side by side, and agreement by group."""
    with fig.plt.rc_context(fig.STYLE):
        f, ax = fig.plt.subplots(figsize=(6.6, 6.2))
        for agrees, colour, label in [(True, fig.BLUE, "Agrees"), (False, fig.ORANGE, "Does not agree")]:
            x = a[a.agrees==agrees]
            ax.scatter(x.model_added, x.ref_added, s=22, color=colour, edgecolor="white", lw=.5,
                       label=f"{label} ({len(x)})", zorder=3)
        top = 1.05*max(a.model_added.max(), a.ref_added.max())
        ax.plot([0,top],[0,top], color=fig.MUTED, lw=1)
        ax.fill_between([0,top],[-5,top-5],[5,top+5], color="#ebebeb", label="Within 5 minutes")
        ax.set(xlim=(0,top), ylim=(0,top), xlabel="This model (added minutes)",
               ylabel="Valhalla (added minutes)")
        fig.heading(f, "Added driving time in the two road models")
        ax.legend(loc="upper left")
        fig.save(f, "run_validation", "02_model_against_valhalla")
    names = {"overall":"All affected origins", "SAC":"Area type (SAC)",
             "open_minutes":"Minutes to nearest open ED", "eds_60":"EDs within 60 minutes",
             "added_minutes":"Added minutes", "class22_share":"Share of trip on class 22 roads, vs median"}
    labels = [names[x.variable] + ("" if x.variable=="overall" else f": {x.group}") + f" (n={x.n})"
              for x in g.itertuples()]
    fig.bars("run_validation", "03_agreement_by_group", labels,
             100*g.fraction, "Agreement with Valhalla in each group", "Origins that agree (%)",
             fmt="{:.0f}%", mark=90, mark_label="90% needed", xlim=(0,100))


def main():
    log.start("run_validation", "Compare added driving times with a separate road model, Valhalla.")
    log.step("Choosing every affected origin, plus 100 unaffected ones for comparison")
    sample, o, e = cases()
    save(sample,"sample",OUT)
    print(sample.cohort.value_counts())
    show_sample(sample, o, e)
    log.step(f"Routing {len(sample)} origins to their 15 closest EDs in Valhalla")
    trips = routes(sample,o,e)
    save(trips,"routes",OUT)
    log.step("Comparing the two models")
    result = compare(sample,trips)
    save(result,"comparisons",OUT)
    a = result[result.cohort=="affected"]
    worst = a.sort_values(["abs_error","da_id"],ascending=[False,True]).head(10)
    save(worst,"largest_errors",OUT)
    g = groups(result)
    save(g,"agreement",OUT)
    controls = result[result.cohort=="control"]
    save(pd.DataFrame([dict(n=len(controls), resolved=controls.resolved.sum(),
        ref_affected=controls.ref_affected.sum(), ref_unaffected=(controls.ref_added<1).sum())]),
        "controls",OUT)
    show_agreement(a, g)
    log.step(f"Done. {int(a.agrees.sum())} of {len(a)} affected origins agree "
             f"({a.agrees.mean():.1%}; 90% was needed):")
    print(g.to_string(index=False))


if __name__=="__main__":
    main()
