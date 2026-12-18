"""Native cleanup failure retains revocation references; no real vault use."""
import os
import pytest
from wrapper_core import secrets, native_credentials
pytestmark=pytest.mark.skipif(os.name=='nt',reason='Windows uses unchanged DPAPI implementation')

@pytest.fixture
def vault(monkeypatch):
    values={}
    monkeypatch.setattr(secrets,'IS_MACOS',True)
    monkeypatch.delenv('AUTOMAGIX_ALLOW_INSECURE_SECRETS',raising=False)
    monkeypatch.setattr(native_credentials,'write',lambda k,v:values.update({k:v}))
    monkeypatch.setattr(native_credentials,'read',lambda k:values.get(k))
    monkeypatch.setattr(native_credentials,'delete',lambda k:values.pop(k,None) is not None)
    return values

def test_protect_replace_refresh_and_wipe_revoke_old_entries(vault,paths,tmp_path):
    source=tmp_path/'input'
    source.write_bytes(b'first secret')
    destination=paths.secrets/'logging_token.dpapi'
    secrets.protect_file(source,destination)
    first=destination.read_bytes()
    assert secrets.unprotect_file(destination)==b'first secret' and len(vault)==1
    source.write_bytes(b'second secret')
    secrets.protect_file(source,destination)
    assert destination.read_bytes()!=first and len(vault)==1
    secrets.refresh_dpapi_secret(paths,'logging_token',b'third secret')
    assert secrets.unprotect_file(destination)==b'third secret' and len(vault)==1
    assert not list(paths.secrets.glob('*.keychain-retired'))
    secrets.wipe_file(destination)
    assert not destination.exists() and not vault

def test_wipe_failure_retains_reference_and_secret(vault,paths,monkeypatch):
    destination=secrets.refresh_dpapi_secret(paths,'logging_token',b'secret')
    marker=destination.read_bytes()
    def denied(*args): raise RuntimeError('Keychain denied deletion')
    monkeypatch.setattr(native_credentials,'delete',denied)
    with pytest.raises(secrets.SecretError,match='reference file retained'):
        secrets.wipe_file(destination)
    assert destination.read_bytes()==marker and len(vault)==1

def test_refresh_failure_retains_retired_marker_for_retry(vault,paths,monkeypatch):
    destination=secrets.refresh_dpapi_secret(paths,'logging_token',b'old')
    previous=destination.read_bytes()
    real_delete=native_credentials.delete
    def denied(*args): raise RuntimeError('Keychain denied deletion')
    monkeypatch.setattr(native_credentials,'delete',denied)
    with pytest.raises(secrets.SecretError,match='reference file retained'):
        secrets.refresh_dpapi_secret(paths,'logging_token',b'new')
    retired=list(paths.secrets.glob('*.keychain-retired'))
    assert len(retired)==1 and retired[0].read_bytes()==previous
    assert secrets.unprotect_file(destination)==b'new' and len(vault)==2
    with pytest.raises(secrets.SecretError):
        secrets.refresh_dpapi_secret(paths,'logging_token',b'newer')
    assert len(vault)==2
    monkeypatch.setattr(native_credentials,'delete',real_delete)
    secrets.wipe_file(retired[0])
    secrets.wipe_file(destination)
    assert not vault

def test_malformed_keychain_marker_cannot_delete_other_entries(vault,paths,monkeypatch):
    called=[]
    monkeypatch.setattr(native_credentials,'delete',lambda target:called.append(target))
    for i,marker in enumerate((b'KEYCHAIN:AUTOMAGIX/registry_token',b'KEYCHAIN:blob/../other',b'KEYCHAIN:blob/not-a-uuid')):
        destination=paths.secrets/('bad'+str(i))
        destination.write_bytes(marker)
        secrets.wipe_file(destination)
    assert not called

def test_failed_atomic_rotation_preserves_old_key_and_cleans_uncommitted_key(vault,paths,monkeypatch):
    destination=secrets.refresh_dpapi_secret(paths,'logging_token',b'old')
    marker=destination.read_bytes()
    original_replace=secrets.os.replace
    def failed_replace(source,target):
        if target==destination:
            raise OSError('Replacement denied')
        return original_replace(source,target)
    monkeypatch.setattr(secrets.os,'replace',failed_replace)
    with pytest.raises(OSError,match='Replacement denied'):
        secrets.refresh_dpapi_secret(paths,'logging_token',b'new')
    assert destination.read_bytes()==marker and len(vault)==1
    assert secrets.unprotect_file(destination)==b'old'
    assert not list(paths.secrets.glob('*.keychain-retired'))


def test_uninstall_retries_retired_native_keys(vault,paths,monkeypatch):
    from wrapper_core import lifecycle, selfheal
    destination=secrets.refresh_dpapi_secret(paths,'logging_token',b'old')
    original_delete=native_credentials.delete
    def denied(*args): raise RuntimeError('Native deletion denied')
    monkeypatch.setattr(native_credentials,'delete',denied)
    with pytest.raises(secrets.SecretError):
        secrets.refresh_dpapi_secret(paths,'logging_token',b'new')
    assert len(vault)==2
    monkeypatch.setattr(native_credentials,'delete',original_delete)
    selfheal.write_installed(paths,{'components':{},'automations':{'automation-test':'1.0.0'}})
    lifecycle.uninstall_automation('automation-test',paths=paths)
    assert not vault
    assert not destination.exists()
    assert not list(paths.secrets.glob('*.keychain-retired'))
