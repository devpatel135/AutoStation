"""Passive import and explicit existing-lifecycle execution; no real browser or vault."""
import io
import json
import struct
import time
import zipfile
import zlib
import pytest
from automation_studio import local_projects as p, local_jobs as jobs
from .test_local_projects import local, imported, archive, FILES


def png():
    def chunk(kind, value):
        return struct.pack('>I',len(value))+kind+value+struct.pack('>I',zlib.crc32(kind+value)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',1,1,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b'\0\x12\x34\x56'))+chunk(b'IEND',b'')


def wait(client, value):
    for _ in range(400):
        value = client.get('/api/authoring/jobs/'+value['id']).json()
        if value['state'] != 'running': return value
        time.sleep(.05)
    pytest.fail('local job did not finish')


def test_passive_binary_asset_manifest_export_and_editor(local):
    client, home = local
    project = imported(client, {**FILES,'assets/pixel.png':png()})
    assert 'assets/pixel.png' not in project['files']
    assert project['assets']['assets/pixel.png']['media_type'] == 'image/png'
    manifest = json.loads(project['files']['autostation.assets.json'])
    assert manifest['assets'] == project['assets']
    response = client.put('/api/local-projects/automation-imported/file', json={'path':'assets/pixel.png','content':'text','digest':project['digest']})
    assert response.status_code == 422
    response = client.post('/api/local-projects/automation-imported/export')
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.read('assets/pixel.png') == png()
    assert response.content == client.post('/api/local-projects/automation-imported/export').content


@pytest.mark.parametrize('asset', [b'MZ'+b'\0'*100,png()+b'payload',png()[:-1],b'PK\x03\x04'])
def test_binary_executable_archive_or_invalid_asset_rejected(local,asset):
    client,_ = local
    assert client.post('/api/local-projects/import', json={'archive_base64':archive({**FILES,'assets/bad.png':asset})}).status_code == 422


def test_dependency_declaration_is_pinned_metadata_only(local):
    client,_ = local
    config = {'schema_version':1,'python':{'requests':'2.32.3'},'node':{'lodash':'4.17.21'}}
    value = imported(client,{**FILES,'autostation.dependencies.json':json.dumps(config)})
    config['node']['lodash'] = 'https://example.org/package.tgz'
    response = client.put('/api/local-projects/automation-imported/file',json={'path':'autostation.dependencies.json','content':json.dumps(config),'digest':value['digest']})
    assert response.status_code == 422


def test_explicit_actual_python_lifecycle_and_no_raw_output(local,monkeypatch):
    client,_ = local
    monkeypatch.setenv('SENSITIVE_TEST_SENTINEL','must-not-inherit')
    files={**FILES,'main.py':'''import os
import wrapper_core as wrapper
@wrapper.entrypoint
def main():
    assert 'SENSITIVE_TEST_SENTINEL' not in os.environ
    print('SECRET_OUTPUT_SENTINEL')
    wrapper.set_result(private='SECRET_RESULT_SENTINEL')
if __name__ == '__main__':
    raise SystemExit(main())
'''}
    project=imported(client,files)
    path='/api/local-projects/automation-imported/execute'
    body={'confirmed':True,'digest':project['digest'],'mode':'run','timeout_s':5}
    assert client.post(path,json={**body,'confirmed':False}).status_code == 422
    assert client.post(path,json={**body,'digest':'stale'}).status_code == 409
    response=client.post(path,json=body)
    assert response.status_code == 200,response.text
    result=wait(client,response.json())
    assert result['state']=='succeeded',result
    assert result['outcome']['status']=='success'
    assert 'SECRET_' not in json.dumps(result)
    assert not list(p.root_dir().glob('.job-*'))
    assert p.read_files(p.project_dir('automation-imported'))['main.py']==files['main.py']


def test_job_mutation_security_and_config_validation(local):
    client,_=local
    body={'confirmed':True,'name':'automation-recorded','url':'https://example.org/','channel':'msedge','timeout_s':30}
    assert client.post('/api/authoring/record',json=body,headers={'X-AutoStation-Local':''}).status_code == 403
    credential_url = 'https://'
    credential_url += 'user:synthetic'
    credential_url += '@example.org/'
    for change in [{'name':'../outside'},{'url':credential_url},{'url':'https://example.org/?token=secret'},{'timeout_s':True},{'channel':[]}]:
        assert client.post('/api/authoring/record',json={**body,**change}).status_code in (400,422)


def test_mocked_recorder_registers_only_after_safe_conversion(local,monkeypatch):
    client,_=local
    class Process:
        returncode=0
        pid=999999
        def __init__(self,command,**kwargs):
            assert '--private-inputs' in command
            assert '--profile' in command
            assert 'SENSITIVE_TEST_SENTINEL' not in kwargs['env']
            assert kwargs['stdout']==jobs.subprocess.DEVNULL
            destination=jobs.Path(command[command.index('--out')+1]); destination.mkdir()
            for path,text in FILES.items():
                item=destination/path; item.parent.mkdir(parents=True,exist_ok=True)
                item.write_text(text.replace('automation-imported','automation-recorded'))
        def poll(self): return 0
    monkeypatch.setattr(jobs,'node',lambda:'known-node')
    monkeypatch.setattr(jobs.subprocess,'Popen',Process)
    response=client.post('/api/authoring/record',json={'confirmed':True,'name':'automation-recorded','url':'https://example.org/','channel':'msedge','timeout_s':30})
    assert response.status_code==200,response.text
    result=wait(client,response.json())
    assert result['state']=='succeeded',result
    assert client.get('/api/local-projects/automation-recorded').status_code==200


def test_reviewed_team_zip_digest_is_verified_before_import(local):
    import base64, hashlib
    client,_=local
    encoded=archive()
    digest=hashlib.sha256(base64.b64decode(encoded)).hexdigest()
    assert client.post('/api/local-projects/import',json={'archive_base64':encoded,'expected_sha256':'0'*64}).status_code==409
    assert client.post('/api/local-projects/import',json={'archive_base64':encoded,'expected_sha256':digest}).status_code==200
    assert client.post('/api/local-projects/import',json={'archive_base64':encoded,'expected_sha256':digest}).status_code==409


def test_actual_execution_timeout_and_exclusive_job(local):
    client,_=local
    project=imported(client,{**FILES,'main.py':'''import time
import wrapper_core as wrapper
@wrapper.entrypoint
def main():
    time.sleep(30)
if __name__ == '__main__':
    raise SystemExit(main())
'''})
    path='/api/local-projects/automation-imported/execute'
    body={'confirmed':True,'digest':project['digest'],'mode':'run','timeout_s':1}
    response=client.post(path,json=body)
    assert response.status_code==200,response.text
    assert client.post(path,json=body).status_code==409
    result=wait(client,response.json())
    assert result['state']=='failed',result
    assert not list(p.root_dir().glob('.job-*'))


def test_actual_execution_cancel_uses_existing_runner_control(local):
    client,_=local
    project=imported(client,{**FILES,'main.py':'''import time
import wrapper_core as wrapper
@wrapper.entrypoint
def main():
    time.sleep(30)
if __name__ == '__main__':
    raise SystemExit(main())
'''})
    value=client.post('/api/local-projects/automation-imported/execute',json={'confirmed':True,'digest':project['digest'],'mode':'run','timeout_s':20}).json()
    assert client.post('/api/authoring/jobs/'+value['id']+'/cancel',json={'confirmed':True}).status_code==200
    result=wait(client,value)
    assert result['state']=='cancelled',result
    assert not list(p.root_dir().glob('.job-*'))


def test_declarations_can_be_authored_without_install_and_are_cas_guarded(local):
    client,_=local
    project=imported(client)
    path='/api/local-projects/automation-imported/dependencies'
    body={'digest':project['digest'],'declaration':{'schema_version':1,'python':{'requests':'2.32.3'},'node':{}}}
    response=client.put(path,json=body)
    assert response.status_code==200,response.text
    assert json.loads(response.json()['files']['autostation.dependencies.json'])==body['declaration']
    assert client.put(path,json=body).status_code==409
    assert not (p.project_dir('automation-imported')/'node_modules').exists()
