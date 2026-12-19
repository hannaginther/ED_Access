"""Section 7. One road class at a time, fixed primary notices and origin snaps."""
from pathlib import Path

import numpy as np
import pandas as pd

from run_year import OUT as YEAR, FEATURED, events, windows, run, save
from route_metrics import Network, baseline, inputs
import report as log
import step_figures as fig

OUT = Path("results/sensitivity")
TARGETS = FEATURED[-2:]
GRID = {22:[0,51,56,61.1,66,71,80], 21:[94,99,104.3,107]}
NORMAL = {22:61.1, 21:104.3}


def material(base, new):
    # Unavailable values cannot demonstrate stability.
    if np.isnan(new[:2]).any():
        # With complete routing, no affected hours means a status change.
        return True
    if not np.isfinite(new).all():
        raise ValueError("Missing target response")
    return bool(np.sign(base[2])!=np.sign(new[2]) or np.max(abs(base-new))>=5)


def diagnostics(da, changes, iv):
    # Average trip diagnostics over affected person-hours with the same weights as R1.
    x = changes[changes.affected].merge(da[["da_id","pop2021","municipality"]], on="da_id")
    x["ph"] = x.pop2021 * x.state.map(iv.groupby("state").hours.sum())
    cols = ["minutes","km","class21_minutes","class22_minutes"]
    weighted = x[cols].multiply(x.ph, axis=0).groupby(x.municipality).sum()
    out = x.groupby("municipality").ph.sum().to_frame()
    out["open_km"] = weighted.km/out.ph
    for cls in (21,22):
        out[f"share{cls}"] = weighted[f"class{cls}_minutes"]/weighted.minutes
    out["open_eds"] = x.groupby("municipality").ed_id.agg(lambda s: "|".join(sorted(set(s))))
    return out.drop(columns="ph")


KINDS = {"median": "speed used in the main result", "check": "extreme check", "test": "test speed"}


def show_sweep(cls, pairs):
    """Quick-look figure: the two target municipalities across the speeds tried for one class."""
    x = pd.DataFrame([p for p in pairs if p["road_class"]==cls and p["speed"]>0])
    with fig.plt.rc_context(fig.STYLE):
        f, ax = fig.plt.subplots(figsize=(8, 4))
        for column, colour, label in [("town", fig.BLUE, "Town of Smoky Lake"),
                                      ("county", fig.ORANGE, "Smoky Lake County")]:
            ax.plot(x.speed, x[column], "o-", color=colour, lw=2, ms=8, mec="white", label=label)
        ax.axvline(NORMAL[cls], color=fig.MUTED, lw=1)
        ax.text(NORMAL[cls], 1, "speed used", transform=ax.get_xaxis_transform(), ha="center",
                va="bottom", fontsize=9, color=fig.MUTED)
        ax.set(xlabel=f"Speed tried on class {cls} roads (km/h)", ylabel="Added minutes while affected",
               ylim=(0, None))
        ax.set_xticks(x.speed, [f"{v:g}" for v in x.speed])
        fig.heading(f, f"Does the result depend on class {cls} speed?")
        ax.grid(axis="y")
        ax.legend(loc="center left", bbox_to_anchor=(1, .5))
        fig.save(f, "run_sensitivity", f"class_{cls}_speeds")


def main():
    log.start("run_sensitivity", "Change one road speed at a time and see whether the result holds.")
    log.step("Loading the network, closures and main result")
    o, e, times = inputs()
    net = Network(o,e)
    iv = events(windows(e),e,{"closed","virtual"})
    median = baseline(net,times)
    expected = pd.read_csv(YEAR/"municipalities.csv").query("scenario=='A'").set_index("municipality")
    tables, pairs, checks, origins, routes = [], [], [], [], []
    for cls, values in GRID.items():
        assert set(net.base.loc[net.base.rnf_class==cls,"speed_kmh"])=={NORMAL[cls]}
        previous = None
        for speed in values:
            kind = "median" if speed==NORMAL[cls] else "check" if speed in (0,80) else "test"
            log.step(f"Class {cls} roads at {speed:g} km/h ({KINDS[kind]})")
            paths = median if kind=="median" else net.run(cls,speed)
            paths[:,:,0] = paths[:,:,0].round(3)
            t = paths[:,:,0]
            if previous is not None:
                bad = (t > previous + 1e-9)
                checks.append(dict(road_class=cls, lower=lower, higher=speed,
                    comparable=int((np.isfinite(previous)&np.isfinite(t)).sum()),
                    gained=int((np.isinf(previous)&np.isfinite(t)).sum()), slower=int(bad.sum())))
                if bad.any():
                    raise ValueError("Faster speed made a route slower")
            previous, lower = t.copy(), speed
            m, da, _, x = run(o,e,paths,iv,details=False)
            m = m.set_index("municipality").join(diagnostics(da,x,iv))
            if kind=="median":
                np.testing.assert_allclose(m.r1_affected_min,expected.loc[m.index].r1_affected_min,
                                           equal_nan=True,atol=.001,rtol=0)
            m["changed_status"] = ((m.affected_ph>0)!=(expected.affected_ph>0)) & (m.covered_pop>0)
            m["delta_from_median"] = m.r1_affected_min-expected.r1_affected_min
            m = m.drop(columns=["episodes","hours_per_resident","r3_status"])
            label = dict(road_class=cls, speed=speed, kind=kind)
            tables.append(m.reset_index().assign(**label))
            origins.append(da.assign(**label))
            routes.append(x.assign(**label))
            if kind=="test" and (m.loc[TARGETS,"covered_pop"] != expected.loc[TARGETS,"covered_pop"]).any():
                raise ValueError("Target coverage changed during the sweep")
            town, county = m.loc[TARGETS,"r1_affected_min"]
            pairs.append(dict(**label,town=town,county=county,gap=town-county,
                town_population=m.loc[TARGETS[0],"affected_pop"],county_population=m.loc[TARGETS[1],"affected_pop"],
                no_route_das=m.no_route_das.sum(), covered_pop=m.covered_pop.sum(),
                csds_changed=m.changed_status.sum(), csds_affected=(m.affected_ph>0).sum()))
            shown = [f"{v:.1f}" if np.isfinite(v) else "not defined" for v in (town, county, town-county)]
            print(f"           added minutes: town {shown[0]}, county {shown[1]}, difference {shown[2]}. "
                  f"Municipalities changing status: {int(m.changed_status.sum())}")
        show_sweep(cls, pairs)
    pair = pd.DataFrame(pairs)
    fields = ["town","county","gap"]
    base = pair.loc[pair.kind=="median",fields].iloc[0].to_numpy()
    pair["material"] = pd.array([material(base,x) if kind=="test" else None
                         for x,kind in zip(pair[fields].to_numpy(),pair.kind)],dtype="boolean")
    flags = pair.loc[pair.kind=="test","material"]
    assert len(flags)==7 and flags.notna().all()
    verdict = "unstable" if flags.all() else "conditional" if flags.any() else "supported"
    log.step("Writing the sensitivity tables")
    save(pair,"pair",OUT)
    save(pd.DataFrame(checks),"monotonicity",OUT)
    save(pd.concat(tables),"municipalities",OUT)
    save(pd.concat(origins),"origins",OUT)
    save(pd.concat(routes),"origin_changes",OUT)
    save(pd.DataFrame([dict(tested=len(flags),material=flags.sum(),verdict=verdict)]),"verdict",OUT)
    log.step(f"Done. Verdict: {verdict}")
    print(pair.to_string(index=False),verdict)


if __name__=="__main__":
    main()
