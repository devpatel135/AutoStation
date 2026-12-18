"""A trigger cannot grant itself a reviewed pipeline approval."""
import json
from wrapper_core import selfheal,manifest as mf
from wrapper_core.paths import Paths
from test_runner import setup_reg


def test_exact_reviewed_approval_required_even_for_forged_trigger_fields(registry):
    setup_reg(registry,schedule={'timezone':'UTC','slots':[{'id':'poll','type':'poll','every_minutes':5}]})
    definition={'model':'event-chain','enabled':True,'require_authenticated_runs':True,'steps':[
        {'automation':'auto-b','slot':'poll','ring':'pilot'},
        {'automation':'auto-a','slot':'poll','ring':'pilot','approval_required':True}]}
    manifest={'pipelines':{'daily':definition}}
    digest=mf.pipeline_digest(manifest,'daily');run_id='a'*32
    trigger={'id':'gated','automation':'auto-a','slot':'poll','ring':'pilot','pipeline':'daily',
        'pipeline_run':run_id,'pipeline_step':1,'pipeline_digest':digest,
        'approved':True,'actor':'github:owner','params':{'approved':'true'}}
    (registry.root/'triggers.json').write_text(json.dumps({'triggers':[trigger]}))
    pending=lambda:selfheal.pending_triggers(Paths(),str(registry.root),None,'auto-a',manifest)
    assert pending()==[]
    decision={'pipeline':'daily','pipeline_run':run_id,'step':1,'digest':digest,'decision':'approve',
              'actor':'github:reviewer','reason':'Approved after review','decided_at':'2026-12-18T12:00:00Z'}
    manifest['pipeline_decisions']={run_id+':1':decision}
    assert pending()==[trigger]
    for change in ({'decision':'reject'},{'pipeline_run':'b'*32},{'step':0},{'digest':'0'*64},{'actor':'caller-forged'}):
        manifest['pipeline_decisions'][run_id+':1']={**decision,**change}
        assert pending()==[]


def test_unrelated_team_enrollment_changes_do_not_stop_authenticated_chain():
    import copy
    definition={'model':'event-chain','enabled':True,'require_authenticated_runs':True,'steps':[
        {'automation':'auto-a','ring':'pilot','slot':'poll'}, {'automation':'auto-b','ring':'pilot','slot':'poll'}]}
    device={'public_key':'a'*64,'status':'active','host':'fixture-host','automations':['auto-a'],'rings':['pilot']}
    manifest={'pipelines':{'daily':definition},'telemetry':{'devices':{'team-a':device}}}
    baseline=mf.pipeline_digest(manifest,'daily')
    devices=manifest['telemetry']['devices']
    devices['team-b']={**device,'automations':['other-team-auto']}
    devices['same-auto-other-ring']={**device,'rings':['dev']}
    assert mf.pipeline_digest(manifest,'daily')==baseline
    devices['team-b']['status']='revoked'
    assert mf.pipeline_digest(manifest,'daily')==baseline
    for change in ({'status':'revoked'},{'public_key':'b'*64},{'automations':['other-team-auto']},{'rings':['broad']}):
        updated=copy.deepcopy(manifest);updated['telemetry']['devices']['team-a'].update(change)
        assert mf.pipeline_digest(updated,'daily')!=baseline
