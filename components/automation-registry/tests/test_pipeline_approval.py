"""Approvals use actual CI provider identity and reviewed manifest paths."""
import copy
import json
from pathlib import Path
from wrapper_core import miniyaml
import pytest
from registry import ci_ops,ops,checks,store
from test_authoring_ops import pipeline
from test_github_mode import ENV as GH_ENV,FakeGitHub
from test_ci_starter import ENV as GL_ENV,FakeGitLab


def setup_gate(manifest):
    definition=pipeline(manifest)
    definition['steps'][1]['approval_required']=True
    definition['require_authenticated_runs']=True
    ops.apply_action(manifest,'upsert-pipeline','invoice-chain','Review gate',definition)
    manifest['operator_access']={'enforced':True,'roles':{'reviewers':{
        'members':['github:alice','gitlab:alice'],'actions':['pipeline-approve','pipeline-reject','pipeline-use'],'targets':['*']}}}
    doc={'triggers':[]}
    trigger=ops.run_pipeline(manifest,'invoice-chain','Run batch',{},doc,'requester').extra['trigger']
    doc['pipeline_runs'][trigger['pipeline_run']].update(status='waiting_approval',next_step=1,next_params={})
    return doc,{'pipeline_run':trigger['pipeline_run'],'step':1,'digest':trigger['pipeline_digest']}


@pytest.mark.parametrize('provider',['github','gitlab'])
@pytest.mark.parametrize('action',['pipeline-approve','pipeline-reject'])
def test_provider_opens_reviewed_decision_without_mutating_main_or_checkpoint(tmp_path,manifest,provider,action):
    doc,params=setup_gate(manifest)
    env={**(GH_ENV if provider=='github' else GL_ENV),'ACTION':action,'TARGET':'invoice-chain','REASON':'Reviewed human decision','PARAMS':json.dumps(params),
         'GITHUB_ACTIONS':'true' if provider=='github' else 'false','GITLAB_CI':'true' if provider=='gitlab' else 'false',
         'GITHUB_ACTOR':'alice','GITLAB_USER_LOGIN':'alice','EMERGENCY':'1','EMERGENCY_PAUSE_USERS':'alice'}
    path=tmp_path/'manifest.yaml';path.write_text(store.dump_manifest(manifest))
    rel=env.get('MANIFEST_PATH','manifest.yaml');trigger_rel=str(Path(rel).parent/'triggers.json')
    fake=FakeGitHub({rel:path.read_text()}) if provider=='github' else FakeGitLab({(rel,'main'):path.read_text(),(trigger_rel,'triggers'):json.dumps(doc)})
    if provider=='github': fake.branches['triggers']={trigger_rel:json.dumps(doc)}
    before=copy.deepcopy(fake.branches if provider=='github' else fake.files)
    api=ci_ops.GitHub(env,http=fake) if provider=='github' else ci_ops.GitLab(env,http=fake)
    result=ci_ops.run_action(env,path,api=api)
    assert result['mr_url']
    if provider=='github':
        assert fake.branches['main']==before['main'] and fake.branches['triggers']==before['triggers']
        candidate=miniyaml.loads(fake.branches[result['branch']][rel])
    else:
        assert fake.files==before
        commit=fake.of('POST','/repository/commits')[0][2]
        candidate=miniyaml.loads(next(item['content'] for item in commit['actions'] if item['file_path']==rel))
    decision=candidate['pipeline_decisions'][params['pipeline_run']+':1']
    assert decision['actor']==provider+':alice' and decision['decision']==action[len('pipeline-'):]
    assert checks.validate_all(candidate).ok
    assert not [call for call in fake.calls if call[0]=='PUT' and '/merge' in call[1]]


@pytest.mark.parametrize('denial',['identity','action','target','disabled-policy','automation-scope','actor-param'])
def test_approval_denial_is_atomic(tmp_path,manifest,denial):
    doc,params=setup_gate(manifest)
    role=manifest['operator_access']['roles']['reviewers']
    env={**GH_ENV,'GITHUB_ACTIONS':'true','ACTION':'pipeline-approve','TARGET':'invoice-chain','REASON':'Human decision'}
    if denial=='identity': env['GITHUB_ACTIONS']='false'
    elif denial=='action': role['actions']=['pipeline-use']
    elif denial=='target': role['targets']=['other-*']
    elif denial=='disabled-policy': manifest['operator_access']['enforced']=False
    elif denial=='automation-scope': role['targets']=['invoice-*']
    else: params['actor']='github:administrator'
    env['PARAMS']=json.dumps(params)
    path=tmp_path/'manifest.yaml';path.write_text(store.dump_manifest(manifest));before=path.read_bytes()
    fake=FakeGitHub({GH_ENV['MANIFEST_PATH']:path.read_text()})
    fake.branches['triggers']={'components/automation-registry/triggers.json':json.dumps(doc)}
    with pytest.raises(ops.OpError):
        ci_ops.run_action(env,path,api=ci_ops.GitHub(env,http=fake))
    assert path.read_bytes()==before and not [c for c in fake.calls if c[0] in ('PUT','POST','PATCH','DELETE')]


def test_exact_decision_refuses_stale_wrong_gate_and_duplicate(manifest):
    doc,params=setup_gate(manifest)
    for wrong in ({**params,'digest':'0'*64},{**params,'step':0},{**params,'pipeline_run':'b'*32}):
        before=copy.deepcopy(manifest)
        with pytest.raises(ops.OpError):
            ops.apply_action(manifest,'pipeline-approve','invoice-chain','Review',wrong,triggers_doc=doc,approval_principal='github:alice')
        assert manifest==before
    ops.apply_action(manifest,'pipeline-approve','invoice-chain','Review',params,triggers_doc=doc,approval_principal='github:alice')
    with pytest.raises(ops.OpError,match='already decided'):
        ops.apply_action(manifest,'pipeline-reject','invoice-chain','Override',params,triggers_doc=doc,approval_principal='github:alice')


def test_schema_only_rejects_unauthenticated_dynamic_pipeline(manifest):
    definition=pipeline(manifest);definition['steps'][1]['approval_required']=True
    manifest['pipelines']={'invoice-chain':definition}
    assert not checks.validate_all(manifest,schema_only=True).ok
    definition['require_authenticated_runs']=True
    assert checks.validate_all(manifest,schema_only=True).ok
