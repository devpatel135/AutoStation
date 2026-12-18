"""Registry -> durable trigger projection -> reviewed gate -> next step."""
import json
import sys
from pathlib import Path
from datetime import timedelta
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'automation-registry'))
from registry import ops
from automation_logging import triggers
from factories import NOW, data_of
from test_named_pipelines import setup, outcome


def start(**step_options):
    manifest,_=setup()
    definition=manifest['pipelines']['daily']
    definition['steps']=definition['steps'][:2]
    definition['output_classification']='public'
    definition['require_authenticated_runs']=True
    from wrapper_core import ed25519
    public=ed25519.keypair_from_seed(bytes(range(32)))[1].hex()
    manifest['telemetry']={'devices':{'device-one':{'public_key':public,'status':'active','host':'VDI-0001','automations':list(manifest['automations']),'rings':['pilot']}}}
    definition['steps'][1].update(step_options)
    document={'triggers':[]}
    first=ops.run_pipeline(manifest,'daily','Start bounded chain',{},document,'operator').extra['trigger']
    first['created_at']=(NOW-timedelta(minutes=3)).isoformat()
    document['pipeline_runs'][first['pipeline_run']]['created_at']=first['created_at']
    return manifest,document,first


def observe(manifest,doc,first,**fields):
    return triggers.compute(doc,data_of(signed(outcome(first,**fields),manifest)),manifest,NOW)[0]


def test_reviewed_approval_restart_duplicate_and_terminal_completion():
    manifest,doc,first=start(approval_required=True,map_params={'record_id':['id']},when={'path':['approved'],'op':'eq','value':True})
    waiting=observe(manifest,doc,first,result={'id':'CASE-17','approved':True})
    run_id=first['pipeline_run']
    state=waiting['pipeline_runs'][run_id]
    assert state['status']=='waiting_approval' and state['next_params']=={'record_id':'CASE-17'}
    assert len(waiting['triggers'])==1
    restarted=json.loads(json.dumps(waiting))
    assert triggers.compute(restarted,data_of(),manifest,NOW)[0]['pipeline_runs'][run_id]['status']=='waiting_approval'
    params={'pipeline_run':run_id,'step':1,'digest':first['pipeline_digest']}
    ops.apply_action(manifest,'pipeline-approve','daily','Approved reviewed work',params,triggers_doc=restarted,approval_principal='github:reviewer')
    advanced=triggers.compute(restarted,data_of(),manifest,NOW)[0]
    successor=next(t for t in advanced['triggers'] if t['pipeline_step']==1)
    assert successor['params']=={'record_id':'CASE-17'}
    repeated=observe(manifest,advanced,first,result={'id':'FORGED-REPLACEMENT','approved':True})
    assert len(repeated['triggers'])==2 and repeated['triggers']==advanced['triggers']
    terminal=observe(manifest,repeated,successor)
    assert terminal['pipeline_runs'][run_id]['status']=='succeeded'
    assert triggers.compute(terminal,data_of(outcome(successor)),manifest,NOW)[1]['added']==0


@pytest.mark.parametrize('change,expected', [('false','condition_false'),('missing','mapping_failed'),('nested','mapping_failed'),('url','mapping_failed'),('failed','failed'),('cancelled','cancelled')])
def test_failures_never_queue_successor(change,expected):
    manifest,doc,first=start(map_params={'record_id':['id']},when={'path':['approved'],'op':'eq','value':True})
    result={'id':'CASE-1','approved':True}
    status='success'
    if change=='false': result['approved']=False
    elif change=='missing': result.pop('id')
    elif change=='nested': result['id']={'value':'not scalar'}
    elif change=='url': result['id']='https://example.com/exfiltrate'
    elif change in ('failed','cancelled'): status=change
    updated=observe(manifest,doc,first,result=result,status=status)
    assert len(updated['triggers'])==1
    assert updated['pipeline_runs'][first['pipeline_run']]['status']==expected


def test_rejected_or_stale_gate_never_resumes():
    for change in ('reject','release','definition'):
        manifest,doc,first=start(approval_required=True)
        waiting=observe(manifest,doc,first)
        if change=='reject':
            ops.apply_action(manifest,'pipeline-reject','daily','Do not proceed',{'pipeline_run':first['pipeline_run'],'step':1,'digest':first['pipeline_digest']},triggers_doc=waiting,approval_principal='gitlab:reviewer')
        elif change=='release': manifest['automations']['auto-b']['rings']['pilot']='9.9.9'
        else: manifest['pipelines']['daily']['description']='Reviewed update'
        recovered=triggers.compute(waiting,data_of(),manifest,NOW)[0]
        assert len(recovered['triggers'])==1
        assert recovered['pipeline_runs'][first['pipeline_run']]['status']==('rejected' if change=='reject' else 'stale')


@pytest.mark.parametrize('option', [{'map_params':{'password':['id']}},{'map_params':{'id':['credentials']}},{'map_params':{'url':['id']}},{'when':{'path':['id'],'op':'eval','value':'unsafe'}},{'map_params':{'id':['id']},'params':{'id':'static'}}])
def test_unsafe_definition_rejected_at_registry_and_computation(option):
    manifest,_=setup()
    manifest['pipelines']['daily']['output_classification']='public'
    manifest['pipelines']['daily']['require_authenticated_runs']=True
    manifest['pipelines']['daily']['steps'][1].update(option)
    with pytest.raises(ops.OpError):
        ops.validate_pipeline(manifest,'daily',manifest['pipelines']['daily'])
    assert triggers._pipeline_definition(manifest,'daily') is None


def test_output_mapping_requires_reviewed_public_classification():
    manifest,_,_=start(map_params={'record_id':['id']})
    del manifest['pipelines']['daily']['output_classification']
    with pytest.raises(ops.OpError,match='classification'):
        ops.validate_pipeline(manifest,'daily',manifest['pipelines']['daily'])


def signed(record,manifest):
    from wrapper_core import ed25519,telemetry_identity as identity
    from datetime import datetime,timezone
    seed=bytes(range(32));public=ed25519.keypair_from_seed(seed)[1].hex()
    manifest.setdefault('telemetry',{'devices':{'device-one':{'public_key':public,'status':'active','host':record['host'],
        'automations':list(manifest['automations']),'rings':[record['ring']]}}})
    context={'schema_version':1,'device_id':'device-one','key_id':identity.key_id(public),'kind':'run',
        'name':record['automation'],'artifact_id':record['run_id'],'ring':record['ring'],'host':record['host'],
        'automation':record['automation'],'nonce':'c'*32,'issued_at':datetime.now(timezone.utc).isoformat()}
    record['_telemetry']={'context':context,'signature':ed25519.sign(seed,identity.message(record,context)).hex()}
    return record


@pytest.mark.parametrize('change',['valid','tamper','revoked','fake-trust'])
def test_authenticated_chains_reverify_actual_archived_signatures(change):
    manifest,_,seed_trigger=start()
    manifest['pipelines']['daily']['require_authenticated_runs']=True
    signed(outcome(seed_trigger),manifest)
    doc={'triggers':[]}
    first=ops.run_pipeline(manifest,'daily','Run authenticated chain',{},doc,'operator').extra['trigger']
    first['created_at']=(NOW-timedelta(minutes=3)).isoformat()
    doc['pipeline_runs'][first['pipeline_run']]['created_at']=first['created_at']
    record=signed(outcome(first),manifest)
    if change=='tamper': record['result']={'approved':True}
    elif change=='revoked': manifest['telemetry']['devices']['device-one']['status']='revoked'
    elif change=='fake-trust':
        record.pop('_telemetry');record['_trust']={'status':'authenticated'}
    updated,stats=triggers.compute(doc,data_of(record),manifest,NOW)
    assert stats['added']==(1 if change=='valid' else 0)


def test_actual_observation_artifact_reprojects_protected_checkpoint(tmp_path):
    from registry import store
    from registry.pipeline_state import project
    manifest,doc,first=start(approval_required=True,map_params={'record_id':['id']})
    manifest_path=tmp_path/'manifest.yaml';manifest_path.write_text(store.dump_manifest(manifest))
    document_path=tmp_path/'triggers.json';store.save_triggers(document_path,doc)
    observations=tmp_path/'pipeline-observations.json'
    observations.write_text(json.dumps([signed(outcome(first,result={'id':'CASE-19'}),manifest)]))
    updated,_=project(manifest_path,document_path,observations=observations,now=NOW)
    assert updated['pipeline_runs'][first['pipeline_run']]['status']=='waiting_approval'
    assert updated['pipeline_runs'][first['pipeline_run']]['next_params']=={'record_id':'CASE-19'}
    observations.write_text(json.dumps([{'kind':'run'}]))
    with pytest.raises(ops.OpError,match='Invalid pipeline observation'):
        project(manifest_path,document_path,observations=observations,now=NOW)
    assert json.loads(document_path.read_text())==doc  # computation has no persistence side effect


def test_pause_blocks_waiting_gate_and_resume_preserves_matching_lineage():
    manifest,doc,first=start(approval_required=True)
    waiting=observe(manifest,doc,first)
    ops.apply_action(manifest,'pipeline-approve','daily','Reviewed release',{'pipeline_run':first['pipeline_run'],'step':1,'digest':first['pipeline_digest']},triggers_doc=waiting,approval_principal='github:reviewer')
    manifest['fleet']['paused']=True
    paused=triggers.compute(waiting,data_of(),manifest,NOW)[0]
    assert len(paused['triggers'])==1 and paused['pipeline_runs'][first['pipeline_run']]['status']=='waiting_approval'
    manifest['fleet']['paused']=False
    resumed=triggers.compute(paused,data_of(),manifest,NOW)[0]
    assert len(resumed['triggers'])==2 and resumed['pipeline_runs'][first['pipeline_run']]['status']=='running'


def test_gitlab_cli_seeds_checkpoint_exports_raw_observations_and_preserves_restart(tmp_path):
    from automation_logging.cli import main
    from automation_logging.synthetic import write_archive
    from registry import store
    from automation_logging.common import iso
    manifest,doc,first=start(approval_required=True)
    archive=tmp_path/'archive';write_archive(archive,[signed(outcome(first),manifest)])
    manifest_path=tmp_path/'manifest.yaml';manifest_path.write_text(store.dump_manifest(manifest))
    base=tmp_path/'base.json';store.save_triggers(base,doc)
    checkpoint=tmp_path/'state'/'pipeline_triggers.json';observations=tmp_path/'pipeline-observations.json'
    args=['triggers','--archive',str(archive),'--manifest',str(manifest_path),'--out',str(checkpoint),
        '--base-document',str(base),'--observations-out',str(observations),'--now',iso(NOW)]
    assert main(args)==0
    projected=json.loads(checkpoint.read_text())
    assert projected['pipeline_runs'][first['pipeline_run']]['status']=='waiting_approval'
    exported=json.loads(observations.read_text())
    assert len(exported)==1 and exported[0]['run_id']==outcome(first)['run_id'] and '_path' not in exported[0]
    assert main(args)==0
    assert json.loads(checkpoint.read_text())['pipeline_runs']==projected['pipeline_runs']


def test_unsigned_dynamic_definition_is_rejected_by_shared_registry_contract():
    manifest,doc,first=start(approval_required=True,map_params={'record_id':['id']})
    manifest['pipelines']['daily']['require_authenticated_runs']=False
    with pytest.raises(ops.OpError,match='require_authenticated_runs'):
        ops.validate_pipeline(manifest,'daily',manifest['pipelines']['daily'])
    assert triggers._pipeline_definition(manifest,'daily') is None
    assert triggers.compute(doc,data_of(outcome(first,result={'id':'FORGED'})),manifest,NOW)[1]['added']==0


@pytest.mark.parametrize('value',['mailto:team@example.com','data:text/plain,example','javascript:void(0)','file:/private/example'])
def test_mapped_scalars_cannot_carry_non_http_url_schemes(value):
    manifest,doc,first=start(map_params={'record_id':['id']})
    updated=observe(manifest,doc,first,result={'id':value})
    assert len(updated['triggers'])==1 and updated['pipeline_runs'][first['pipeline_run']]['status']=='mapping_failed'
