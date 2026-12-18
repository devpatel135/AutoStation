"""Provider CAS contracts: stale state never overwrites a newer operator trigger."""
import base64
import json
import pytest
from registry.pipeline_state import checkpoint_github,checkpoint_gitlab
from registry.ops import OpError

HEAD='a'*40
PATH='components/automation-registry/triggers.json'
DOC={'schema_version':1,'triggers':[{'id':'preserved-operator'}],'pipeline_runs':{}}


class GithubCAS:
    def __init__(self,race=False,stale=False):
        self.race,self.stale=race,stale
        self.calls=[]
    def _branch_sha(self,branch): return 'b'*40 if self.stale else HEAD
    def get_file(self,path,branch): return '{}'
    def call(self,method,path,body=None):
        self.calls.append((method,path,body))
        if method=='GET': return 200,{'tree':{'sha':'base-tree'}}
        if path=='/git/blobs':
            assert json.loads(base64.b64decode(body['content']))==DOC
            return 201,{'sha':'blob'}
        if path=='/git/trees':
            assert body['base_tree']=='base-tree' and body['tree'][0]['path']==PATH
            return 201,{'sha':'tree'}
        if path=='/git/commits':
            assert body['parents']==[HEAD]
            return 201,{'sha':'new-head'}
        assert method=='PATCH' and body=={'sha':'new-head','force':False}
        return (422,{'message':'non-fast-forward'}) if self.race else (200,{'ref':'refs/heads/triggers'})


def test_github_checkpoint_uses_old_parent_and_nonforce_update():
    api=GithubCAS()
    assert checkpoint_github(api,HEAD,PATH,DOC)=={'changed':True,'head':'new-head'}
    assert len(api.calls)==5


@pytest.mark.parametrize('race,stale',[(True,False),(False,True)])
def test_github_race_or_stale_snapshot_blocks_publication(race,stale):
    api=GithubCAS(race=race,stale=stale)
    with pytest.raises(OpError,match='changed|CAS failed'):
        checkpoint_github(api,HEAD,PATH,DOC)
    if stale: assert api.calls==[]


class GitlabCAS:
    def __init__(self,race=False):self.calls=[];self.race=race
    def call(self,method,path,body=None):
        self.calls.append((method,path,body))
        if '/branches/' in path:return 200,{'commit':{'id':HEAD}}
        if '/files/' in path:return 200,{'content':base64.b64encode(b'{}').decode(),'last_commit_id':'file-before'}
        assert method=='POST' and path=='/repository/commits'
        assert body['branch']=='triggers' and body['actions'][0]['last_commit_id']=='file-before'
        assert json.loads(body['actions'][0]['content'])==DOC
        return (400,{'message':'Someone updated file'}) if self.race else (201,{'id':'new-gitlab-head'})


def test_gitlab_uses_file_last_commit_id_compare_and_swap():
    assert checkpoint_gitlab(GitlabCAS(),HEAD,PATH,DOC)['head']=='new-gitlab-head'
    with pytest.raises(OpError,match='CAS failed'):
        checkpoint_gitlab(GitlabCAS(race=True),HEAD,PATH,DOC)


@pytest.mark.parametrize('failure',['untrusted','feature-branch','private-field','credential-value','unclassified-mapping'])
def test_cli_refuses_before_provider_construction_or_local_write(tmp_path,manifest,monkeypatch,failure):
    from argparse import Namespace
    from registry import cli,store,pipeline_state,ci_ops
    path=tmp_path/'manifest.yaml';document=tmp_path/'triggers.json'
    value={'schema_version':1,'triggers':[],'pipeline_runs':{}}
    if failure=='private-field':value['triggers']=[{'params':{'password':'redacted-fixture'}}]
    if failure=='credential-value':value['triggers']=[{'params':{'id':'-----BEGIN FIXTURE'}}]
    if failure=='unclassified-mapping':
        manifest['pipelines']={'daily':{'steps':[{'map_params':{'id':['id']}}]}}
    path.write_text(store.dump_manifest(manifest));document.write_text('{}')
    monkeypatch.setenv('GITHUB_ACTIONS','false' if failure=='untrusted' else 'true')
    monkeypatch.setenv('GITHUB_REF','refs/heads/feature' if failure=='feature-branch' else 'refs/heads/main')
    monkeypatch.setenv('DEFAULT_BRANCH','main')
    monkeypatch.setattr(pipeline_state,'project',lambda *a,**k:(value,{}))
    monkeypatch.setattr(ci_ops,'GitHub',lambda *a,**k:pytest.fail('Provider construction must follow trust/privacy checks'))
    args=Namespace(manifest=str(path),document=str(document),archive=None,observations=None,git=True,
        platform='github',expected_head_file=str(tmp_path/'head'),checkpoint_path=PATH)
    with pytest.raises(OpError):cli._pipeline_checkpoint(args)
    assert document.read_text()=='{}'


def test_operator_trigger_privacy_guard_precedes_every_provider_write(tmp_path,manifest):
    from registry import ci_ops,store
    from test_github_mode import ENV,FakeGitHub
    path=tmp_path/'manifest.yaml';path.write_text(store.dump_manifest(manifest))
    fake=FakeGitHub({ENV['MANIFEST_PATH']:path.read_text()})
    env={**ENV,'ACTION':'trigger-add','TARGET':'auto-a','REASON':'Unsafe private input',
        'PARAMS':json.dumps({'slot':'poll','params':{'password':'redacted-fixture'}})}
    with pytest.raises(OpError,match='Unsafe public trigger'):
        ci_ops.run_action(env,path,api=ci_ops.GitHub(env,http=fake))
    assert not [call for call in fake.calls if call[0] in ('PUT','POST','PATCH','DELETE')]


def test_checkpoint_common_dry_run_never_writes_or_constructs_provider(tmp_path,manifest,monkeypatch):
    from argparse import Namespace
    from registry import cli,store,pipeline_state,ci_ops
    path=tmp_path/'manifest.yaml';path.write_text(store.dump_manifest(manifest))
    document=tmp_path/'triggers.json';document.write_text('{}')
    monkeypatch.setattr(pipeline_state,'project',lambda *a,**k:(DOC,{}))
    monkeypatch.setattr(ci_ops,'GitHub',lambda *a,**k:pytest.fail('Dry-run cannot access provider'))
    args=Namespace(manifest=str(path),document=str(document),archive=None,observations=None,git=True,dry_run=True,
        platform='github',expected_head_file=None,checkpoint_path=PATH)
    assert cli._pipeline_checkpoint(args)==0 and document.read_text()=='{}'
