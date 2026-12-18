import copy
import pytest
from registry import ops, checks, cli
from conftest import make_manifest


def manifest():
    return make_manifest()


def test_cancellation_is_additive_exact_run_and_validated():
    m=manifest();result=ops.apply_action(m,'cancel-run','auto-a','Operator stop',{'run_id':'20261218T120000Z-abcdef12'})
    assert result.action=='cancel-run' and result.manifest_changed
    assert 'cancel-run' in ops.MANIFEST_ACTIONS
    assert m['automations']['auto-a']['status']=='active'
    assert m['automations']['auto-a']['cancellation']['run_id']=='20261218T120000Z-abcdef12'
    assert not checks.validate_all(m,allow_placeholders=True).errors


@pytest.mark.parametrize('params,reason',[({},'Stop'),({'run_id':'../escape'},'Stop'),({'run_id':'a'},''),({'run_id':'a','actor':'forged'},'Stop')])
def test_bad_request_does_not_change_manifest(params,reason):
    m=manifest();before=copy.deepcopy(m)
    with pytest.raises(ops.OpError):ops.apply_action(m,'cancel-run','auto-a',reason,params)
    assert m==before


def test_semantic_control_validation_catches_long_lived_request():
    m=manifest();ops.cancel_run(m,'auto-a','run-a','Stop')
    m['automations']['auto-a']['cancellation']['expires_at']='2099-01-01T00:00:00Z'
    assert any('lifetime' in error for error in checks.validate_all(m,allow_placeholders=True).errors)


def test_cli_exposes_existing_review_operation():
    args=cli.build_parser().parse_args(['cancel-run','auto-a','--run-id','run-1','--reason','Stop'])
    assert args.run_id=='run-1' and args.fn==cli._cancel_run


@pytest.mark.parametrize('provider', ['github','gitlab'])
@pytest.mark.parametrize('denial', ['different-action','different-target','untrusted-context'])
def test_cancellation_denial_precedes_local_mutation_and_every_provider_call(tmp_path,monkeypatch,provider,denial):
    import json
    from registry import ci_ops
    from wrapper_core import miniyaml
    from test_github_mode import FakeGitHub, ENV as GH_ENV
    from test_ci_starter import FakeGitLab, ENV as GL_ENV
    m=manifest()
    m['operator_access']={'enforced':True,'roles':{'operator':{'members':[provider+':alice'],
        'actions':['pause'] if denial=='different-action' else ['cancel-run'],
        'targets':['auto-b'] if denial=='different-target' else ['auto-a']}}}
    path=tmp_path/'manifest.yaml';path.write_text(miniyaml.dumps(m));original=path.read_bytes()
    env={**(GH_ENV if provider=='github' else GL_ENV),'ACTION':'cancel-run','TARGET':'auto-a',
         'REASON':'Stop the exact affected run','PARAMS':json.dumps({'run_id':'run-123'}),
         'GITHUB_ACTIONS':'true' if provider=='github' else 'false','GITLAB_CI':'true' if provider=='gitlab' else 'false'}
    if denial=='untrusted-context':env.update(GITHUB_ACTIONS='false',GITLAB_CI='false')
    fake=FakeGitHub() if provider=='github' else FakeGitLab()
    api=ci_ops.GitHub(env,http=fake) if provider=='github' else ci_ops.GitLab(env,http=fake)
    monkeypatch.setattr(ops,'apply_action',lambda *a,**k:pytest.fail('Authorization must precede mutation'))
    with pytest.raises(ops.OpError,match='not authorized|trusted'):
        ci_ops.run_action(env,path,api=api)
    assert path.read_bytes()==original and fake.calls==[]
    assert not (tmp_path/'history').exists()


def test_authorized_github_cancellation_is_reviewed_and_not_misattributed(tmp_path):
    import json
    from registry import ci_ops
    from wrapper_core import miniyaml
    from test_github_mode import FakeGitHub, ENV
    m=manifest();m['operator_access']={'enforced':True,'roles':{'operator':{
        'members':['github:alice'],'actions':['cancel-run'],'targets':['auto-a']}}}
    original=miniyaml.dumps(m);path=tmp_path/'manifest.yaml';path.write_text(original)
    fake=FakeGitHub({ENV['MANIFEST_PATH']:original})
    env={**ENV,'GITHUB_ACTIONS':'true','GITLAB_USER_LOGIN':'unrelated-user','ACTION':'cancel-run',
         'TARGET':'auto-a','REASON':'Operator identified an incorrect target','PARAMS':json.dumps({'run_id':'run-123'}),'EMERGENCY':'1','EMERGENCY_PAUSE_USERS':'alice'}
    result=ci_ops.run_action(env,path,api=ci_ops.GitHub(env,http=fake))
    assert result['actor']=='alice' and len(fake.prs)==1
    assert 'Requested by: alice' in fake.prs[0]['body']
    assert fake.branches['main'][ENV['MANIFEST_PATH']]==original and path.read_text()==original
    changed=miniyaml.loads(fake.branches[result['branch']][ENV['MANIFEST_PATH']])
    assert changed['automations']['auto-a']['cancellation']['run_id']=='run-123'
    assert changed['automations']['auto-a']['status']=='active'
    assert changed['automations']['auto-a']['rings']==m['automations']['auto-a']['rings']
    assert not fake.dispatches and not [c for c in fake.calls if c[0]=='PUT' and '/merge' in c[1]]


def test_authorized_gitlab_cancellation_opens_mr_not_a_direct_merge(tmp_path):
    import json
    from registry import ci_ops
    from wrapper_core import miniyaml
    from test_ci_starter import FakeGitLab, ENV
    m=manifest();m['operator_access']={'enforced':True,'roles':{'operator':{
        'members':['gitlab:alice'],'actions':['cancel-run'],'targets':['auto-a']}}}
    original=miniyaml.dumps(m);path=tmp_path/'manifest.yaml';path.write_text(original)
    fake=FakeGitLab()
    env={**ENV,'GITLAB_CI':'true','GITHUB_ACTOR':'unrelated-user','ACTION':'cancel-run','TARGET':'auto-a',
         'REASON':'Operator requested exact-run termination','PARAMS':json.dumps({'run_id':'run-123'})}
    result=ci_ops.run_action(env,path,api=ci_ops.GitLab(env,http=fake))
    assert result['actor']=='alice' and result['mr_url']
    assert path.read_text()==original
    commit=fake.of('POST','/repository/commits')[0][2]
    text=next(a['content'] for a in commit['actions'] if a['file_path']=='manifest.yaml')
    assert miniyaml.loads(text)['automations']['auto-a']['cancellation']['run_id']=='run-123'
    assert fake.of('POST','/merge_requests') and not fake.of('PUT','/merge')
