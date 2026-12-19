"""Additional road minutes to the nearest eligible ED when reported interruptions are counted.

A3 method, part B: for every represented time interval, remove the EDs that are unavailable,
pick the nearest remaining ED for every DA from the reusable time table, and compare with
the nearest ED when every ED is open (the continuous comparator).

Responses (A4):
  R1  population-weighted municipal mean of additional minutes, per interval
  R2  origin-level additional minutes (where, and how much)
  R3  duration and recurrence: hours and episodes with R1 > 0 per municipality
  D12 when a DA's nearest ED is unavailable, how often its fixed second-nearest ED is too

Rules (decided earlier; see docs/paper_notes.md):
  - study period = first to last AHS snapshot; windows are clipped to it
  - event-based intervals: a new interval starts at every window start or end, so short
    changes are never averaged away
  - scenario A (on-site physician): closed and reduced_virtual EDs are unavailable
    scenario B (virtual counts):     only closed EDs are unavailable
    reduced_capacity is available in both
  - an ED only counts while it exists (open_from / open_to in eds.csv, if filled)
  - additional minutes = nearest eligible ED time - nearest ED time (both from the same DA,
    same road speeds); a tie between EDs gives 0
  - R1 = sum(pop x additional minutes) / sum(pop) over contributing DAs: status ok and a
    known, positive population. Unaffected DAs contribute a true 0
  - a DA with no road connection, or with no eligible ED left, never counts as 0: it is left
    out of R1 and counted in the coverage columns. A municipality with no contributing DA
    has R1 unavailable (blank), never 0
  - municipality = census subdivision (name + type)

    Reads:   data/processed/travel_times.csv    DA x ED minutes (build_travel_times.py)
             data/processed/origin_status.csv   road connection per DA
             data/interim/origins/origins.csv   population, municipality, SAC type
             data/curated/eds.csv               EDs (open_from / open_to)
             data/interim/ahs/ed_windows.csv    interruption windows (build_ed_windows.py)
             data/interim/ahs/snapshots.csv     first and last snapshot = study period
    Writes:  results/access/intervals.csv            one row per scenario x interval
             results/access/municipal_r1.csv         R1 per scenario x interval x municipality,
                                                     rows with R1 > 0 only (all others are 0
                                                     or unavailable, see coverage)
             results/access/municipal_coverage.csv   DAs and population behind each R1
             results/access/municipal_summary.csv    R3 per scenario x municipality
             results/access/origin_summary.csv       R2 per scenario x DA

Run from the project folder (about a minute):
    python scripts/build_access.py
"""

from pathlib import Path

import numpy as np
import pandas as pd

import report as r


TIMES_CSV = "data/processed/travel_times.csv"
ORIGIN_STATUS_CSV = "data/processed/origin_status.csv"
ORIGINS_CSV = "data/interim/origins/origins.csv"
EDS_CSV = "data/curated/eds.csv"
WINDOWS_CSV = "data/interim/ahs/ed_windows.csv"
SNAPSHOTS_CSV = "data/interim/ahs/snapshots.csv"
OUT_DIR = Path("results/access")

SCENARIOS = {
    "A": {"closed", "reduced_virtual"},     # on-site physician required
    "B": {"closed"},                        # documented virtual coverage counts
}
TOLERANCE_MIN = 1e-6     # additional minutes below this are 0 (floating-point ties)


# ---------------------------------------------------------------------------
# Core rules (pure functions; tested in tests/test_build_access.py)
# ---------------------------------------------------------------------------

def nearest(times, usable):
    """Nearest usable ED for every DA.

    times:  (n_das, n_eds) minutes; np.inf where a DA cannot reach an ED
    usable: (n_eds,) True where the ED may be chosen
    Returns (minutes, ed_index); minutes = inf and index = -1 where nothing is reachable.
    """
    masked = np.where(usable[None, :], times, np.inf)
    index = masked.argmin(axis=1)
    minutes = masked[np.arange(len(times)), index]
    index = np.where(np.isinf(minutes), -1, index)
    return minutes, index


def origin_changes(times, operating, unavailable):
    """Continuous and intermittent nearest-ED times, additional minutes and status per DA.

    operating:   (n_eds,) True for EDs that exist in this interval (continuous comparator)
    unavailable: (n_eds,) True for EDs interrupted in this interval
    status: ok | no_reachable_ed (no ED at all) | no_eligible_ed (only interrupted EDs)
    """
    t_c, ed_c = nearest(times, operating)
    t_i, ed_i = nearest(times, operating & ~unavailable)
    status = np.where(np.isinf(t_c), "no_reachable_ed",
                      np.where(np.isinf(t_i), "no_eligible_ed", "ok"))
    with np.errstate(invalid="ignore"):
        delta = np.where(status == "ok", t_i - t_c, np.nan)
    delta = np.where(np.abs(delta) < TOLERANCE_MIN, 0.0, delta)
    return pd.DataFrame({"t_c": t_c, "t_i": t_i, "delta": delta, "ed_c": ed_c, "ed_i": ed_i,
                         "status": status})


def municipal_r1(changes, origins):
    """R1 and its coverage per municipality, for one interval.

    changes: one row per DA in the time table (index da_id): delta, status
    origins: one row per DA in the study (da_id, municipality, pop, road_status);
             DAs missing from `changes` (no road connection) keep their road status
    """
    df = origins.set_index("da_id")[["municipality", "pop", "road_status"]].join(
        changes[["delta", "status"]], how="left")
    status = np.where(df["road_status"] != "ok", df["road_status"], df["status"])
    known_pop = df["pop"].notna() & (df["pop"] > 0)
    contributing = (status == "ok") & df["delta"].notna() & known_pop
    parts = pd.DataFrame({
        "municipality": df["municipality"],
        "n_das": 1,
        "n_contributing": contributing,
        "pop_known": df["pop"].fillna(0),
        "pop_contributing": np.where(contributing, df["pop"], 0.0),
        "n_missing_pop": df["pop"].isna(),
        "n_no_road": status == "no_road_connection",
        "n_no_eligible": status == "no_eligible_ed",
        "n_affected": contributing & (df["delta"] > 0),
        "weighted": np.where(contributing, df["pop"] * df["delta"], 0.0),
    })
    out = parts.groupby("municipality").sum()
    count_cols = ["n_das", "n_contributing", "n_missing_pop", "n_no_road", "n_no_eligible",
                  "n_affected"]
    out[count_cols] = out[count_cols].astype(int)
    has_pop = out["pop_contributing"] > 0
    out["r1"] = (out["weighted"] / out["pop_contributing"].where(has_pop)).where(has_pop)
    return out.drop(columns="weighted").reset_index()


def availability_intervals(windows, eds, start, end, unavailable_statuses):
    """Split [start, end) at every window boundary; say which EDs exist and which are out.

    windows: ed_id, status, start, end (datetimes)
    eds:     ed_id, open_from, open_to (datetimes or NaT)
    Returns one row per interval: start, end, hours, operating (bool array over eds order),
    unavailable (bool array). Neighbouring intervals with the same state are joined.
    """
    ed_ids = list(eds["ed_id"])
    position = {e: i for i, e in enumerate(ed_ids)}
    w = windows[windows["status"].isin(unavailable_statuses)].copy()
    w["start"] = w["start"].clip(lower=start, upper=end)
    w["end"] = w["end"].clip(lower=start, upper=end)
    w = w[w["end"] > w["start"]]

    open_from = eds["open_from"].fillna(start).clip(lower=start, upper=end)
    open_to = eds["open_to"].fillna(end).clip(lower=start, upper=end)

    cuts = sorted(set([start, end]) | set(w["start"]) | set(w["end"])
                  | set(open_from) | set(open_to))
    events = {}
    for ed, s, e in zip(w["ed_id"], w["start"], w["end"]):
        events.setdefault(s, []).append((position[ed], +1))
        events.setdefault(e, []).append((position[ed], -1))

    count = np.zeros(len(ed_ids), dtype=int)
    rows = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        for i, step in events.get(a, []):
            count[i] += step
        operating = ((open_from <= a) & (open_to > a)).to_numpy()
        unavailable = (count > 0) & operating
        if rows and rows[-1]["end"] == a and np.array_equal(rows[-1]["operating"], operating) \
                and np.array_equal(rows[-1]["unavailable"], unavailable):
            rows[-1]["end"] = b
        else:
            rows.append({"start": a, "end": b, "operating": operating,
                         "unavailable": unavailable.copy()})
    out = pd.DataFrame(rows)
    out["hours"] = (out["end"] - out["start"]).dt.total_seconds() / 3600
    return out


def episodes(affected):
    """Number of runs of consecutive True values (intervals touch, so a run = one episode)."""
    a = np.asarray(affected, dtype=bool)
    return int(a[0] + (a[1:] & ~a[:-1]).sum()) if len(a) else 0


# ---------------------------------------------------------------------------
# Running the whole province
# ---------------------------------------------------------------------------

def load_inputs():
    long = pd.read_csv(TIMES_CSV)
    times = long.pivot(index="da_id", columns="ed_id", values="minutes")
    eds = pd.read_csv(EDS_CSV, dtype={"open_from": str, "open_to": str})
    eds["open_from"] = pd.to_datetime(eds["open_from"])
    eds["open_to"] = pd.to_datetime(eds["open_to"])
    times = times[eds["ed_id"]]                      # columns in eds.csv order

    origins = pd.read_csv(ORIGINS_CSV).merge(
        pd.read_csv(ORIGIN_STATUS_CSV)[["da_id", "status"]], on="da_id", how="left")
    origins = origins.rename(columns={"status": "road_status", "pop2021": "pop"})
    origins["municipality"] = origins["csd_name"] + " (" + origins["csd_type"] + ")"

    windows = pd.read_csv(WINDOWS_CSV, parse_dates=["start", "end"])
    snapshots = pd.read_csv(SNAPSHOTS_CSV, parse_dates=["snapshot_date"])
    period = (snapshots["snapshot_date"].min(), snapshots["snapshot_date"].max())
    return times, eds, origins, windows, period


def second_nearest(times, operating):
    """Index of the second-nearest operating ED per DA (fixed comparator, A2)."""
    masked = np.where(operating[None, :], times, np.inf)
    return np.argsort(masked, axis=1)[:, 1]


def run_scenario(name, times, eds, origins, windows, period):
    intervals = availability_intervals(windows, eds, *period, SCENARIOS[name])
    t = times.to_numpy()
    da_ids = times.index.to_numpy()
    pop = origins.set_index("da_id")["pop"].reindex(da_ids).to_numpy()

    cache = {}
    r1_rows, interval_rows = [], []
    hours_aff = np.zeros(len(da_ids))
    delta_hours = np.zeros(len(da_ids))
    max_delta = np.zeros(len(da_ids))
    near_out_hours = np.zeros(len(da_ids))       # D12: nearest ED unavailable
    both_out_hours = np.zeros(len(da_ids))       #      ... and second-nearest too
    second_cache = {}

    for k, row in intervals.iterrows():
        key = (row["operating"].tobytes(), row["unavailable"].tobytes())
        if key not in cache:
            changes = origin_changes(t, row["operating"], row["unavailable"])
            changes.index = da_ids
            muni = municipal_r1(changes, origins)
            cache[key] = (changes, muni)
        changes, muni = cache[key]

        h = row["hours"]
        d = changes["delta"].fillna(0).to_numpy()
        hours_aff += h * (d > 0)
        delta_hours += h * d
        max_delta = np.maximum(max_delta, d)

        op_key = row["operating"].tobytes()
        if op_key not in second_cache:
            second_cache[op_key] = second_nearest(t, row["operating"])
        ed_c = changes["ed_c"].to_numpy()
        near_out = (ed_c >= 0) & row["unavailable"][np.clip(ed_c, 0, None)]
        both_out = near_out & row["unavailable"][second_cache[op_key]]
        near_out_hours += h * near_out
        both_out_hours += h * both_out

        hit = muni[muni["r1"] > 0]
        r1_rows.append(hit.assign(scenario=name, interval_id=k)[
            ["scenario", "interval_id", "municipality", "r1", "n_affected"]])
        interval_rows.append({
            "scenario": name, "interval_id": k, "start": row["start"], "end": row["end"],
            "hours": h, "n_unavailable": int(row["unavailable"].sum()),
            "unavailable_eds": ";".join(eds["ed_id"][row["unavailable"]]),
            "n_municipalities_affected": len(hit),
            "pop_affected": float(np.nansum(pop * (d > 0)))})

    intervals_out = pd.DataFrame(interval_rows)
    r1 = pd.concat(r1_rows, ignore_index=True)
    origin_summary = pd.DataFrame({
        "scenario": name, "da_id": da_ids, "hours_affected": hours_aff,
        "mean_delta_when_affected": np.where(hours_aff > 0, delta_hours / np.where(
            hours_aff > 0, hours_aff, 1), np.nan),
        "max_delta": max_delta,
        "hours_nearest_out": near_out_hours, "hours_nearest_and_second_out": both_out_hours})
    coverage = next(iter(cache.values()))[1].drop(columns=["r1", "n_affected", "n_no_eligible"])
    return intervals_out, r1, origin_summary, coverage, len(cache)


def municipal_summary(name, intervals, r1, coverage, total_hours):
    """R3 per municipality: hours and episodes with R1 > 0, max and time-weighted R1."""
    hours = intervals.set_index("interval_id")["hours"]
    rows = []
    for muni, g in r1.groupby("municipality"):
        g = g.sort_values("interval_id")
        h = hours.loc[g["interval_id"]].to_numpy()
        flags = np.zeros(len(hours), dtype=bool)
        flags[g["interval_id"].to_numpy()] = True
        rows.append({"scenario": name, "municipality": muni,
                     "hours_affected": h.sum(), "share_of_period": h.sum() / total_hours,
                     "episodes": episodes(flags), "max_r1": g["r1"].max(),
                     "mean_r1_when_affected": (g["r1"].to_numpy() * h).sum() / h.sum(),
                     "mean_r1_whole_period": (g["r1"].to_numpy() * h).sum() / total_hours})
    out = coverage[["municipality"]].merge(pd.DataFrame(rows), on="municipality", how="left")
    out["scenario"] = name
    out[["hours_affected", "share_of_period", "episodes"]] = out[
        ["hours_affected", "share_of_period", "episodes"]].fillna(0)
    # R1 is unavailable (not 0) where no DA contributes
    no_r1 = coverage.set_index("municipality")["pop_contributing"].reindex(
        out["municipality"]).to_numpy() == 0
    out.loc[no_r1, "mean_r1_whole_period"] = np.nan
    out.loc[~no_r1, "mean_r1_whole_period"] = out.loc[~no_r1, "mean_r1_whole_period"].fillna(0)
    return out


def report(results, coverage, origins, period, total_hours):
    r.title("build_access", "additional minutes to the nearest eligible ED (R1, R2, R3)")

    r.section("Study period and coverage")
    r.line("period", f"{period[0]:%Y-%m-%d} to {period[1]:%Y-%m-%d}",
           f"{total_hours:,.0f} hours")
    r.line("municipalities", len(coverage))
    r.line("DAs", int(coverage["n_das"].sum()))
    r.line("DAs contributing to R1", int(coverage["n_contributing"].sum()),
           f"{coverage['pop_contributing'].sum():,.0f} people")
    r.line("DAs with no road connection", int(coverage["n_no_road"].sum()),
           "left out of R1, never 0")
    no_r1 = coverage[coverage["pop_contributing"] == 0]
    r.line("municipalities with R1 unavailable", len(no_r1),
           ", ".join(no_r1["municipality"]) if len(no_r1) else "")

    for name, (intervals, r1, origin_summary, summary, n_configs) in results.items():
        r.section(f"Scenario {name}: unavailable = {', '.join(sorted(SCENARIOS[name]))}")
        r.line("intervals", len(intervals), f"{n_configs:,} distinct ED states")
        any_out = intervals["n_unavailable"] > 0
        r.line("hours with any ED unavailable", f"{intervals.loc[any_out, 'hours'].sum():,.0f}",
               f"{intervals.loc[any_out, 'hours'].sum() / total_hours:.0%} of the period")
        r.line("max EDs unavailable at once", int(intervals["n_unavailable"].max()))
        affected = summary[summary["hours_affected"] > 0]
        r.line("municipalities ever affected", len(affected), f"of {len(summary)}")
        r.line("DAs ever affected", int((origin_summary["hours_affected"] > 0).sum()))
        person_hours = (origin_summary.set_index("da_id")["hours_affected"]
                        * origins.set_index("da_id")["pop"]).sum()
        r.line("person-hours with extra travel", f"{person_hours:,.0f}")
        r.line("largest R1 (minutes)", f"{r1['r1'].max():.1f}",
               r1.loc[r1["r1"].idxmax(), "municipality"])
        near = origin_summary["hours_nearest_out"].sum()
        both = origin_summary["hours_nearest_and_second_out"].sum()
        r.line("D12: second-nearest also out", f"{both / near:.1%}" if near else "n/a",
               "of DA-hours whose nearest ED is out")
        r.line("top municipalities by hours affected")
        top = affected.sort_values("hours_affected", ascending=False).head(10)
        r.table(top[["municipality", "hours_affected", "episodes", "max_r1",
                     "mean_r1_when_affected"]].round(1), left=["municipality"])

    print(f"\nWrote {OUT_DIR}/intervals.csv, municipal_r1.csv, municipal_coverage.csv, "
          "municipal_summary.csv, origin_summary.csv")


def main():
    times, eds, origins, windows, period = load_inputs()
    total_hours = (period[1] - period[0]).total_seconds() / 3600

    results = {}
    for name in SCENARIOS:
        intervals, r1, origin_summary, coverage, n_configs = run_scenario(
            name, times, eds, origins, windows, period)
        summary = municipal_summary(name, intervals, r1, coverage, total_hours)
        results[name] = (intervals, r1, origin_summary, summary, n_configs)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pd.concat([v[0] for v in results.values()]).to_csv(OUT_DIR / "intervals.csv", index=False)
    pd.concat([v[1] for v in results.values()]).round({"r1": 3}).to_csv(
        OUT_DIR / "municipal_r1.csv", index=False)
    coverage.to_csv(OUT_DIR / "municipal_coverage.csv", index=False)
    pd.concat([v[3] for v in results.values()]).round(3).to_csv(
        OUT_DIR / "municipal_summary.csv", index=False)
    pd.concat([v[2] for v in results.values()]).round(3).to_csv(
        OUT_DIR / "origin_summary.csv", index=False)

    report(results, coverage, origins, period, total_hours)


if __name__ == "__main__":
    main()
