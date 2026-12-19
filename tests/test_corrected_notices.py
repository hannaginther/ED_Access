"""Known-case regression after the 16 December source audit, not independent verification."""
import csv
from datetime import date
import pytest
import read_notices as b
import read_notices_corrected as c

rows = {x['notice_id']: x for x in b.study_rows()}
index = b.index_eds()


def single(key):
    x = rows[key]
    return c.read_notice(x, c.facility(x, index))


@pytest.mark.parametrize("key,hours,status", [
    ('Na04f0ade95', [17]*7, 'virtual'), ('N3ba999c0fd', [17,17,2,17,17,17,17], 'virtual'),
    ('N68b8622e26', [10,12], 'virtual'), ('Ndb06c4305f', [144,12], 'virtual'),
    ('N0106ea5af8', [13,13], 'closed'), ('Nb670fa329d', [9.75], 'closed'),
    ('Nc70a0c726e', [24], 'virtual'), ('N8d8423a0e8', [12]*15, 'closed'),
    ('Nc835b0a2f2', [12]*16, 'virtual'), ('Nb4ba3b9806',[12,12,12,12,24,12,12],'virtual'),
    ('N5d8de3ef66',[15,87,15,63,15,15],'closed'), ('Nd69c49777c',[12]*4,'virtual')])
def test_blocks(key, hours, status):
    w, left = single(key)
    assert not left
    assert [a.hours for a in w] == hours
    assert {a.status for a in w} == {status}


def test_clipped_and_mixed():
    w, _ = c.read_rows([rows['Nb670fa329d']], b.YEAR)
    assert [a.hours for a in w] == [1.75]
    w, left = single('N62ab66cb2f')
    assert not left and [(a.status,a.hours) for a in w] == [('closed',12),('virtual',12)]
    assert w[0].end == w[1].start
    assert b.display(w[0].start).startswith('2026-06-04T08:00')


def test_calendar():
    w, left = single('N20d084638f')
    week = [a for a in w if '2025-12-01' <= b.display(a.start) < '2025-12-08']
    assert sorted(a.hours for a in week) == [12]*4+[63]
    assert all(x['reason']=='before_posting' for x in left)
    w, left = single('N4b86f50ab1')
    week = [a for a in w if '2026-01-12' <= b.display(a.start) < '2026-01-19']
    assert [a.hours for a in week] == [12]*4
    assert b.display(week[0].start).startswith('2026-01-12T20:00')
    assert not left and max(a.end for a in w)<=b.instant(date(2026,2,17))


@pytest.mark.parametrize('key', ['N10ee23482f','Nc378854b4b','N8b236e4457','N4996b5f9e9','N24b13af17f'])
def test_no_spurious_missing_time(key):
    w, left = single(key)
    assert w and not left


def test_damage_cannot_bridge():
    x = dict(rows['N0106ea5af8'],notice_id='other',
        reduction='ED closed. April 1 (6 pm) - Aprill 2 (7 am), April 3 (6 pm) - April 4 (7 am).')
    w, left = c.read_notice(x,'test')
    assert left and [a.hours for a in w]==[13]
    assert b.display(w[0].start).startswith('2026-04-03')


def test_exact_conflict_and_partial():
    for key in ['N73380aa901','Nc6568bb396','N1275afeb75','Na01eb70751']:
        w, left = single(key)
        assert not w and left and all('T' in q['start'] and 'T' in q['end'] for q in left)
    for key in ['Nc31b1e5b28','N8b499bf953','N0ebba30248','Nfca857e723']:
        w, left = single(key)
        assert not w and left
    w, left = single('Nfd328d77a6')
    assert len(w)==16 and {q['reason'] for q in left}=={'refers_elsewhere'}


def test_audited_source_screen():
    with open(b.ROOT/'docs/corrections/notice_audit.csv') as f:
        audit = list(csv.DictReader(f))
    assert {a['notice_id'] for a in audit}==set(rows)
    for a in audit:
        key=a['notice_id']
        w, left = single(key)
        if a['expected_blocks']:
            assert len(w)==int(a['expected_blocks']), key
        if w:
            assert sorted({x.status for x in w})==a['expected_isolated_status'].split('|'), key
        else:
            assert left and a['expected_isolated_status']=='excluded', key
