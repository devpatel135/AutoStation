"""Application TLS and activation boundaries; never modify native host trust or jobs."""
import ssl
import subprocess
import sys
import types
import pytest
from wrapper_core import macos_bootstrap as bootstrap, selfheal


def test_native_tls_uses_os_trust_without_disabling_verification(monkeypatch,tmp_path):
    monkeypatch.setattr(bootstrap.sys,'platform','darwin')
    ca=tmp_path/'enterprise.pem'
    ca.write_text('certificate fixture')
    monkeypatch.setenv('AUTOSTATION_CA_BUNDLE',str(ca))
    calls=[]
    context=types.SimpleNamespace(check_hostname=True,verify_mode=ssl.CERT_REQUIRED,
                                  load_verify_locations=lambda **kw:calls.append(kw))
    monkeypatch.setattr(bootstrap.ssl,'create_default_context',lambda *a,**k:context)
    monkeypatch.setitem(sys.modules,'truststore',types.SimpleNamespace(inject_into_ssl=lambda:calls.append('native-trust')))
    assert bootstrap.configure_tls()
    assert ssl.create_default_context() is context
    assert calls==['native-trust',{'cafile':str(ca)}]
    assert context.check_hostname and context.verify_mode==ssl.CERT_REQUIRED


def test_native_tls_missing_dependency_or_ca_fails_closed(monkeypatch,tmp_path):
    monkeypatch.setattr(bootstrap.sys,'platform','darwin')
    monkeypatch.delenv('AUTOSTATION_CA_BUNDLE',raising=False)
    monkeypatch.delenv('SSL_CERT_FILE',raising=False)
    monkeypatch.setitem(sys.modules,'truststore',None)
    with pytest.raises(RuntimeError,match='dependency missing'):
        bootstrap.configure_tls()
    monkeypatch.setenv('AUTOSTATION_CA_BUNDLE',str(tmp_path/'absent'))
    with pytest.raises(RuntimeError,match='CA bundle is missing'):
        bootstrap.configure_tls()


def test_windows_tls_is_unchanged(monkeypatch):
    monkeypatch.setattr(bootstrap.sys,'platform','win32')
    monkeypatch.setitem(sys.modules,'truststore',None)
    assert bootstrap.configure_tls() is False


def test_activation_helper_does_not_recurse(paths,monkeypatch):
    (paths.root/'wrapper-core.pending').mkdir()
    monkeypatch.setattr(bootstrap.subprocess,'run',lambda *a,**k:pytest.fail('must not recurse'))
    assert bootstrap.activate_pending(paths.root,['app','--module','wrapper_core','apply-pending']) is False


def test_failed_pending_swap_never_restarts(paths,monkeypatch):
    pending=paths.root/'wrapper-core.pending'
    pending.mkdir()
    (pending/'VERSION').write_text('0.8.1')
    def broken(*a,**k): raise subprocess.CalledProcessError(1,a)
    monkeypatch.setattr(bootstrap.subprocess,'run',broken)
    monkeypatch.setattr(bootstrap.os,'execv',lambda *a:pytest.fail('failed swap must not restart'))
    with pytest.raises(subprocess.CalledProcessError):
        bootstrap.activate_pending(paths.root,['app','--module','wrapper_core.macos','automation-test'])
    assert pending.exists()


@pytest.mark.parametrize('version',['0.7.0','0.8.0-rc1','invalid'])
def test_mac_wrapper_floor_refuses_downgrade_before_download(paths,monkeypatch,version):
    monkeypatch.setattr(selfheal,'runtime_platform',lambda:'macos-arm64')
    monkeypatch.setattr(selfheal,'download_and_stage',lambda *a:pytest.fail('must not download unsupported wrapper'))
    with pytest.raises(selfheal.HealError,match='native runtime downgrade'):
        selfheal.install_component(paths,'wrapper-core',version,{'url':'old.zip','sha256':'a'*64},'/registry',None)


def test_preexisting_unsupported_pending_wrapper_cannot_activate(paths,monkeypatch):
    monkeypatch.setattr(selfheal,'runtime_platform',lambda:'macos-arm64')
    pending=paths.root/'wrapper-core.pending'
    pending.mkdir()
    (pending/'VERSION').write_text('0.7.0')
    with pytest.raises(selfheal.HealError,match='native runtime downgrade'):
        selfheal.apply_pending(paths)
    assert pending.exists()
