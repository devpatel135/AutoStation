"""Named event chains advance only explicit matching operator-issued lineage."""
import copy
from datetime import timedelta
import pytest
from automation_logging import triggers, validate
from factories import NOW, automation_entry, manifest_dict, data_of, run_record


def setup():
    names = ['auto-a', 'auto-b', 'auto-c', 'auto-d']
    autos = {name: automation_entry(slots=[{'id':'poll','type':'poll','every_minutes':5}]) for name in names}
    manifest = manifest_dict(autos)
    definition = {'model':'event-chain','enabled':True,'owner':'team@example.com', 'description':'Chain',
                  'steps':[{'automation':name,'slot':'poll','ring':'pilot','params':{},'on_status':'success'} for name in names]}
    manifest['pipelines']={'daily':definition}
    first = {'id':'operator-1','automation':names[0],'slot':'poll','params':{},'created_at':(NOW-timedelta(hours=1)).isoformat(),
             'source':'operator','depth':0,'pipeline':'daily','pipeline_run':'a'*32,'pipeline_step':0,
             'pipeline_digest':triggers._pipeline_digest(manifest, 'daily'),'ring':'pilot'}
    return manifest, first


def outcome(trigger, **overrides):
    record = run_record(trigger['automation'], NOW-timedelta(minutes=1), ring='pilot',slot='poll',trigger_id=trigger['id'])
    record.update({k:trigger[k] for k in ('pipeline','pipeline_run','pipeline_step','pipeline_digest')})
    record.update(overrides)
    return record


def test_four_step_chain_retains_lineage_and_is_idempotent():
    manifest, first = setup()
    doc={'triggers':[first]}
    for i in range(3):
        current=max(doc['triggers'],key=lambda t:t['pipeline_step'])
        record=outcome(current)
        doc,stats=triggers.compute(doc,data_of(record),manifest,NOW)
        assert stats['added']==1
        following=max(doc['triggers'],key=lambda t:t['pipeline_step'])
        assert following['pipeline_run']=='a'*32
        assert following['pipeline_step']==i+1
        assert following['depth']==i+1
        assert following['ring']=='pilot'
        assert triggers.compute(doc,data_of(record),manifest,NOW)[1]['added']==0
    assert triggers.compute(doc,data_of(outcome(max(doc['triggers'],key=lambda t:t['pipeline_step']))),manifest,NOW)[1]['added']==0


@pytest.mark.parametrize('change', ['ordinary','wrong-ring','wrong-slot','wrong-automation','disabled','paused','edited','forged-lineage','wrong-status','depth','fleet-paused','expired'])
def test_chain_does_not_advance_unrelated_or_changed_work(change):
    manifest, first=setup()
    record=outcome(first)
    if change=='ordinary':
        for key in ('pipeline','pipeline_run','pipeline_step','pipeline_digest'):
            record.pop(key)
    elif change=='wrong-ring': record['ring']='broad'
    elif change=='wrong-slot': record['slot']='another'
    elif change=='wrong-automation': record['automation']='auto-b'
    elif change=='disabled': manifest['pipelines']['daily']['enabled']=False
    elif change=='paused': manifest['automations']['auto-b']['status']='paused'
    elif change=='edited': manifest['pipelines']['daily']['description']='Changed after start'
    elif change=='forged-lineage': record['pipeline_run']='b'*32
    elif change=='wrong-status': record['status']='failed'
    elif change=='depth': first['depth']=3
    elif change=='fleet-paused': manifest['fleet']={'paused':True}
    elif change=='expired': first['created_at']=(NOW-timedelta(days=8)).isoformat()
    assert triggers.compute({'triggers':[first]},data_of(record),manifest,NOW)[1]['added']==0


def test_log_validation_rejects_partial_or_invalid_provenance():
    _,first=setup()
    record=outcome(first)
    assert validate._validate_run(record) is None
    del record['pipeline_digest']
    assert 'pipeline' in validate._validate_run(record)


def test_operator_registry_output_is_accepted_as_pipeline_lineage():
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'automation-registry'))
    from registry import ops
    manifest, _ = setup()
    document={'triggers':[]}
    result=ops.run_pipeline(manifest,'daily','operator verification',{},document,'operator@example.com')
    first=result.extra['trigger']
    # The registry owns trigger creation; logging only advances its explicit lineage.
    first['created_at']=(NOW-timedelta(minutes=2)).isoformat()
    updated,stats=triggers.compute(document,data_of(outcome(first)),manifest,NOW)
    assert stats['added']==1
    successor=next(t for t in updated['triggers'] if t['pipeline_step']==1)
    assert successor['pipeline_run']==first['pipeline_run']
    assert successor['ring']==first['ring']=='pilot'


def test_release_change_stops_existing_pipeline_lineage():
    manifest, first = setup()
    manifest['automations']['auto-b']['rings']['pilot'] = '9.9.9'
    doc, stats = triggers.compute({'triggers': [first]}, data_of(outcome(first)), manifest, NOW)
    assert stats['added'] == 0
