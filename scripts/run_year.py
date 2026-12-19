"""Event-based annual ED access. Run from the project root after the corrected reader."""
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

import build_access as access
from read_notices import YEAR, DAY, instant, display, index_eds, SOURCE
from read_notices_revised import facility
from route_metrics import inputs, Network, baseline
import report as log
import step_figures as fig

OUT = Path("results/year")
NOTICES = Path("results/notices")
START, END = map(instant, YEAR)
HOURS = (END - START).total_seconds() / 3600
FEATURED = ["Calgary (CY)", "Redwater (T)", "Wood Buffalo (SM)", "Okotoks (T)",
            "Grande Prairie County No. 1 (MD)", "Beaver County (MD)", "Mountain View County (MD)",
            "Ponoka (T)", "Cold Lake (CY)", "Yellowhead County (MD)", "Saddle Lake 125 (IRI)",
            "Acadia No. 34 (MD)", "Smoky Lake (T)", "Smoky Lake County (MD)"]


def ratio(a, b):
    return np.divide(a, b, out=np.full(np.shape(b), np.nan), where=np.asarray(b) > 0)


def windows(eds):
    w = pd.read_csv(NOTICES / "closures.csv")
    for key in ("start", "end"):
        w[key] = pd.to_datetime(w[key], utc=True)
    w = w.sort_values(["ed_id", "start"])
    if (not w.status.isin(["closed", "virtual"]).all() or not w.ed_id.isin(eds.ed_id).all()
            or (w.start < START).any() or (w.end > END).any() or (w.end <= w.start).any()
            or (w.start < w.groupby("ed_id").end.shift()).any()):
        raise ValueError("Invalid revised closure table")
    np.testing.assert_allclose((w.end-w.start).dt.total_seconds()/3600, w.elapsed_hours)
    return w


def possible(row, source):
    """An exclusion has either exact ISO endpoints or the raw notice date lines."""
    if row.reason in {"not_ed", "fewer_spaces", "outside_study_year"}:
        return None, row.reason
    if row.reason in {"before_posting", "replaced"} or ("T" in row.start and ":" in row.start and "T" in row.end and ":" in row.end):
        a, b = map(datetime.fromisoformat, (row.start, row.end))
        rule = "exact"
    else:
        end = source["anticipated_end_date"]
        rule = "date_range"
        if row.end.strip().upper() == "TBD":
            end, rule = source["last_seen"], "last_page"
        if not source["start_date"] or not end:
            return None, "unresolved_dates"
        first, last = map(date.fromisoformat, (source["start_date"], end))
        if first == last and rule == "date_range":
            last, rule = last + DAY, "single_day"
        a, b = instant(first), instant(last)
    if b <= a:
        return None, "unresolved_dates"
    a, b = max(a, START), min(b, END)
    return ((a, b), rule) if a < b else (None, "outside_year")


def exclusions(o, counted):
    raw = pd.read_csv(SOURCE, keep_default_na=False).set_index("notice_id", drop=False).to_dict("index")
    left = pd.read_csv(NOTICES / "left_out.csv", keep_default_na=False)
    lookup = index_eds()
    towns = o.assign(town=o.csd_name.str.replace(".", "", regex=False)).groupby("town").sac_type
    sac = towns.first()[towns.nunique() == 1]
    audit, spans, sources = [], [], []
    for r in left.drop_duplicates(["notice_id", "reason", "start", "end", "fragment", "replacing_notice_id"]).itertuples():
        s = raw[r.notice_id]
        ed = facility(s, lookup)
        interval, rule = possible(r, s)
        if not ed:
            interval, rule = None, "unmatched_ed"
        if interval:
            spans.append((ed, "excluded", *interval, r.notice_id))
        sources.append(dict(notice_id=r.notice_id,ed_id=ed,reason=r.reason,fragment=r.fragment,
            replacing_notice_id=r.replacing_notice_id,original_start=r.start,original_end=r.end,
            rule=rule,start=display(interval[0]) if interval else "",end=display(interval[1]) if interval else ""))
        audit.append((r.notice_id, r.town, sac.get(r.town.replace(".", "")), r.reason, ed,
                      rule, bool(interval), r.notice_id in counted))
    audit = pd.DataFrame(audit, columns=["notice_id", "town", "sac_type", "reason", "ed_id",
                                         "rule", "in_upper", "also_counted"]).drop_duplicates()
    extra = pd.DataFrame(spans, columns=["ed_id", "status", "start", "end","notice_id"]).drop_duplicates()
    for c in ("start", "end"):
        extra[c] = pd.to_datetime(extra[c], utc=True)
    save(pd.DataFrame(sources),"exclusion_sources")
    return extra, audit


def stress_segments(w, x):
    """Partition each ED's union once. Ending events precede the next half-open span."""
    from collections import defaultdict
    out = []
    for ed, group in pd.concat([w, x],ignore_index=True).groupby("ed_id"):
        changes = defaultdict(list)
        for k,r in enumerate(group.itertuples()):
            changes[r.start].append((k,r.status,r.notice_id))
            changes[r.end].append((k,r.status,None))
        active = {"closed":{}, "virtual":{}, "excluded":{}}
        bounds = sorted(changes)
        for a,b in zip(bounds,bounds[1:]):
            for k,label,ids in changes[a]:
                if ids is None:
                    del active[label][k]
                else:
                    active[label][k] = ids
            c,v,z = (bool(active[s]) for s in ("closed","virtual","excluded"))
            if not (c or v or z):
                continue
            def joined(*labels):
                return "|".join(sorted({i for s in labels for ids in active[s].values()
                                        for i in ids.split("|")}))
            out.append(dict(ed_id=ed,start=a,end=b,hours=(b-a).total_seconds()/3600,
                counted_ids=joined("closed","virtual"),excluded_ids=joined("excluded"),
                closed=c,virtual=v,excluded=z,upper=c or v or z,B_bound=c or (z and not v),
                extra_A=z and not (c or v),extra_B=z and not (v or c)))
    return pd.DataFrame(out)


def local_times(frame):
    return frame.assign(start=frame.start.map(display),end=frame.end.map(display))


def events(w, eds, statuses):
    # UTC timestamps avoid dependence on the host's time zone database.
    hospital = eds.assign(open_from=START, open_to=END)
    iv = access.availability_intervals(w, hospital, START, END, statuses)
    np.testing.assert_allclose(iv.hours.sum(), HOURS)
    states = {}
    iv["state"] = [states.setdefault(x.tobytes(), len(states)) for x in iv.unavailable]
    iv["unavailable_eds"] = ["|".join(eds.ed_id[x]) for x in iv.unavailable]
    for k in ["start", "end"]:
        iv[k] = [display(t.to_pydatetime()) for t in iv[k]]
    return iv.drop(columns="operating").rename_axis("interval").reset_index()


def route_rows(paths, eds, ii, jj):
    valid = jj >= 0
    data = paths[ii, jj].copy()
    data[~valid] = np.nan
    t, km, c21, c22, bc = data.T
    return pd.DataFrame(dict(ed_id=np.where(valid, eds.ed_id.to_numpy()[jj], None),
                             minutes=t, km=km, class21_minutes=c21, class22_minutes=c22,
                             bc_km=bc))


def run(o, eds, paths, iv, details=True):
    """Calculate once per unique ED state. Join to intervals for consecutive episodes."""
    t = paths[:, :, 0]
    n = len(o)
    idx = np.arange(n)
    order = np.argsort(t, axis=1, kind="stable")
    first, second = order[:, 0], order[:, 1]
    base = t[idx, first]
    roads = np.isfinite(base)
    has_second = np.isfinite(t[idx, second])
    first = np.where(roads, first, -1)
    pop = o.pop2021.to_numpy(dtype=float)
    known = np.isfinite(pop) & (pop > 0)
    weights = np.where(known, pop, 0)
    code, names = pd.factorize(o.municipality, sort=True)
    def total(x):
        return np.bincount(code, weights=x, minlength=len(names))
    states = iv.drop_duplicates("state")
    duration = iv.groupby("state").hours.sum()
    affected = np.zeros((len(states), len(names)), bool)
    r1, changes = [], []
    hours, weighted, overlap, covered = np.zeros((4, n))
    for row in states.itertuples():
        s, unavailable = row.state, row.unavailable
        h = duration[s]
        choice = first.copy()
        moved = roads & unavailable[first]
        if moved.any():
            _, choice[moved] = access.nearest(t[moved], ~unavailable)
        valid = choice >= 0
        d = np.full(n, np.nan)
        d[valid] = np.round(t[idx[valid], choice[valid]] - base[valid], 3)
        if (d < 0).any():
            raise ValueError("Removing an ED shortened the fastest trip")
        hit = d >= 1
        both = hit & has_second & unavailable[second]
        hours[hit] += h
        overlap[both] += h
        weighted[hit] += h*d[hit]
        covered[valid] += h
        people = total(weights * valid)
        aff_pop = total(weights * hit)
        affected[s] = aff_pop > 0
        if details:
            r1.append(pd.DataFrame(dict(state=s, municipality=names, contributing_pop=people,
                contributing_das=total(valid & known), missing_eligible=total(roads & ~valid),
                affected_pop=aff_pop, affected_das=total(hit & known),
                r1_minutes=ratio(total(weights * np.nan_to_num(d)), people))))
        if moved.any():
            i = idx[moved]
            changes.append(route_rows(paths, eds, i, choice[i]).assign(
                state=s, da_id=o.da_id.to_numpy()[i], added_minutes=d[i],
                status=np.where(valid[i], "ok", "no_eligible_ed"), affected=hit[i],
                second_out=has_second[i] & unavailable[second[i]]))
    hits = affected[iv.state.to_numpy()]
    episodes = [access.episodes(x) for x in hits.T]
    origin = o[["da_id", "municipality", "sac_type", "pop2021", "pop_source", "status"]].copy()
    origin.loc[~roads & (origin.status == "ok"), "status"] = "no_reachable_ed"
    routes = route_rows(paths, eds, idx, first)
    origin = pd.concat([origin, routes], axis=1)
    origin["second_ed"] = np.where(has_second, eds.ed_id.to_numpy()[second], None)
    origin["covered_hours"] = covered
    origin["affected_hours"] = np.where(covered > 0, hours, np.nan)
    origin["overlap_hours"] = np.where(covered > 0, overlap, np.nan)
    origin["r1_affected_min"] = ratio(weighted, hours)
    contributing = known & (covered > 0)
    muni = pd.DataFrame(dict(municipality=names, das=total(np.ones(n)), population=total(weights),
        missing_pop_das=total(~known), estimated_das=total(o.pop_source.eq("estimate")),
        no_route_das=total(~roads), contributing_das=total(contributing),
        covered_pop=total(weights * contributing), covered_ph=total(weights*covered),
        affected_das=total((hours > 0) & known), affected_pop=total(weights * (hours > 0)),
        affected_ph=total(weights * hours), added_min_ph=total(weights*weighted),
        overlap_ph=total(weights * overlap), affected_da_hours=total(hours),
        overlap_da_hours=total(overlap), episodes=episodes))
    muni["sac_type"] = names.map(o.groupby("municipality").sac_type.first())
    muni["r1_affected_min"] = ratio(muni.added_min_ph, muni.affected_ph)
    muni["overlap_share"] = ratio(muni.overlap_ph, muni.affected_ph)
    muni["hours_per_resident"] = ratio(muni.affected_ph, muni.covered_pop)
    incomplete = (muni.covered_pop == 0) | ~np.isclose(muni.covered_ph, HOURS*muni.covered_pop)
    muni["r3_status"] = np.select([incomplete, muni.affected_ph > 0],
                                  ["insufficient coverage", "affected"], "unaffected")
    muni.loc[incomplete, ["hours_per_resident", "episodes"]] = np.nan
    return (muni, origin, pd.concat(r1, ignore_index=True) if r1 else pd.DataFrame(),
            pd.concat(changes, ignore_index=True) if changes else pd.DataFrame())


def assess(m, upper):
    out = m.copy()
    out["possible_ph"] = out.municipality.map(upper.set_index("municipality").affected_ph)
    if (out.affected_ph > out.possible_ph + 1e-5).any():
        raise ValueError("Possible exposure smaller than counted exposure")
    out["retained"] = ratio(out.affected_ph, out.possible_ph)
    insufficient = out.r3_status.eq("insufficient coverage")
    out.loc[insufficient, "retained"] = np.nan
    mask = (out.retained < .5) & ~insufficient
    out.loc[mask, "r3_status"] = "not assessable"
    out.loc[mask, ["hours_per_resident", "episodes"]] = np.nan
    return out


def summarize(m, keys):
    cols = ["das", "population", "missing_pop_das", "estimated_das", "no_route_das",
            "contributing_das", "covered_pop", "covered_ph", "affected_das", "affected_pop",
            "affected_ph", "added_min_ph", "overlap_ph", "affected_da_hours", "overlap_da_hours"]
    x = m.assign(csds=1, csds_with_exposure=m.affected_ph.gt(0),
                 not_assessable=m.r3_status.eq("not assessable"),
                 no_coverage=m.r3_status.eq("insufficient coverage"))
    g = x.groupby(keys)[cols+["csds","csds_with_exposure","not_assessable","no_coverage"]].sum().reset_index()
    g["r1_affected_min"] = ratio(g.added_min_ph, g.affected_ph)
    g["counted_hours_per_resident"] = ratio(g.affected_ph, g.covered_pop)
    g["overlap_share"] = ratio(g.overlap_ph, g.affected_ph)
    g["overlap_da_share"] = ratio(g.overlap_da_hours, g.affected_da_hours)
    return g


def save(df, name, folder=OUT):
    folder.mkdir(parents=True, exist_ok=True)
    df.to_csv(folder / (name+".csv"), index=False, float_format="%.12g")


SCENARIO_NAMES = {"continuous": "every ED always open",
                  "B": "closed EDs unavailable, virtual physician counts as open",
                  "A": "closed and virtual-only EDs unavailable (main result)",
                  "upper": "as A, plus the closures left out for unclear timing",
                  "B_bound": "as B, plus the closures left out for unclear timing"}


def show_windows(w, eds):
    """Quick-look figure: the most EDs unavailable at once on each day (scenario A)."""
    change = pd.concat([pd.Series(1, index=w.start), pd.Series(-1, index=w.end)])
    count = change.groupby(level=0).sum().sort_index().cumsum().tz_convert("America/Edmonton")
    # carry the count over midnight, so a day with no change still shows closures in progress
    days = pd.date_range(count.index[0].normalize(), count.index[-1].normalize(), tz="America/Edmonton")
    count = pd.concat([count, count.reindex(days.difference(count.index), method="ffill").fillna(0)])
    count = count.sort_index().groupby(lambda t: t.normalize().tz_localize(None)).max().astype(int)
    count = count[:pd.Timestamp(YEAR[1]) - pd.Timedelta(days=1)]
    peak = count.idxmax()
    fig.line("run_year", "01_eds_unavailable", count.index, count,
             f"Most EDs unavailable at once on each day, of {len(eds)} (scenario A)", "", "EDs", step=True,
             notes=[(peak, count[peak], f"most at once: {count[peak]}")])


def show_results(o, eds, m, origins):
    """Quick-look figures for scenario A: where trips got longer, and for how long."""
    da = origins[origins.scenario == "A"].merge(o[["da_id", "latitude", "longitude"]], on="da_id")
    hit = da[da.affected_hours > 0]
    fig.map_figure("run_year", "02_affected_origins", "Added driving time while affected (scenario A)",
        layers=[{"df": da[~(da.affected_hours > 0)], "color": fig.FAINT, "size": 4,
                 "label": "Origin not affected"},
                {"df": hit, "values": hit.r1_affected_min, "values_label": "Added minutes", "size": 16},
                {"df": eds, "color": fig.ORANGE, "marker": "+", "size": 45, "label": "ED"}],
        note=f"{len(hit):,} origins had at least one added minute at some point in the year.")
    a = m[(m.scenario == "A") & (m.r3_status == "affected")].nlargest(15, "hours_per_resident")
    fig.bars("run_year", "03_most_affected_municipalities", a.municipality, a.hours_per_resident,
             "Affected hours per resident: the 15 highest (scenario A)", "Hours in the study year")


def main():
    log.start("run_year", "Work out added driving time for every closure over the study year.")
    log.step("Loading origins, EDs, travel times and counted closures")
    o, eds, saved = inputs()
    w = windows(eds)
    log.step(f"{len(w):,} closure periods at {w.ed_id.nunique()} EDs. Drawing them over the year")
    show_windows(w, eds)
    log.step("Listing what was left out, and the most it could add")
    ids = set(w.notice_id.str.split("|").explode())
    extra, audit = exclusions(o, ids)
    print(len(ids), "counted,", audit.notice_id.nunique(), "IDs with exclusions,",
          len(ids | set(audit.notice_id)), "screened")
    save(audit, "exclusion_audit")
    segments = stress_segments(w,extra)
    save(local_times(segments),"stress_segments")
    extra = extra.drop(columns="notice_id").drop_duplicates()
    save(local_times(extra),"excluded_windows")
    for key in ("town", "sac_type"):
        a = audit.drop_duplicates(["notice_id", key])
        counts = a.groupby(key).agg(ids_with_exclusions=("notice_id", "size"),
                                    also_counted=("also_counted", "sum")).reset_index()
        counts["only_excluded"] = counts.ids_with_exclusions - counts.also_counted
        save(counts, "exclusions_by_"+key)
    log.step("Retracing every fastest route to check the saved travel times")
    paths = baseline(Network(o, eds), saved)
    full = pd.concat([w[extra.columns], extra], ignore_index=True)
    summaries, origins, intervals, states, changes = {}, [], [], [], []
    for name, statuses in [("continuous", set()), ("B", {"closed"}), ("A", {"closed", "virtual"}),
                           ("upper", {"closed", "virtual", "excluded"}), ("B_bound", {"closed", "excluded"})]:
        log.step(f"Scenario {name}: {SCENARIO_NAMES[name]}")
        if name=="B_bound":
            protected = segments.loc[segments.B_bound, ["ed_id","start","end"]].assign(status="closed")
            iv = events(protected,eds,{"closed"})
            save(iv.drop(columns="unavailable"),"B_bound_intervals")
        else:
            iv = events(full, eds, statuses)
        print(f"           {len(iv):,} time intervals, {iv.state.nunique()} different sets of unavailable EDs")
        m, da, r1, r2 = run(o, eds, paths, iv, details=name != "B_bound")
        summaries[name] = m.assign(scenario=name)
        print(f"           {int((da.affected_hours > 0).sum())} origins in "
              f"{int((m.affected_ph > 0).sum())} municipalities had longer trips")
        if name != "B_bound":
            origins.append(da.assign(scenario=name))
            intervals.append(iv.drop(columns="unavailable").assign(scenario=name))
            states.append(r1.assign(scenario=name))
            if len(r2):
                changes.append(r2.assign(scenario=name))
    for name, bound in [("A", "upper"), ("B", "B_bound")]:
        summaries[name] = assess(summaries[name], summaries[bound])
    log.step("Marking places where too few hours were counted, then writing the tables")
    m = pd.concat([summaries[k] for k in ("continuous","B","A","upper")], ignore_index=True)
    featured = m[m.municipality.isin(FEATURED)]
    assert len(featured) == len(FEATURED)*4
    save(m, "municipalities")
    save(featured, "featured")
    save(m[m.r3_status == "not assessable"], "not_assessable")
    save(pd.concat(origins), "origins")
    save(pd.concat(intervals), "intervals")
    save(pd.concat(states), "municipal_r1")
    save(pd.concat(changes), "origin_changes")
    save(summarize(m, ["scenario", "sac_type"]), "rurality")
    scenarios = summarize(m, ["scenario"])
    save(scenarios, "scenarios")
    log.step("Drawing the results")
    show_results(o, eds, m, pd.concat(origins))
    log.step("Done. Totals for each scenario:")
    print(scenarios.to_string(index=False))


if __name__ == "__main__":
    main()
