"""Authenticated ingest, restart replay receipts, and adversarial legacy uploads."""
import copy,json,shutil,sqlite3
from pathlib import Path
import pytest
from automation_logging import ingest,analytics
from factories import NOW,run_record
from wrapper_core import telemetry_identity as identity
from wrapper_core.paths import Paths

@pytest.fixture
def setup(tmp_path,monkeypatch):
    vault={};paths=Paths(tmp_path/'device').ensure()
    monkeypatch.setenv('AUTOMAGIX_HOME',str(paths.root))
    monkeypatch.setattr(identity.sys,'platform','darwin')
    monkeypatch.setattr(identity.secrets,'_allow_insecure',lambda:False)
    monkeypatch.setattr(identity.secrets,'credman_read',lambda k:vault.get(k))
    monkeypatch.setattr(identity.secrets,'credman_write',lambda k,v:vault.update({k:v}))
    monkeypatch.setattr(identity.secrets,'credman_delete',lambda k:vault.pop(k,None) is not None)
    monkeypatch.setattr(identity.secrets,'restrict_to_owner',lambda p:True)
    monkeypatch.setattr(identity,'hostname',lambda:'VDI-TEST')
    enrollment=identity.enroll(paths,'device-1',['auto-a'],['pilot'])
    manifest={'telemetry':{'devices':{'device-1':enrollment['enrollment']}}}
    record=run_record('auto-a',NOW,host='VDI-TEST',ring='pilot')
    signed=identity.sign_record(record,paths,'run','auto-a',record['run_id'],'pilot')
    return paths,manifest,signed


def upload(root,record,artifact_id=None):
    target=root/'ingest/pilot/run/auto-a'/((artifact_id or record['run_id'])+'.json')
    target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(record))


def test_authenticated_restart_duplicates_and_rebuilt_archive(setup,tmp_path):
    _,manifest,record=setup
    source=tmp_path/'uploads';archive=tmp_path/'archive';state=tmp_path/'trusted-state/replay.sqlite'
    upload(source,record)
    assert ingest.ingest_dir(source,archive,manifest=manifest,replay_state=state)['authenticated']==1
    upload(source,record)
    assert ingest.ingest_dir(source,archive,manifest=manifest,replay_state=state)['duplicates']==1
    # A fresh CI archive can rehydrate identical signed data from the hash-only receipt.
    shutil.rmtree(archive);upload(source,record)
    assert ingest.ingest_dir(source,archive,manifest=manifest,replay_state=state)['authenticated']==1
    with sqlite3.connect(state) as db:
        rows=db.execute('SELECT * FROM receipts').fetchall()
    assert len(rows)==1 and all(len(v)==64 for v in rows[0])
    assert 'VDI-TEST' not in state.read_bytes().decode('latin1')
    loaded=analytics.load_archive(archive,now=NOW).runs[0]
    assert identity.verify_run(loaded,manifest)
    manifest['telemetry']['devices']['device-1']['status']='revoked'
    assert not identity.verify_run(loaded,manifest)


@pytest.mark.parametrize('change',['tamper','rename','revoked'])
def test_forgery_and_revoked_uploads_are_rejected(setup,tmp_path,change):
    _,manifest,record=setup
    if change=='tamper':record['status']='failed'
    elif change=='revoked':manifest['telemetry']['devices']['device-1']['status']='revoked'
    source=tmp_path/'uploads';upload(source,record,'renamed' if change=='rename' else None)
    stats=ingest.ingest_dir(source,tmp_path/'archive',manifest=manifest)
    assert stats['rejected']==1 and stats['archived']==0


def test_shared_token_legacy_trust_flag_is_always_advisory(setup,tmp_path):
    _,manifest,signed=setup
    signed.pop('_telemetry');signed['_trust']={'status':'authenticated','device_id':'forged'}
    source=tmp_path/'uploads';upload(source,signed)
    archive=tmp_path/'archive';stats=ingest.ingest_dir(source,archive,manifest=manifest)
    assert stats['advisory']==1
    stored=next((archive/'run').rglob('*.json'))
    record=json.loads(stored.read_text());assert record['_trust']['status']=='advisory'
    assert not identity.verify_run(record,manifest)


def test_same_device_nonce_cannot_be_reused_for_different_signed_artifact(setup,tmp_path):
    from wrapper_core import ed25519
    _,manifest,record=setup
    source=tmp_path/'uploads';archive=tmp_path/'archive'
    upload(source,record);assert ingest.ingest_dir(source,archive,manifest=manifest)['authenticated']==1
    changed=copy.deepcopy(record);changed['run_id']='different-run-id'
    changed['_telemetry']['context']['artifact_id']='different-run-id'
    seed=bytes.fromhex(identity.secrets.credman_read('AUTOMAGIX/telemetry/device-1'))
    changed['_telemetry']['signature']=ed25519.sign(seed,identity.message(changed,changed['_telemetry']['context'])).hex()
    assert identity.verify_run(changed,manifest)
    upload(source,changed)
    assert ingest.ingest_dir(source,archive,manifest=manifest)['rejected']==1


def test_authenticated_upload_replaces_forged_legacy_collision(setup,tmp_path):
    _,manifest,signed=setup
    legacy={k:v for k,v in signed.items() if k!='_telemetry'};legacy['synopsis']='forged advisory data'
    source=tmp_path/'uploads';archive=tmp_path/'archive'
    upload(source,legacy);assert ingest.ingest_dir(source,archive,manifest=manifest)['advisory']==1
    upload(source,signed);assert ingest.ingest_dir(source,archive,manifest=manifest)['authenticated']==1
    stored=json.loads(next((archive/'run').rglob('*.json')).read_text())
    assert identity.verify_run(stored,manifest) and stored.get('synopsis')!='forged advisory data'


def test_ingest_cli_accepts_reviewed_manifest_and_receipt_path(setup,tmp_path,capsys):
    from automation_logging import cli
    from wrapper_core import miniyaml
    _,manifest,record=setup
    source=tmp_path/'uploads';upload(source,record)
    manifest_path=tmp_path/'manifest.yaml'
    manifest_path.write_text(miniyaml.dumps({'schema_version':1,'automations':{},**manifest}))
    replay=tmp_path/'protected/replay.sqlite'
    assert cli.main(['ingest','--source','dir','--from',str(source),'--out',str(tmp_path/'archive'),
                     '--manifest',str(manifest_path),'--replay-state',str(replay)])==0
    assert json.loads(capsys.readouterr().out)['authenticated']==1
    assert replay.exists()
