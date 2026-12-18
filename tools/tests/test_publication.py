"""Privacy boundary tests inspect every published byte, not only rendered HTML."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
import build_site,check_site,publication


@pytest.fixture
def live(tmp_path):
    from automation_logging import sample
    data=tmp_path/'live';sample.write(data,None,2,3)
    for path in (data/'archive/run').rglob('*.json'):
        record=json.loads(path.read_text());record.update(host='PRIVATE-WORKSTATION-SENTINEL',user_hash='PRIVATE-USER-SENTINEL',params={'customer':'PRIVATE-BUSINESS-SENTINEL'},result={'value':'PRIVATE-RESULT-SENTINEL'})
        path.write_text(json.dumps(record))
    return data


def bytes_of(root):
    return b'\n'.join(p.read_bytes() for p in root.rglob('*') if p.is_file())


def test_public_aggregate_has_counts_without_any_operational_fields(tmp_path,live):
    out=tmp_path/'public';build_site.build(out,live_data=live)
    payload=bytes_of(out)
    for value in (b'PRIVATE-WORKSTATION-SENTINEL',b'PRIVATE-USER-SENTINEL',b'PRIVATE-BUSINESS-SENTINEL',b'PRIVATE-RESULT-SENTINEL'):
        assert value not in payload
    summary=json.loads((out/'publication.json').read_text())
    assert summary['telemetry']=='aggregate' and summary['runs']>0
    assert summary['authenticated_runs']==0 and summary['advisory_runs']>0
    assert check_site.check_site(out)==[]


def test_detailed_preview_is_explicit_and_cannot_pass_public_upload_check(tmp_path,live,monkeypatch):
    monkeypatch.delenv('GITHUB_ACTIONS',raising=False);monkeypatch.delenv('GITLAB_CI',raising=False)
    out=tmp_path/'private';build_site.build(out,live_data=live,local_preview=True)
    assert b'PRIVATE-RESULT-SENTINEL' in bytes_of(out)
    assert (out/'.autostation-local-preview').is_file()
    assert check_site.main([str(out),'--for-publish'])==1


def test_publishing_ci_refuses_detailed_preview(monkeypatch):
    monkeypatch.setenv('GITHUB_ACTIONS','true')
    with pytest.raises(ValueError,match='publishing CI'): publication.permit_preview(True)


@pytest.mark.parametrize('patch',[{'telemetry':'detailed'},{'retention_days':True},{'schema_version':True},{'retention_days':0},{'extra':True}])
def test_invalid_publication_configuration_fails_closed(tmp_path,patch):
    data={**publication.DEFAULT,**patch};path=tmp_path/'policy.json';path.write_text(json.dumps(data))
    with pytest.raises(ValueError): publication.load(path)


def test_public_control_rejects_secret_bearing_or_unclassified_output():
    with pytest.raises(ValueError): publication.validate_control({}, {'triggers':[{'params':{'api_token':'synthetic'}}]})
    with pytest.raises(ValueError): publication.validate_control({'pipelines':{'p':{'steps':[{'map_params':{'item':['id']}}]}}},{})


def test_operational_issue_privacy_guard_precedes_all_issue_reads_or_writes(monkeypatch,tmp_path):
    import ops_issues
    calls=[]
    class Provider:
        repo='owner/public-repo'
        def request(self,*args):calls.append(args);return 200,{'private':False}
        def list_ops_issues(self):pytest.fail('Public operational issue destination must not be touched')
    monkeypatch.setattr(ops_issues,'_github',lambda args:Provider())
    assert ops_issues.main(['sync','--signals',str(tmp_path/'never-read.json'),'--require-private-repo'])==0
    assert calls==[('GET','/repos/owner/public-repo')]


@pytest.mark.parametrize('child',['','checkpoint.json'])
def test_private_checkpoint_must_be_outside_site_even_when_equal(tmp_path,child):
    out=tmp_path/'public'
    with pytest.raises(ValueError,match='outside'):
        build_site.build(out,pipeline_state_out=out/child)
    assert not out.exists()
