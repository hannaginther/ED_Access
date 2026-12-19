"""Record the inspection of the ten largest differences, tied to the reviewed cases."""
import pandas as pd
from run_validation import OUT, save
import report as log
import step_figures as fig

WABASCA = {48170384,48170382,48170271,48170279,48170278,48170383,48170274,48170273,48170275}


def main():
    log.start("review_routes", "Record what was found in the ten largest disagreements with Valhalla.")
    log.step("Checking these are the same ten origins that were reviewed")
    x = pd.read_csv(OUT/"largest_errors.csv")
    assert set(x.da_id)==WABASCA | {48040046}, "Changed cases require fresh inspection"
    assert (x.model_base_ed==x.ref_base_ed).all() and (x.model_open_ed==x.ref_open_ed).all()
    x["model_open_kph"] = 60*x.model_open_km/x.model_open_min
    x["ref_open_kph"] = 60*x.ref_open_km/x.ref_open_min
    x["open_km_difference"] = x.ref_open_km-x.model_open_km
    x["classification"] = "unresolved"
    x["diagnosis"] = ("Same Wabasca to Slave Lake substitution. Similar distance, much lower "
                      "effective speed in Valhalla. Check corridor speeds and routing costs against field data.")
    x.loc[x.da_id==48040046,"diagnosis"] = ("Same Oyen to Consort substitution. Valhalla's route is "
        "37 km longer. Inspect road connectivity, permissions and surface before changing speeds.")
    save(x, "inspection", OUT)
    print(x[["da_id","municipality","model_added","ref_added","abs_error"]].round(1).to_string(index=False))
    fig.bars("review_routes", "01_largest_disagreements",
             [f"{r.municipality}, DA {r.da_id}" for r in x.itertuples()], x.abs_error,
             "The ten largest disagreements with Valhalla", "Difference in added minutes", fmt="{:.1f}")
    log.step("Wrote inspection.csv. All ten remain unresolved")


if __name__=="__main__":
    main()
