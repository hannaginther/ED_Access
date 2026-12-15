"""Build the list of Alberta emergency departments (EDs).

    Reads:   data/raw/facility/ahs_ed_list/ed_service_list_all_da4d913f8fa6.html  (102 EDs)
             data/raw/facility/odhf_v1.1/odhf_v1.1.csv                            (coordinates)
             data/interim/ahs/ed_notices.csv                                      (notice spellings)
             data/curated/ed_fixes.csv            hand fixes per ED (optional)
             data/curated/notice_name_fixes.csv   hand fixes per notice spelling (optional)
    Writes:  data/curated/eds.csv                 one row per ED
             data/interim/facility/eds_review.csv everything that still needs a person

Hand fixes live in their own files, so rerunning this script never erases them.

Run from the project folder:
    python scripts/build_eds.py

Suggested order: A to H, then main.
"""

import difflib
from pathlib import Path
import re

import pandas as pd

import report as r
import step_figures as fig


ED_LIST_HTML = "data/raw/facility/ahs_ed_list/ed_service_list_all_da4d913f8fa6.html"
ODHF_CSV = "data/raw/facility/odhf_v1.1/odhf_v1.1.csv"
ED_NOTICES_CSV = "data/interim/ahs/ed_notices.csv"
ED_FIXES_CSV = "data/curated/ed_fixes.csv"
NOTICE_NAME_FIXES_CSV = "data/curated/notice_name_fixes.csv"
EDS_CSV = "data/curated/eds.csv"
REVIEW_CSV = "data/interim/facility/eds_review.csv"

OUTPUT_COLUMNS = [
    "ed_id", "ahs_id", "ed_name", "town", "latitude", "longitude",
    "coord_source", "odhf_index", "odhf_name", "notice_names",
    "blank_name_notice_ids", "open_from", "open_to", "notes",
]


def read_ahs_eds():
    """The 102 EDs on the AHS list: ed_id, ahs_id, ed_name, sorted by name."""

    with open(ED_LIST_HTML, encoding="utf-8") as f:
        text = f.read()

    ahs_facilities = re.findall(
        r'serviceAtFacilityID=(\d+)#contentStart">([^<]+)', text)

    facilities_df = pd.DataFrame(
        ahs_facilities, columns=["ahs_id", "ed_name"], index=None)
    facilities_df = facilities_df.sort_values(
        "ed_name").reset_index(drop=True)
    facilities_df["ed_id"] = [
        f"ED{i:03d}" for i in range(1, len(facilities_df)+1)]
    return facilities_df


def normalize_name(name):
    """A simplified name for comparing: "St. Mary's Hospital" -> "st marys hospital"."""
    name = name.lower().replace("&", " and ").replace("'", "")
    name = re.sub(r"[^a-z0-9 ]", " ", name)
    name = " ".join(name.split())
    return name


def load_odhf_hospitals():
    """Alberta hospitals from ODHF (141 rows)."""
    # encoding_errors="replace": a few characters in ODHF aren't valid UTF-8
    odhf = pd.read_csv(ODHF_CSV, dtype=str, keep_default_na=False,
                       encoding_errors="replace")

    # each comparison gives True/False per row; & keeps rows where both are True
    is_alberta = odhf["province"] == "ab"
    is_hospital = odhf["odhf_facility_type"] == "Hospitals"
    hospitals = odhf[is_alberta & is_hospital].copy()

    hospitals["norm_name"] = hospitals["facility_name"].apply(normalize_name)
    return hospitals


def match_to_odhf(eds, hospitals):
    """Add town, coordinates and ODHF details for every ED whose name matches exactly."""
    eds = eds.copy()
    eds["norm_name"] = eds["ed_name"].apply(normalize_name)

    # only the ODHF columns we keep, renamed to our names
    odhf_part = hospitals[["norm_name", "index", "facility_name", "city",
                           "latitude", "longitude"]]
    odhf_part = odhf_part.rename(columns={"index": "odhf_index",
                                          "facility_name": "odhf_name",
                                          "city": "town"})

    eds = eds.merge(odhf_part, on="norm_name", how="left").fillna("")
    if len(eds) != 102:
        raise ValueError(f"expected 102 EDs after matching, got {len(eds)}")

    eds["town"] = eds["town"].str.title()
    eds["coord_source"] = ""
    eds.loc[eds["latitude"] != "", "coord_source"] = "ODHF v1.1"
    return eds


def suggest_match(ed_name, hospitals):
    """The closest ODHF name, as a SUGGESTION only, or "" if nothing is close.

    Never accepted automatically: on this data it pairs Consort with Ponoka and
    Killam with Lamont. Suggestions go to the review list for a person to check.
    """
    close = difflib.get_close_matches(normalize_name(ed_name),
                                      list(hospitals["norm_name"]), n=1, cutoff=0.6)
    if not close:
        return ""
    hospital = hospitals[hospitals["norm_name"] == close[0]].iloc[0]
    return f"{hospital['facility_name']} (ODHF {hospital['index']})"


def apply_ed_fixes(eds):
    """Overwrite values with the hand fixes in ED_FIXES_CSV, matched on ahs_id.

    Only non-blank cells count: a blank cell means "keep what the script found".
    """
    if not Path(ED_FIXES_CSV).exists():
        return eds

    fixes = pd.read_csv(ED_FIXES_CSV, dtype=str, keep_default_na=False)
    for fix in fixes.to_dict("records"):
        is_this_ed = eds["ahs_id"] == fix["ahs_id"]
        if not is_this_ed.any():
            print(
                f"  warning: ed_fixes.csv has unknown ahs_id {fix['ahs_id']}")
            continue
        for column, value in fix.items():
            if column != "ahs_id" and value != "":
                eds.loc[is_this_ed, column] = value
    return eds


def add_notice_names(eds):
    """Add notice_names: every spelling of each ED in ed_notices.csv, joined with "|".

    Also adds blank_name_notice_ids: notices with no facility name, matched by town.
    Returns (eds, unmatched), where unmatched lists spellings that match no ED.
    """
    notices = pd.read_csv(ED_NOTICES_CSV, dtype=str, keep_default_na=False)

    # a few notices have no facility name (just a non-breaking space): handled by town below
    is_blank = notices["facility_name"].str.strip() == ""
    spellings = sorted(notices.loc[~is_blank, "facility_name"].unique())

    # lookups: normalised ED name -> ahs_id, and hand fixes: spelling -> ahs_id
    ahs_id_by_norm = dict(
        zip(eds["ed_name"].apply(normalize_name), eds["ahs_id"]))
    fixed = {}
    if Path(NOTICE_NAME_FIXES_CSV).exists():
        fixes = pd.read_csv(NOTICE_NAME_FIXES_CSV,
                            dtype=str, keep_default_na=False)
        fixed = dict(zip(fixes["notice_name"], fixes["ahs_id"]))

    spellings_by_ahs_id = {}
    unmatched = []
    for spelling in spellings:
        if spelling in fixed:
            # "" = checked by hand: not an ED on the list
            ahs_id = fixed[spelling]
        else:
            ahs_id = ahs_id_by_norm.get(normalize_name(spelling), None)
        if ahs_id is None:
            unmatched.append(spelling)
        elif ahs_id != "":
            spellings_by_ahs_id.setdefault(ahs_id, []).append(spelling)

    eds["notice_names"] = eds["ahs_id"].apply(
        lambda a: "|".join(spellings_by_ahs_id.get(a, [])))

    # blank-name notices: give each to the ED in its town, but only if the town has exactly one ED
    ed_towns = eds["town"].str.lower().str.replace(".", "", regex=False)
    blank_ids_by_ahs_id = {}
    for notice in notices[is_blank].to_dict("records"):
        town = notice["town"].lower().replace(".", "")
        in_town = eds.loc[ed_towns == town, "ahs_id"]
        if len(in_town) == 1:
            blank_ids_by_ahs_id.setdefault(
                in_town.iloc[0], []).append(notice["notice_id"])
        else:
            unmatched.append(
                f"(blank name) {notice['notice_id']}, {notice['town']}")

    eds["blank_name_notice_ids"] = eds["ahs_id"].apply(
        lambda a: "|".join(blank_ids_by_ahs_id.get(a, [])))
    return eds, unmatched


def count_rows(path):
    """Rows in an optional hand-fix file (0 if it doesn't exist)."""
    return len(pd.read_csv(path, dtype=str)) if Path(path).exists() else 0


def write_outputs(eds, review_rows, hospitals):
    """Write eds.csv and the review list, and print a summary."""
    eds[OUTPUT_COLUMNS].to_csv(EDS_CSV, index=False)

    Path(REVIEW_CSV).parent.mkdir(parents=True, exist_ok=True)
    review = pd.DataFrame(review_rows, columns=[
                          "ed_id", "name", "problem", "suggestion"])
    review.to_csv(REVIEW_CSV, index=False)

    n_spellings = eds["notice_names"].str.split("|").map(lambda x: len([n for n in x if n])).sum()
    n_blank = eds["blank_name_notice_ids"].str.split("|").map(lambda x: len([n for n in x if n])).sum()

    r.title("build_eds", "one row per Alberta emergency department (ED), with location and notice spellings")

    r.section("Inputs")
    r.line(ED_LIST_HTML, note=f"AHS ED list, {len(eds)} EDs")
    r.line(ODHF_CSV, note=f"{len(hospitals)} Alberta hospitals with coordinates")
    r.line(ED_NOTICES_CSV, note="facility names as written in the notices")
    r.line(ED_FIXES_CSV, note=f"{count_rows(ED_FIXES_CSV)} rows of hand fixes")
    r.line(NOTICE_NAME_FIXES_CSV, note=f"{count_rows(NOTICE_NAME_FIXES_CSV)} rows of hand fixes")

    r.section("Coordinates")
    sources = eds["coord_source"].replace("", "(missing)").value_counts()
    r.table(pd.DataFrame({"source": sources.index, "EDs": sources.values}), left=["source"])

    r.section("Notices matched to EDs")
    r.line("EDs with at least one notice", int(((eds["notice_names"] != "") | (eds["blank_name_notice_ids"] != "")).sum()))
    r.line("notice spellings matched", int(n_spellings))
    r.line("blank-name notices by town", int(n_blank), "town has exactly one ED")

    r.section(f"Still needs a person: {len(review)} rows -> {REVIEW_CSV}")
    if len(review):
        r.table(review, left=["name", "problem", "suggestion"])
    else:
        r.line("nothing to review")

    r.head(EDS_CSV, eds, ["ed_id", "ahs_id", "ed_name", "town", "latitude", "longitude", "coord_source"],
           left=["ed_name", "town", "coord_source"])


def show_steps(eds):
    """Quick-look map: every ED, and which ones have ever had a notice."""
    located = eds[eds["latitude"] != ""]
    noticed = (located["notice_names"] != "") | (located["blank_name_notice_ids"] != "")
    fig.map_figure("build_eds", "01_ed_locations", "Alberta emergency departments", layers=[
        {"df": located[~noticed], "color": fig.BLUE, "size": 42,
         "label": f"No AHS notice ({int((~noticed).sum())})"},
        {"df": located[noticed], "color": fig.ORANGE, "size": 42,
         "label": f"At least one notice ({int(noticed.sum())})"}],
        note="Notices from all saved AHS pages, not only the study year")


def main():
    r.start("build_eds", "List every Alberta ED with its location and the names used in notices.")
    r.step("Reading the saved AHS list of EDs")
    eds = read_ahs_eds()
    r.step(f"Looking up coordinates for {len(eds)} EDs in the national facility file (ODHF)")
    hospitals = load_odhf_hospitals()
    eds = match_to_odhf(eds, hospitals)
    r.step(f"{int((eds['latitude'] != '').sum())} EDs matched by name. Applying the hand fixes")
    for column in ["open_from", "open_to", "notes"]:
        eds[column] = ""
    eds = apply_ed_fixes(eds)
    r.step("Matching the facility names written in notices to EDs")
    eds, unmatched = add_notice_names(eds)

    r.step("Listing anything that still needs a person to check")
    review_rows = []
    for ed in eds.to_dict("records"):
        if ed["latitude"] == "":
            if ed["odhf_index"] == "":
                problem = "no ODHF match"
                suggestion = suggest_match(ed["ed_name"], hospitals)
            else:
                problem = "ODHF match has no coordinates"
                suggestion = f"{ed['odhf_name']} (ODHF {ed['odhf_index']})"
            review_rows.append({"ed_id": ed["ed_id"], "name": ed["ed_name"],
                                "problem": problem, "suggestion": suggestion})

    ed_names = list(eds["ed_name"])
    for spelling in unmatched:
        close = difflib.get_close_matches(spelling, ed_names, n=1, cutoff=0.6)
        review_rows.append({"ed_id": "", "name": spelling,
                            "problem": "notice spelling matches no ED",
                            "suggestion": close[0] if close else ""})

    r.step("Drawing the quick-look map")
    show_steps(eds)
    r.step("Writing eds.csv and the review list")
    write_outputs(eds, review_rows, hospitals)


if __name__ == "__main__":
    main()
