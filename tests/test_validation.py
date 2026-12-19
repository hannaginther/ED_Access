import pandas as pd
import numpy as np
from run_validation import compare, groups


def test_added_minutes_both_boundaries():
    # Closure of 'a' gives reference differences of exactly 1, <1, >1 and >1 min.
    sample = pd.DataFrame(dict(da_id=range(4), unavailable="a", model_base_ed="a",
                               model_open_ed="b", model_added=[6,1,7.001,1]))
    routes = pd.DataFrame([dict(da_id=i, ed_id=chr(97+j), km=j+1,
                   seconds=60 if j==0 else 60+gap if j==1 else 500+j)
                   for i,gap in enumerate([60,59,120,90]) for j in range(15)])
    routes.loc[len(routes)-1, "seconds"] = np.nan
    result = compare(sample, routes)
    assert result.agrees.tolist() == [True, False, False, False]
    assert result.resolved.tolist() == [True, True, True, False]


def test_subgroup_boundaries_and_control_separation():
    sample = pd.DataFrame(dict(cohort=["affected"]*19+["control"], agrees=[True]*9+[False]+[True]*10,
        model_added=20, model_open_min=30, sac_type=[1]*10+[4]*10, eds_60=2, share22=.25, resolved=True))
    g = groups(sample)
    assert g[g.variable=="overall"].n.item() == 19
    assert g[g.variable=="SAC"].verdict.tolist() == ["pass","describe"]
    assert set(g.group) >= {"10-20", "30-60", "at or above", "0-2"}
