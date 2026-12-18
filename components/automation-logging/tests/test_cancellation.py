"""Cancelled executions remain visible without advancing work or failing SLOs."""
from datetime import timedelta
import pytest
from automation_logging import analytics, reliability, triggers, validate
from factories import NOW, T, automation_entry, manifest_dict, manifest, data_of, run_record, lifecycle_record, signals_of
from test_named_pipelines import setup, outcome


@pytest.mark.parametrize('match_status',['success','any','cancelled'])
def test_cancelled_named_chain_never_advances_even_matching_any_status(match_status):
    m,first=setup()
    m['pipelines']['daily']['steps'][0]['on_status']=match_status
    first['pipeline_digest']=triggers._pipeline_digest(m, 'daily')
    cancelled=outcome(first,status='cancelled')
    doc,stats=triggers.compute({'triggers':[first]},data_of(cancelled),m,NOW)
    assert stats['added']==0
    assert doc['triggers']==[first]


def test_cancelled_run_cannot_emit_or_match_a_legacy_trigger_rule():
    m=manifest_dict({'auto-a':automation_entry(),'auto-b':automation_entry(
        slots=[{'id':'poll','type':'poll','every_minutes':5}],
        triggers=[{'on_automation':'auto-a','on_status':'cancelled','slot':'poll'}])})
    record=run_record('auto-a',NOW-timedelta(minutes=1),status='cancelled',extra_events=[
        {'ts':NOW.isoformat(),'event':'trigger','data':{'target':'auto-b','params':{'invoice':'123'}}}])
    doc,stats=triggers.compute(None,data_of(record),m,NOW)
    assert stats['added']==0 and doc['triggers']==[]


def test_cancelled_ingest_is_valid_and_excluded_from_failure_denominator():
    success=run_record('auto-a',T(1,9,1),status='success')
    cancelled=run_record('auto-a',T(0,9,1),status='cancelled',hung_detected=True)
    assert validate._validate_run(cancelled) is None
    counts=analytics.status_counts([success,cancelled])
    assert counts['total']==2 and counts['cancelled']==1 and counts['success']==1
    assert counts['failed']==0 and counts['hung']==0 and counts['success_rate']==1.0
    assert reliability.series([success,cancelled])==[success]


def test_intentionally_cancelled_scheduled_run_is_not_missed_or_failed():
    cancelled=run_record('auto-a',T(0,9,1),status='cancelled')
    data=data_of(cancelled,lifecycle_record('installed','auto-a','VDI-1',T(0,8)))
    signals,report,_=signals_of(data,manifest())
    assert not {s['type'] for s in signals}&{'FAILED','HUNG','SLOW','MISSED'}
    assert report['fleet']['cancelled']==1
