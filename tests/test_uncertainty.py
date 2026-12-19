import pandas as pd
import numpy as np
from run_year import START, stress_segments, events, run, assess


def test_protected_union():
    def windows(rows):
        return pd.DataFrame([dict(ed_id='a',status=s,start=START+pd.Timedelta(hours=a),
            end=START+pd.Timedelta(hours=b),notice_id=str(i)) for i,(s,a,b) in enumerate(rows)])
    w=windows([('closed',8,10),('virtual',10,14)])
    x=windows([('excluded',9,12),('excluded',12,16),('excluded',12,16)])
    seg=stress_segments(w,x)
    for col,h in [('closed',2),('virtual',4),('excluded',7),('upper',8),('B_bound',4)]:
        assert seg.loc[seg[col],'hours'].sum()==h
    assert not (seg.virtual & seg.B_bound).any()
    assert seg.excluded_ids.str.contains('1[|]2').any()


def test_annual_weighting_and_separate_episodes():
    o=pd.DataFrame(dict(da_id=[1,2],municipality='town',pop2021=[100,300],
                        pop_source='census',sac_type=1,status='ok'))
    eds=pd.DataFrame(dict(ed_id=['a','b']))
    p=np.zeros((2,2,5))
    p[:,:,0]=[[10,40],[18,10]]
    w=pd.DataFrame(dict(ed_id='a',status='closed',start=[START, START+pd.Timedelta(hours=2)],
                        end=[START+pd.Timedelta(hours=i) for i in [1,3]]))
    m,_,r,_=run(o,eds,p,events(w,eds,{'closed'}))
    assert r.r1_minutes.max()==7.5
    assert m.affected_ph.item()==200 and m.episodes.item()==2
    assert m.r1_affected_min.item()==30 and m.hours_per_resident.item()==.5


def test_coverage_first():
    m=pd.DataFrame(dict(municipality=list('abcd'),affected_ph=[49,50,51,0],
                        episodes=1,hours_per_resident=1.,r3_status=['affected']*3+['insufficient coverage']))
    assert assess(m,m.assign(affected_ph=100)).r3_status.tolist()==[
        'not assessable','affected','affected','insufficient coverage']
