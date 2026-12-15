"""Build the trip origins: one point per Alberta dissemination area (DA), with its population.

    Reads:   data/raw/census/2021_92-151_X.csv   2021 Census Geographic Attribute File
                                                  (one row per dissemination block, all of Canada)
             data/raw/census/1710015501-symbolsSeparate.csv
                                                  StatCan Table 17-10-0155-01, population estimates
                                                  by census subdivision (CSD), July 1
    Writes:  data/interim/origins/origins.csv    one row per populated Alberta DA

Why 2021: as of Dec 2026 the 2026 Census has released geography only, no population counts.

Missing populations: a blank block population means "not counted", not zero. A
recorded 0 is a true zero. All blanks in Alberta are incompletely enumerated Indian
reserves (DBIR2021 = T). For those, we use StatCan's July 1, 2021 estimate for the whole
reserve and split it evenly across the reserve's DAs (DAs are designed to hold roughly
similar populations).

Run from the project folder:
    python scripts/build_origins.py

"""

import csv
from pathlib import Path

import pandas as pd

import report as r
import step_figures as fig


GAF_CSV = "data/raw/census/2021_92-151_X.csv"
ESTIMATES_CSV = "data/raw/census/1710015501-symbolsSeparate.csv"
ORIGINS_CSV = "data/interim/origins/origins.csv"

ALBERTA = "48"
# official 2021 count; leaves out incompletely enumerated reserves
CENSUS_POP_ALBERTA = 4262635
N_RESERVES_NOT_COUNTED = 8

OUTPUT_COLUMNS = ["da_id", "latitude", "longitude", "pop2021", "pop_source",
                  "csd_name", "csd_type", "sac_type"]

# Statistical Area Classification (SAC) types found in Alberta
SAC_LABELS = {
    "1": "census metropolitan area (CMA)",
    "2": "census agglomeration (CA), tracted",
    "3": "census agglomeration (CA), not tracted",
    "4": "strong metropolitan influence",
    "5": "moderate metropolitan influence",
    "6": "weak metropolitan influence",
    "7": "no metropolitan influence",
}


def read_alberta_blocks():
    """Alberta dissemination blocks (68,167 rows) with the columns we need, short names."""
    blocks = pd.read_csv(GAF_CSV, encoding="latin-1", dtype=str, keep_default_na=False, usecols=[
        "PRUID_PRIDU", "DAUID_ADIDU", "DARPLAT_ADLAT", "DARPLONG_ADLONG",
        "DBPOP2021_IDPOP2021", "DBIR2021_IDRI2021",
        "CSDNAME_SDRNOM", "CSDTYPE_SDRGENRE", "SACTYPE_CSSGENRE"])
    blocks = blocks[blocks["PRUID_PRIDU"] == ALBERTA]

    blocks = blocks.rename(columns={
        "DAUID_ADIDU": "da_id",
        "DARPLAT_ADLAT": "latitude",
        "DARPLONG_ADLONG": "longitude",
        "DBPOP2021_IDPOP2021": "pop",
        "DBIR2021_IDRI2021": "not_counted",
        "CSDNAME_SDRNOM": "csd_name",
        "CSDTYPE_SDRGENRE": "csd_type",
        "SACTYPE_CSSGENRE": "sac_type",
    })

    # blank -> NaN (not 0)
    blocks["pop"] = pd.to_numeric(blocks["pop"], errors="coerce")

    unexplained = blocks["pop"].isna() & (blocks["not_counted"] != "T")
    if unexplained.any():
        raise ValueError(
            f"{unexplained.sum()} blocks have no population but are not flagged as uncounted reserves")
    return blocks


def blocks_to_das(blocks):
    """One row per DA: summed population and the DA's point, municipality and SAC type."""
    # every block in a DA has the same DA point, municipality and SAC type=
    das = blocks.groupby("da_id", as_index=False).agg(
        pop2021=("pop", lambda p: p.sum(min_count=1)),
        latitude=("latitude", "first"),
        longitude=("longitude", "first"),
        csd_name=("csd_name", "first"),
        csd_type=("csd_type", "first"),
        sac_type=("sac_type", "first"),
    )
    das["pop_source"] = "census"
    return das


def read_alberta_estimates():
    """July 1, 2021 population estimate per Alberta CSD, keyed like 'Big Horn 144A (IRI), Alberta'."""
    estimates = {}
    with open(ESTIMATES_CSV, encoding="utf-8-sig", newline="") as f:
        # the file has a title block and footnotes; data rows are Geography, 2021, Symbol, 2022, ...
        for row in csv.reader(f):
            if len(row) == 11 and row[0].endswith(", Alberta"):
                if row[2] != "":
                    raise ValueError(
                        f"symbol '{row[2]}' on 2021 estimate for {row[0]}")
                estimates[row[0]] = int(row[1].replace(",", ""))
    return estimates


def fill_uncounted_reserves(das, estimates):
    """Give each uncounted reserve DA an even share of its reserve's 2021 estimate.

    Returns the filled DAs and one row per reserve (name, estimate, number of DAs) for the report.
    """
    das = das.copy()
    missing = das["pop2021"].isna()
    das["csd_key"] = das["csd_name"] + " (" + das["csd_type"] + "), Alberta"

    reserves = das.loc[missing, "csd_key"].unique()
    if len(reserves) != N_RESERVES_NOT_COUNTED:
        raise ValueError(
            f"expected {N_RESERVES_NOT_COUNTED} uncounted reserves, found {len(reserves)}")
    not_found = [r for r in reserves if r not in estimates]
    if not_found:
        raise ValueError(f"no population estimate for: {not_found}")

    summary = []
    for reserve in reserves:
        rows = das.index[missing & (das["csd_key"] == reserve)].sort_values()
        # whole people: everyone gets the same share, the leftover goes one each to the first DAs
        share, leftover = divmod(estimates[reserve], len(rows))
        das.loc[rows, "pop2021"] = share
        das.loc[rows[:leftover], "pop2021"] += 1
        das.loc[rows, "pop_source"] = "estimate"
        summary.append({"reserve": reserve.removesuffix(", Alberta"),
                        "estimate": estimates[reserve], "das": len(rows)})

    das["pop2021"] = das["pop2021"].astype(int)
    summary = pd.DataFrame(summary).sort_values("estimate", ascending=False)
    return das.drop(columns=["csd_key"]), summary


def drop_empty_das(das):
    """Drop DAs with a recorded population of 0 (no one travels from them)."""
    return das[das["pop2021"] > 0]


def report(blocks, all_das, das, reserves):
    """Print what went in, what was filled or dropped, and what came out."""
    census_pop = das.loc[das["pop_source"] == "census", "pop2021"].sum()
    estimated_pop = das.loc[das["pop_source"] == "estimate", "pop2021"].sum()

    r.title("build_origins", "one trip origin per populated Alberta dissemination area (DA)")

    r.section("Inputs")
    r.line(GAF_CSV, note=f"{len(blocks):,} Alberta blocks in {len(all_das):,} DAs")
    r.line(ESTIMATES_CSV, note="StatCan Table 17-10-0155-01, July 1, 2021")

    r.section("Uncounted reserves: census population blank -> StatCan estimate, split evenly by DA")
    r.table(pd.DataFrame({
        "reserve": reserves["reserve"],
        "estimate": reserves["estimate"].map("{:,}".format),
        "DAs": reserves["das"],
        "per DA": (reserves["estimate"] / reserves["das"]).map("{:,.0f}".format),
    }), left=["reserve"])

    r.section("DAs")
    r.line("in Alberta", len(all_das))
    r.line("dropped (recorded 0)", len(all_das) - len(das))
    r.line("written", len(das), f"{reserves['das'].sum()} of them reserve DAs")

    r.section("Population")
    r.line("census count", int(census_pop), "= official 2021 Alberta count")
    r.line("reserve estimates", int(estimated_pop))
    r.line("total", int(census_pop + estimated_pop))

    r.section("By SAC type (rurality of the DA's municipality)")
    by_sac = das.groupby("sac_type").agg(DAs=("da_id", "size"), population=("pop2021", "sum"))
    r.table(pd.DataFrame({
        "SAC": by_sac.index,
        "meaning": by_sac.index.map(SAC_LABELS),
        "DAs": by_sac["DAs"].map("{:,}".format),
        "population": by_sac["population"].map("{:,}".format),
    }), left=["meaning"])

    r.head(ORIGINS_CSV, das, OUTPUT_COLUMNS, left=["csd_name"])


def show_steps(das):
    """Quick-look figures: where the origins are, and how many people each area type holds."""
    fig.map_figure("build_origins", "01_origins", "Trip origins, one per populated area (DA)", layers=[
        {"df": das, "values": das["pop2021"], "values_label": "Residents, 2021", "size": 7,
         "vmax": das["pop2021"].quantile(0.95)}],
        note="Darker points hold more residents. The top 5% share the darkest shade.")
    people = das.groupby("sac_type")["pop2021"].sum()
    fig.bars("build_origins", "02_population_by_area_type",
             [f"{code}  {SAC_LABELS[code]}" for code in people.index], people,
             "Residents by type of municipality", "Residents, 2021")


def main():
    r.start("build_origins", "Make one trip origin, with its population, per populated Alberta DA.")
    r.step("Reading Alberta blocks from the census file (all of Canada, so a few seconds)")
    blocks = read_alberta_blocks()
    r.step(f"Adding {len(blocks):,} blocks up to dissemination areas (DAs)")
    all_das = blocks_to_das(blocks)
    r.step("Filling reserves the census did not count, from StatCan estimates")
    estimates = read_alberta_estimates()
    filled, reserves = fill_uncounted_reserves(all_das, estimates)
    das = drop_empty_das(filled)
    r.step(f"{len(das):,} of {len(all_das):,} DAs have residents. Checking totals and coordinates")

    # checks before writing
    census_pop = das.loc[das["pop_source"] == "census", "pop2021"].sum()
    if census_pop != CENSUS_POP_ALBERTA:
        raise ValueError(
            f"expected Alberta census population {CENSUS_POP_ALBERTA:,}, got {census_pop:,}")
    if das["pop2021"].isna().any():
        raise ValueError("some DAs still have no population")
    if (das["latitude"] == "").any() or (das["longitude"] == "").any():
        raise ValueError("some DAs have no coordinates")
    if not das["sac_type"].isin(SAC_LABELS.keys()).all():
        raise ValueError(
            f"unexpected SAC types: {sorted(das['sac_type'].unique())}")

    Path(ORIGINS_CSV).parent.mkdir(parents=True, exist_ok=True)
    das[OUTPUT_COLUMNS].to_csv(ORIGINS_CSV, index=False)
    r.step("Checks passed, origins.csv written. Drawing the quick-look figures")
    show_steps(das)
    report(blocks, all_das, das, reserves)


if __name__ == "__main__":
    main()
