import json,zipfile
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
import private_fleet as fleet


def archive(path,entries):
    with zipfile.ZipFile(path,'w') as out:
        for name,data in entries: out.writestr(name,data)


def test_extract_only_known_telemetry_paths_and_never_execute_source(tmp_path):
    source=tmp_path/'logs.zip';archive(source,[('root/ingest/dev/run/automation-test/run-1.json','{}'),('root/danger.py','raise RuntimeError()')])
    target=tmp_path/'raw';assert fleet.extract_snapshot(source,target)==1
    assert (target/'ingest/dev/run/automation-test/run-1.json').is_file()
    assert not (target/'danger.py').exists()


@pytest.mark.parametrize('name',['root/../escape.json','root/ingest/dev/run/automation-test/../bad.json','root/C:/file.json'])
def test_snapshot_traversal_fails_before_escape(tmp_path,name):
    source=tmp_path/'logs.zip';archive(source,[(name,'{}')])
    with pytest.raises(fleet.PrivateFleetError): fleet.extract_snapshot(source,tmp_path/'raw')
    assert not (tmp_path/'escape.json').exists()


def test_duplicate_and_oversized_snapshot_fail(tmp_path):
    source=tmp_path/'logs.zip';name='root/ingest/dev/run/automation-test/run-1.json'
    with pytest.warns(UserWarning,match='Duplicate name'):
        archive(source,[(name,'{}'),(name,'{}')])
    with pytest.raises(fleet.PrivateFleetError): fleet.extract_snapshot(source,tmp_path/'raw')


def test_private_sync_builds_existing_local_shell_and_preserves_provider_acl(tmp_path,monkeypatch):
    from automation_logging import sample
    home=tmp_path/'home';home.mkdir();monkeypatch.setattr(Path,'home',classmethod(lambda cls:home))
    monkeypatch.delenv('GITHUB_ACTIONS',raising=False);monkeypatch.delenv('GITLAB_CI',raising=False)
    data=tmp_path/'data';sample.write(data,None,2,3)
    entries=[]
    for path in (data/'archive/run').rglob('*.json'):
        record=json.loads(path.read_text());record['result']={'private_value':'PRIVATE-AUTHORIZED-DETAIL'}
        entries.append(('root/ingest/'+record['ring']+'/run/'+record['automation']+'/'+record['run_id']+'.json',json.dumps(record)))
    def fetch(repository,destination):
        assert repository=='team/private-logs';archive(destination,entries)
    result=fleet.sync('team/private-logs',data/'manifest.yaml',fetch)
    site=Path(result['private_site']);assert result['published'] is False
    assert (site/'.autostation-local-preview').is_file()
    assert 'PRIVATE-AUTHORIZED-DETAIL' in (site/'jobs/runs-detail.json').read_text()
    assert site.parent==home/'.autostation/private-fleet'
    def denied(*args): raise fleet.PrivateFleetError('Current user denied')
    with pytest.raises(fleet.PrivateFleetError): fleet.sync('team/private-logs',data/'manifest.yaml',denied)
    assert (site/'index.html').is_file()


def test_private_sync_never_accepts_arbitrary_remote_url(tmp_path):
    with pytest.raises(fleet.PrivateFleetError):fleet.sync('https://other.example/repo',tmp_path/'manifest.yaml')


def test_parallel_private_refresh_cannot_replace_an_active_snapshot(tmp_path,monkeypatch):
    home=tmp_path/'home';home.mkdir();monkeypatch.setattr(Path,'home',classmethod(lambda cls:home))
    with fleet.profile_lock(fleet.private_root()):
        with pytest.raises(fleet.PrivateFleetError,match='active'):
            fleet.sync('team/private-logs',tmp_path/'not-read.yaml')


def test_oversized_snapshot_record_is_rejected_before_extraction(tmp_path,monkeypatch):
    monkeypatch.setattr(fleet,'MAX_RECORD',4)
    source=tmp_path/'logs.zip'
    archive(source,[('root/ingest/dev/run/automation-test/run-1.json','12345')])
    with pytest.raises(fleet.PrivateFleetError,match='oversized'):
        fleet.extract_snapshot(source,tmp_path/'raw')
