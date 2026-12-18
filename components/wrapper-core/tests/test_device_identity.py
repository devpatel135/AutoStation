"""Device identity never touches the host vault; signature verification uses real Ed25519."""
import copy,json
from datetime import datetime,timedelta,timezone
import pytest
from wrapper_core import telemetry_identity as identity,ed25519
from wrapper_core.util import iso

@pytest.fixture
def enrolled(paths,monkeypatch):
    vault={}
    monkeypatch.setattr(identity.sys,'platform','darwin')
    monkeypatch.setattr(identity.secrets,'_allow_insecure',lambda:False)
    monkeypatch.setattr(identity.secrets,'credman_read',lambda target:vault.get(target))
    monkeypatch.setattr(identity.secrets,'credman_write',lambda target,value:vault.update({target:value}))
    monkeypatch.setattr(identity.secrets,'credman_delete',lambda target:vault.pop(target,None) is not None)
    monkeypatch.setattr(identity.secrets,'restrict_to_owner',lambda path:True)
    monkeypatch.setattr(identity,'hostname',lambda:'VDI-TEST')
    enrollment=identity.enroll(paths,'device-1',['auto-a'],['pilot'])
    manifest={'telemetry':{'devices':{'device-1':enrollment['enrollment']}}}
    record={'schema_version':1,'kind':'run','automation':'auto-a','host':'VDI-TEST','ring':'pilot','run_id':'run-1','status':'success','started_at':iso(),'ended_at':iso(),'result':{'healthy':True},'events':[]}
    return paths,vault,enrollment,manifest,record


def test_device_key_only_native_vault_and_explicit_enrollment(enrolled):
    paths,vault,enrollment,manifest,record=enrolled
    private=next(iter(vault.values()))
    assert private not in json.dumps(enrollment)
    assert private not in identity.device_path(paths).read_text()
    with pytest.raises(identity.IdentityError,match='exists'):
        identity.enroll(paths,'device-1',['auto-a'],['pilot'])
    signed=identity.sign_record(record,paths,'run','auto-a','run-1','pilot')
    assert identity.verify_run(signed,manifest)
    assert identity.verify_record(signed,manifest)['device_id']=='device-1'
    signed['_trust']={'status':'forged'}
    signed['_path']='run/derived/archive/path'
    assert identity.verify_run(signed,manifest)


@pytest.mark.parametrize('change',['body','host','ring','automation','run-id','revoked','key','scope','unsigned-forgery'])
def test_tamper_revocation_scope_and_legacy_cannot_authenticate(enrolled,change):
    paths,_,_,manifest,record=enrolled
    signed=identity.sign_record(record,paths,'run','auto-a','run-1','pilot')
    if change=='body':signed['result']['healthy']=False
    elif change=='host':signed['host']='ANOTHER-HOST'
    elif change=='ring':signed['ring']='broad'
    elif change=='automation':signed['automation']='auto-b'
    elif change=='run-id':signed['run_id']='different-run'
    elif change=='revoked':manifest['telemetry']['devices']['device-1']['status']='revoked'
    elif change=='key':manifest['telemetry']['devices']['device-1']['public_key']='a'*64
    elif change=='scope':manifest['telemetry']['devices']['device-1']['automations']=['auto-b']
    elif change=='unsigned-forgery':signed.pop('_telemetry');signed['_trust']={'status':'authenticated'}
    assert identity.verify_run(signed,manifest) is False


def test_paths_bound_and_timestamp_normalization_supported(enrolled):
    paths,_,_,manifest,record=enrolled
    signed=identity.sign_record(record,paths,'run','auto-a','run-1','pilot')
    with pytest.raises(identity.IdentityError,match='Transport path'):
        identity.verify_record(signed,manifest,artifact_id='renamed-id')
    # The existing analytics normalizer changes representation, not signed instants.
    signed['started_at']=signed['started_at'].replace('Z','+00:00')
    assert identity.verify_run(signed,manifest)


def test_missing_private_key_never_falls_back_to_unsigned(enrolled):
    paths,vault,_,_,record=enrolled
    vault.clear()
    with pytest.raises(identity.IdentityError,match='key missing'):
        identity.sign_record(record,paths,'run','auto-a','run-1','pilot')


def test_transport_spool_retries_same_signed_identity_without_key_export(enrolled,monkeypatch):
    from wrapper_core import transport
    paths,vault,_,manifest,record=enrolled
    sent=[]
    class Offline:
        def send(self,*args):raise transport.TransportError('temporary outage')
    monkeypatch.setattr(transport,'get_transport',lambda paths:Offline())
    assert transport.emit('run','auto-a','run-1',record,paths) is False
    spool=next(paths.spool.glob('*.json'));queued=json.loads(spool.read_text())
    nonce=queued['payload']['_telemetry']['context']['nonce']
    assert next(iter(vault.values())) not in spool.read_text()
    class Online:
        def send(self,*args):sent.append(args)
    monkeypatch.setattr(transport,'get_transport',lambda paths:Online())
    vault.clear()
    assert transport.flush_spool(paths)==1
    assert sent[0][3]['_telemetry']['context']['nonce']==nonce
    assert identity.verify_run(sent[0][3],manifest)


def test_configured_key_failure_never_sends_an_unsigned_record(enrolled,monkeypatch):
    from wrapper_core import transport
    paths,vault,_,_,record=enrolled
    vault.clear()
    class MustNotSend:
        def send(self,*args):pytest.fail('Configured emitter cannot downgrade to unsigned')
    monkeypatch.setattr(transport,'get_transport',lambda paths:MustNotSend())
    assert transport.emit('run','auto-a','run-1',record,paths) is False
    assert next(paths.spool.glob('*.json')).is_file()


def test_public_proposal_uses_explicit_host_hash_and_cli_help_is_safe(enrolled,capsys):
    from wrapper_core import cli
    _,_,proposal,_,_=enrolled
    assert proposal['enrollment']['host'].startswith('sha256-')
    assert 'VDI-TEST' not in json.dumps(proposal)
    with pytest.raises(SystemExit) as exc:cli.main(['telemetry-enroll','--help'])
    assert exc.value.code==0 and '--device-id' in capsys.readouterr().out


def test_local_forget_releases_native_key_and_is_not_registry_revocation(enrolled):
    paths,vault,_,manifest,record=enrolled
    signed=identity.sign_record(record,paths,'run','auto-a','run-1','pilot')
    result=identity.forget_local(paths,'device-1')
    assert not vault and not identity.device_path(paths).exists()
    assert result['registry_revocation_still_required']
    assert identity.verify_run(signed,manifest)


def test_failed_native_forget_preserves_metadata(enrolled,monkeypatch):
    paths,_,_,_,_=enrolled
    monkeypatch.setattr(identity.secrets,'credman_delete',lambda target:False)
    with pytest.raises(identity.IdentityError,match='metadata retained'):
        identity.forget_local(paths,'device-1')
    assert identity.device_path(paths).exists()
