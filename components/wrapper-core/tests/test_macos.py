"""Native boundaries tested with injected OS services, never mutate the host."""
import os
import plistlib
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from wrapper_core import macos, secrets


def test_native_registration_replaces_and_removes(paths, tmp_path):
    loaded = set()
    def launch(args):
        if args[1] == 'bootstrap':
            data = plistlib.loads(Path(args[-1]).read_bytes())
            loaded.add(data['Label'])
        elif args[1] == 'bootout':
            loaded.discard(args[-1].split('/')[-1])
        elif args[1] == 'print':
            return subprocess.CompletedProcess(args, 0 if args[-1].split('/')[-1] in loaded else 113)
        return subprocess.CompletedProcess(args, 0)
    sched = macos.MacScheduler(paths, launch, '/Applications/App with spaces/python', tmp_path/'agents')
    config = {'timezone':'UTC','slots':[{'id':'daily','type':'daily','time':'12:00'}]}
    assert sched.register('automation-a', config)
    assert not sched.register('automation-a', config)
    data = plistlib.loads(next((tmp_path/'agents').glob('*.plist')).read_bytes())
    assert data['ProgramArguments'][0] == '/Applications/App with spaces/python'
    assert data['StartInterval'] == 60
    assert sched.register_heartbeat()
    sched.unregister('automation-a')
    sched.unregister_heartbeat()
    assert not loaded
    assert not list((tmp_path/'agents').glob('*.plist'))


def test_registration_failure_is_not_success(paths, tmp_path):
    sched = macos.MacScheduler(paths, lambda a: subprocess.CompletedProcess(a, 5), agents_dir=tmp_path)
    with pytest.raises(RuntimeError, match='registration failed'):
        sched.register('automation-a', {'slots':[]})
    assert not list(tmp_path.glob('*.plist'))


@pytest.mark.skipif(os.name == "nt", reason="fcntl claim lock is a macOS/POSIX boundary")
def test_timezone_and_once_per_occurrence(paths):
    config = {'timezone':'America/New_York','slots':[{'id':'daily','type':'daily','time':'08:30'}]}
    from wrapper_core.util import write_json
    write_json(paths.state/'mac-schedule-automation-a.json', config)
    now = datetime(2026, 12, 18, 13, 30, tzinfo=timezone.utc)
    calls=[]
    macos.tick('automation-a', paths, now, lambda *a, **k: calls.append(a))
    macos.tick('automation-a', paths, now, lambda *a, **k: calls.append(a))
    assert calls == [('automation-a','daily')]
    assert not macos.due(config['slots'][0], config, datetime(2026,12,18,14,30,tzinfo=timezone.utc))


def test_unknown_timezone_rejected(paths, tmp_path):
    sched = macos.MacScheduler(paths, agents_dir=tmp_path)
    with pytest.raises(Exception):
        sched.register('automation-a', {'timezone':'Invalid/Zone','slots':[]})


@pytest.mark.skipif(os.name == "nt", reason="Windows uses its existing DPAPI implementation")
def test_mac_secrets_use_native_vault_without_plaintext(monkeypatch):
    from wrapper_core import native_credentials
    vault = {}
    monkeypatch.setattr(secrets, 'IS_MACOS', True)
    monkeypatch.delenv('AUTOMAGIX_ALLOW_INSECURE_SECRETS', raising=False)
    monkeypatch.setattr(native_credentials, 'write', lambda k,v: vault.update({k:v}))
    monkeypatch.setattr(native_credentials, 'read', lambda k: vault.get(k))
    monkeypatch.setattr(native_credentials, 'delete', lambda k: vault.pop(k, None) is not None)
    blob = secrets.dpapi_protect(b'top secret')
    assert blob.startswith(b'KEYCHAIN:') and b'top secret' not in blob
    assert secrets.dpapi_unprotect(blob) == b'top secret'
    secrets.credman_write('connection', 'password')
    assert secrets.credman_read('connection') == 'password'
    assert secrets.credman_delete('connection')


def test_local_registry_does_not_access_native_credentials(paths, tmp_path, monkeypatch):
    from wrapper_core import selfheal, miniyaml
    registry = tmp_path/'registry'
    registry.mkdir()
    (registry/'manifest.yaml').write_text(miniyaml.dumps({'schema_version':1,'automations':{}}))
    def denied(*args):
        raise AssertionError('Local registry must not access a credential vault')
    monkeypatch.setattr(secrets, 'get_registry_token', denied)
    result = selfheal.run(paths, {'ring':'dev','registry_url':str(registry)}, None)
    assert result.manifest == {'schema_version':1,'automations':{}}


@pytest.mark.skipif(os.name == "nt", reason="Windows uses existing shared-profile CredMan lifecycle")
def test_mac_vault_profiles_do_not_delete_each_others_credentials(monkeypatch, tmp_path):
    from wrapper_core import native_credentials
    vault={}
    monkeypatch.setattr(secrets,'IS_MACOS',True)
    monkeypatch.delenv('AUTOMAGIX_ALLOW_INSECURE_SECRETS',raising=False)
    monkeypatch.setattr(native_credentials,'write',lambda k,v:vault.update({k:v}))
    monkeypatch.setattr(native_credentials,'read',lambda k:vault.get(k))
    monkeypatch.setattr(native_credentials,'delete',lambda k:vault.pop(k,None) is not None)
    monkeypatch.setenv('AUTOMAGIX_HOME',str(tmp_path/'one'))
    secrets.credman_write('AUTOMAGIX/registry_token','one-secret')
    monkeypatch.setenv('AUTOMAGIX_HOME',str(tmp_path/'two'))
    secrets.credman_write('AUTOMAGIX/registry_token','two-secret')
    secrets.credman_delete('AUTOMAGIX/registry_token')
    monkeypatch.setenv('AUTOMAGIX_HOME',str(tmp_path/'one'))
    assert secrets.credman_read('AUTOMAGIX/registry_token')=='one-secret'
