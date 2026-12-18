"""Harness control-flow tests: no installer, native jobs or credential stores run."""
import importlib.util
from pathlib import Path
import subprocess
import types
import pytest

ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location('mac_qualification',ROOT/'tools/qualification/macOS_installer.py')
mac=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mac)

@pytest.fixture
def exercise(tmp_path,monkeypatch):
    artifact=tmp_path/'health-check.dmg';artifact.write_bytes(b'candidate fixture')
    args=mac.parser().parse_args(['--artifact',str(artifact),'--version','0.1.0','--report',str(tmp_path/'report.json')])
    monkeypatch.setattr(mac.platform,'system',lambda:'Darwin')
    monkeypatch.setattr(mac.os,'getuid',lambda:501)
    commands=[]
    def run(argv,**kwargs):
        commands.append(argv)
        return subprocess.CompletedProcess(argv,113 if argv[:2]==['/bin/launchctl','print'] else 0,'','')
    return mac.Exercise(args,run=run,home=tmp_path/'clean-home'),commands


def test_default_only_preflights_no_install_or_native_vault(exercise):
    item,commands=exercise
    item.exercise()
    assert all(argv[:2]==['/bin/launchctl','print'] for argv in commands)
    assert item.installed==[]
    assert item.report['qualified'] is False
    assert item.report['environment']['clean_host_verified'] is False
    assert item.report['checks'][-1]['status']=='blocked'


def test_mutation_needs_all_disposable_optins(exercise,monkeypatch):
    item,commands=exercise
    item.args.allow_install=True
    monkeypatch.setattr(item,'install',lambda *a:pytest.fail('must not install'))
    with pytest.raises(RuntimeError,match='Mutation requires'):
        item.exercise()


def test_existing_installation_is_never_modified(exercise):
    item,commands=exercise
    item.root(item.args.automation).mkdir(parents=True)
    with pytest.raises(RuntimeError,match='pre-existing'):
        item.exercise()
    assert not item.installed


def test_business_login_candidate_rejected(exercise):
    item,commands=exercise
    item.args.automation='automation-certification-site'
    with pytest.raises(RuntimeError,match='reviewed portable'):
        item.exercise()


def test_unsigned_internal_keeps_actual_verdict_blocked(exercise):
    item,commands=exercise
    item.args.allow_unsigned=True
    item.run=lambda *a,**k:subprocess.CompletedProcess(a,1,'','unsigned test artifact')
    item.signature('codesign',['codesign','--verify','test.app'])
    check=item.report['checks'][-1]
    assert check['status']=='blocked' and check['native_verdict']=='rejected' and check['returncode']==1
    assert item.report['qualified'] is False
    item.args.allow_unsigned=False
    with pytest.raises(RuntimeError,match='signature verification rejected'):
        item.signature('codesign',['codesign','--verify','test.app'])


def test_failure_after_install_always_cleans_up(exercise,monkeypatch):
    item,commands=exercise
    item.args.allow_install=item.args.disposable_environment=True
    item.args.environment_id='disposable-vm';item.args.clean_snapshot_id='clean-snapshot'
    monkeypatch.setattr(item,'install',lambda *a:item.installed.append(item.args.automation))
    def failure(*args):raise RuntimeError('induced runtime failure')
    monkeypatch.setattr(item,'portable_run',failure)
    cleaned=[]
    monkeypatch.setattr(item,'cleanup',lambda:cleaned.extend(item.installed))
    with pytest.raises(RuntimeError,match='induced'):
        item.exercise()
    assert cleaned==[item.args.automation]


def test_temporary_vault_script_is_removed_even_when_roundtrip_fails(exercise,monkeypatch):
    item,_=exercise
    item.root(item.args.automation).mkdir(parents=True)
    def failure(*a,**kw):
        assert kw['sensitive'] is True
        script=item.root(item.args.automation)/'qualification-vault-test.py'
        source=script.read_text()
        assert "uuid.uuid4().hex" in source and 'finally:' in source
        assert 'print(' not in source
        raise RuntimeError('native credential access denied')
    monkeypatch.setattr(item,'command',failure)
    with pytest.raises(RuntimeError,match='denied'):
        item.credential_test(item.args.automation)
    assert not (item.root(item.args.automation)/'qualification-vault-test.py').exists()


def test_windows_harness_preserves_mutation_gates_and_unsigned_evidence():
    source=(ROOT/'tools/qualification/Windows_installer.ps1').read_text()
    for required in ('AllowInstall','DisposableEnvironment','CleanSnapshotId','AllowUnsigned','native_verdict',"qualified=$false",'Get-AuthenticodeSignature','/NORUN','TestNativeCredentials','finally:','healthy -eq $true'):
        assert required in source
    assert "$Automation='automation-health-check'" in source


def test_windows_native_parser_when_available(tmp_path):
    import shutil
    executable=shutil.which('pwsh') or shutil.which('powershell')
    if not executable:
        pytest.skip('Native PowerShell parser unavailable on this test host')
    parser=tmp_path/'parse.ps1'
    parser.write_text("param([string]$Target)\n$tokens=$null;$errors=$null\n[System.Management.Automation.Language.Parser]::ParseFile($Target,[ref]$tokens,[ref]$errors)|Out-Null\nif($errors.Count){$errors|ForEach-Object {$_.Message};exit 1}\n")
    out=subprocess.run([executable,'-NoProfile','-File',str(parser),str(ROOT/'tools/qualification/Windows_installer.ps1')],capture_output=True,text=True,timeout=30)
    assert out.returncode==0,out.stdout+out.stderr


def test_internal_unsigned_mode_reports_missing_native_tool_as_blocked(exercise):
    item,_=exercise
    item.args.allow_unsigned=True
    def missing(*args,**kwargs):raise FileNotFoundError('stapler unavailable')
    item.run=missing
    item.signature('notary-ticket',['xcrun','stapler','validate','candidate.app'])
    assert item.report['checks'][-1]['status']=='blocked'
    assert item.report['checks'][-1]['native_verdict']=='tool-unavailable'
    assert item.report['qualified'] is False
