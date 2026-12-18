"""User logging credentials never enter public installers or command output."""
import json,subprocess
import pytest
from wrapper_core import logging_enrollment as logging,secrets,cli
TOKEN='synthetic_personal_credential_123'

@pytest.fixture
def native(paths,monkeypatch):
    values={}
    monkeypatch.delenv('AUTOMAGIX_LOG_REMOTE',raising=False)
    monkeypatch.delenv('AUTOMAGIX_LOG_TRANSPORT',raising=False)
    monkeypatch.setattr(logging.sys,'platform','darwin')
    monkeypatch.setattr(secrets,'_allow_insecure',lambda:False)
    monkeypatch.setattr(secrets,'credman_read',lambda key:values.get(key))
    monkeypatch.setattr(secrets,'credman_write',lambda key,value:values.update({key:value}))
    monkeypatch.setattr(secrets,'credman_delete',lambda key:values.pop(key,None) is not None)
    return paths,values


def test_native_enrollment_runtime_lookup_rotation_and_forget(native):
    paths,values=native
    result=logging.enroll(paths,'team/private-logs',token=TOKEN)
    assert TOKEN not in json.dumps(result) and TOKEN not in paths.platform_json.read_text()
    assert secrets.get_logging_token(paths)==TOKEN
    original=json.loads(paths.platform_json.read_text())['logging_auth_target']
    logging.enroll(paths,'team/private-logs',token=TOKEN+'2')
    assert secrets.get_logging_token(paths)==TOKEN+'2'
    assert original not in values and len(values)==1
    forgotten=logging.forget(paths)
    assert not values and forgotten['remote_token_revocation_required']
    assert secrets.get_logging_token(paths) is None
    assert json.loads(paths.platform_json.read_text())['log_transport']=='dir'


def test_config_failure_rolls_back_new_native_value_without_changing_old(native,monkeypatch):
    paths,values=native
    logging.enroll(paths,'team/logs',token=TOKEN)
    original=paths.platform_json.read_bytes();old_values=dict(values)
    def failed(*args):raise OSError('induced config write failure')
    monkeypatch.setattr(logging,'atomic_write_text',failed)
    with pytest.raises(OSError):logging.enroll(paths,'team/logs',token=TOKEN+'2')
    assert paths.platform_json.read_bytes()==original and values==old_values


def test_configured_backend_never_falls_back_to_env_or_legacy_blob(native,monkeypatch):
    paths,values=native
    logging.enroll(paths,'team/logs',token=TOKEN)
    values.clear()
    monkeypatch.setenv('AUTOMAGIX_LOGGING_TOKEN','old_env_credential')
    (paths.secrets/'logging_token.dpapi').write_bytes(b'old blob')
    monkeypatch.setattr(secrets,'unprotect_file',lambda p:pytest.fail('must not read legacy credential'))
    with pytest.raises(logging.EnrollmentError,match='unavailable'):secrets.get_logging_token(paths)
    config=json.loads(paths.platform_json.read_text());config['logging_auth']='unknown';paths.platform_json.write_text(json.dumps(config))
    with pytest.raises(logging.EnrollmentError,match='legacy fallback'):secrets.get_logging_token(paths)


def test_legacy_unconfigured_readback_still_supported(paths,monkeypatch):
    monkeypatch.setenv('AUTOMAGIX_LOGGING_TOKEN',TOKEN)
    assert secrets.get_logging_token(paths)==TOKEN


def test_gh_backend_uses_only_explicit_current_cli_login(native,monkeypatch):
    paths,values=native
    calls=[]
    def run(args,**kwargs):
        calls.append((args,kwargs))
        return subprocess.CompletedProcess(args,0,TOKEN+'\n','')
    monkeypatch.setattr(logging.subprocess,'run',run)
    monkeypatch.setenv('GH_TOKEN','must-not-be-inherited')
    monkeypatch.setenv('GITHUB_TOKEN','must-not-be-inherited-either')
    result=logging.enroll(paths,'team/logs',backend='github-cli')
    assert not values and result['backend']=='github-cli'
    assert secrets.get_logging_token(paths)==TOKEN
    assert all(call[0]==['gh','auth','token','--hostname','github.com'] for call in calls)
    assert all('GH_TOKEN' not in call[1]['env'] and 'GITHUB_TOKEN' not in call[1]['env'] for call in calls)
    assert all(TOKEN not in str(call[0]) for call in calls)
    logging.forget(paths)
    assert not values  # never log out or remove the user's shared gh login


@pytest.mark.parametrize('repo',['https://example.com/team/logs','team/../logs','team/logs?token=x','team/logs.git','team/..'])
def test_invalid_repository_never_reaches_native_vault(native,repo):
    paths,values=native
    with pytest.raises(logging.EnrollmentError):logging.enroll(paths,repo,token=TOKEN)
    assert not values and not paths.platform_json.exists()


def test_cli_secret_never_in_output(native,monkeypatch,capsys):
    paths,values=native
    monkeypatch.setattr(logging.sys.stdin,'isatty',lambda:True)
    monkeypatch.setattr(logging.getpass,'getpass',lambda prompt:TOKEN)
    assert cli.main(['logging-enroll','--repo','team/logs'])==0
    output=capsys.readouterr()
    assert TOKEN not in output.out+output.err
    assert values


def test_forget_config_failure_preserves_native_key(native,monkeypatch):
    paths,values=native
    logging.enroll(paths,'team/logs',token=TOKEN)
    old=paths.platform_json.read_bytes();keys=dict(values)
    def fail(*args):raise OSError('disk failure')
    monkeypatch.setattr(logging,'atomic_write_text',fail)
    with pytest.raises(OSError):logging.forget(paths)
    assert paths.platform_json.read_bytes()==old and values==keys


def test_cleanup_failure_keeps_only_reference_and_retry(native,monkeypatch):
    paths,values=native
    logging.enroll(paths,'team/logs',token=TOKEN)
    def fail(key):raise RuntimeError('native unavailable')
    with monkeypatch.context() as m:
        m.setattr(secrets,'credman_delete',fail)
        with pytest.raises(logging.EnrollmentError,match='reference retained'):logging.forget(paths)
    refs=list(paths.secrets.glob('logging-enrollment-*.json'))
    assert len(refs)==1 and TOKEN not in refs[0].read_text()
    assert secrets.get_logging_token(paths) is None
    assert logging.cleanup_pending(paths)=={'cleanup_completed':1}
    assert not values and not refs[0].exists()


def test_gh_and_native_error_messages_never_print_credentials(native,monkeypatch,capsys):
    paths,values=native
    monkeypatch.setattr(logging.subprocess,'run',lambda *a,**k:subprocess.CompletedProcess(a,1,TOKEN,TOKEN))
    assert logging.main(['--repo','team/logs','--backend','github-cli'])==1
    assert TOKEN not in str(capsys.readouterr())
    monkeypatch.setattr(logging.sys.stdin,'isatty',lambda:True)
    monkeypatch.setattr(logging.getpass,'getpass',lambda prompt:TOKEN)
    def failed(*args):raise RuntimeError(TOKEN)
    monkeypatch.setattr(secrets,'credman_write',failed)
    assert logging.main(['--repo','team/logs'])==1
    assert TOKEN not in str(capsys.readouterr())


def test_enrolled_credentials_cannot_be_redirected_or_retargeted(native,monkeypatch):
    from wrapper_core.transport import GitHubApiTransport,TransportError
    import urllib.request
    paths,values=native
    logging.enroll(paths,'team/logs',token=TOKEN)
    monkeypatch.setenv('AUTOMAGIX_GITHUB_API','https://attacker.invalid')
    with pytest.raises(TransportError,match='official API'):
        GitHubApiTransport('team/logs','dev',paths)._call('GET','/repos/team/logs')
    monkeypatch.delenv('AUTOMAGIX_GITHUB_API')
    with pytest.raises(TransportError,match='official API'):
        GitHubApiTransport('team/other','dev',paths)._call('GET','/repos/team/other')
    seen=[]
    class Response:
        status=200
        def read(self):return b'{}'
        def __enter__(self):return self
        def __exit__(self,*args):pass
    class Opener:
        def open(self,req,**kwargs):return Response()
    def build(handler):
        seen.append(handler.redirect_request(None,None,None,None,None,None))
        return Opener()
    monkeypatch.setattr(urllib.request,'build_opener',build)
    assert GitHubApiTransport('team/logs','dev',paths)._call('GET','/repos/team/logs')==(200,{})
    assert seen==[None]
    monkeypatch.setenv('AUTOMAGIX_LOG_REMOTE','team/other')
    with pytest.raises(logging.EnrollmentError,match='repository changed'):secrets.get_logging_token(paths)


def test_explicit_gh_capture_uses_native_vault_only(native,monkeypatch):
    paths,values=native
    monkeypatch.setattr(logging,'gh_token',lambda:TOKEN)
    logging.enroll(paths,'team/logs',from_gh=True)
    assert list(values.values())==[TOKEN]
    monkeypatch.setattr(logging,'gh_token',lambda:pytest.fail('native backend must not query gh'))
    assert secrets.get_logging_token(paths)==TOKEN


def test_cleanup_cannot_delete_arbitrary_native_reference(native):
    paths,values=native
    values['other/application']='other-value'
    reference=paths.secrets/'logging-enrollment-invalid.json'
    reference.write_text(json.dumps({'target':'other/application','cleanup_required':True}))
    with pytest.raises(logging.EnrollmentError,match='reference'):logging.cleanup_pending(paths)
    assert values=={'other/application':'other-value'} and reference.exists()
