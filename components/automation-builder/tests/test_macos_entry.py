"""Installer/lifecycle integration without OS scheduler, vault, processes or user paths."""
import hashlib
import importlib.util
import json
import os
import sys
import types
import zipfile
from pathlib import Path
import pytest

ENTRY=Path(__file__).resolve().parents[1]/'macos/automation_entry.py'
WRAPPER=Path(__file__).resolve().parents[2]/'wrapper-core'
sys.path.insert(0,str(WRAPPER))


@pytest.fixture
def installed_entry(tmp_path,monkeypatch):
    real_python=sys.executable
    from wrapper_core import macos_bootstrap
    monkeypatch.setattr(macos_bootstrap,'configure_tls',lambda:False)
    home=tmp_path/'home'
    monkeypatch.setattr(Path,'home',classmethod(lambda cls:home))
    monkeypatch.setattr(sys,'path',list(sys.path))
    monkeypatch.setenv('AUTOMAGIX_HOME',str(tmp_path/'unused'))
    monkeypatch.setenv('AUTOMAGIX_NODE','')
    resource=tmp_path/'resources'
    (resource/'wrapper-core/wrapper_core').mkdir(parents=True)
    (resource/'wrapper-core/wrapper_core/__init__.py').write_text('# bundled wrapper')
    (resource/'wrapper-core/VERSION').write_text('0.7.0')
    (resource/'execution-framework/node').mkdir(parents=True)
    (resource/'execution-framework/node/node').write_text('native node fixture')
    (resource/'execution-framework/VERSION').write_text('0.4.1')
    with zipfile.ZipFile(resource/'payload.zip','w') as z:
        z.writestr('automation.yaml','name: automation-test\nversion: 1.0.0\nruntime: python\nentrypoint: main.py\nplatforms: [windows, macos]\n')
        z.writestr('main.py','print("test")')
    config={'automation':'automation-test','version':'1.0.0','payload_sha256':hashlib.sha256((resource/'payload.zip').read_bytes()).hexdigest(),
            'ring':'pilot','registry_url':'https://example.com/registry/','registry_pubkeys':['a'*64],
            'wrapper_version':'0.7.0','framework_version':'0.4.1','arch':'arm64'}
    (resource/'automation-install.json').write_text(json.dumps(config))
    monkeypatch.setattr(sys,'_MEIPASS',str(resource),raising=False)
    app=home/'Applications/AutoStation/automation-test.app'
    binary=app/'Contents/MacOS/automation-test'
    binary.parent.mkdir(parents=True)
    binary.write_text('app fixture')
    monkeypatch.setattr(sys,'executable',str(binary))
    monkeypatch.setattr(sys,'argv',[str(binary)])
    import wrapper_core.lifecycle as lifecycle
    import wrapper_core.runner as runner
    calls=[]
    monkeypatch.setattr(lifecycle,'install_automation',lambda name,paths:(calls.append(('install',name,paths.root)) or {'ok':True}))
    monkeypatch.setattr(lifecycle,'uninstall_automation',lambda name,paths:(calls.append(('uninstall',name,paths.root)) or {'automation':name,'removed':['scheduled tasks'],'kept':[]}))
    monkeypatch.setattr(runner,'run_automation',lambda name,paths:(calls.append(('run',name,paths.root)) or types.SimpleNamespace(exit_code=0)))
    spec=importlib.util.spec_from_file_location('mac_automation_entry_test',ENTRY)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module._test_python=real_python
    return module,home,resource,app,calls


def test_stable_install_materializes_payload_and_native_runtime(installed_entry):
    entry,home,resources,app,calls=installed_entry
    assert entry.main()==0
    root=home/'Library/Application Support/AutoStation/automation-test'
    assert (root/'automations/automation-test/main.py').read_text()=='print("test")'
    assert (root/'execution-framework/VERSION').read_text()=='0.4.1'
    assert json.loads((root/'state/installed.json').read_text())['components']['wrapper-core']=='0.7.0'
    assert [c[0] for c in calls]==['install','run']


def test_reopen_preserves_updated_payload_and_runtime(installed_entry):
    entry,home,resources,app,calls=installed_entry
    entry.main()
    root=home/'Library/Application Support/AutoStation/automation-test'
    (root/'automations/automation-test/main.py').write_text('# newer payload')
    (root/'wrapper-core/wrapper_core/__init__.py').write_text('# newer wrapper')
    (root/'execution-framework/node/node').write_text('newer node')
    entry.main()
    assert (root/'automations/automation-test/main.py').read_text()=='# newer payload'
    assert (root/'wrapper-core/wrapper_core/__init__.py').read_text()=='# newer wrapper'
    assert (root/'execution-framework/node/node').read_text()=='newer node'
    assert sys.path[0]==str(root/'wrapper-core')


def test_runtime_dispatch_never_reinstalls(installed_entry,monkeypatch):
    entry,home,resources,app,calls=installed_entry
    monkeypatch.setattr(sys,'argv',['app','--module','wrapper_core.macos','automation-test'])
    dispatch=[]
    monkeypatch.setattr(entry.runpy,'run_module',lambda *a,**k:dispatch.append((a,k)))
    entry.main()
    assert dispatch[0][0]==('wrapper_core.macos',)
    assert sys.argv==['wrapper_core.macos','automation-test']
    assert calls==[]


def test_checksum_failure_prevents_lifecycle(installed_entry):
    entry,home,resources,app,calls=installed_entry
    (resources/'payload.zip').write_bytes(b'corrupted package')
    with pytest.raises(SystemExit,match='checksum'):
        entry.main()
    assert calls==[]


def test_uninstall_targets_only_its_own_runtime(installed_entry,monkeypatch):
    entry,home,resources,app,calls=installed_entry
    other=home/'Library/Application Support/AutoStation/another'
    other.mkdir(parents=True)
    (other/'keep').write_text('independent automation')
    monkeypatch.setattr(sys,'argv',['app','--uninstall'])
    entry.main()
    assert len(calls)==1 and calls[0][0:2]==('uninstall','automation-test')
    assert calls[0][2]==home/'Library/Application Support/AutoStation/automation-test'
    assert (other/'keep').is_file()


def test_reopen_preserves_operator_config_and_rotated_trust(installed_entry):
    entry,home,resources,app,calls=installed_entry
    entry.main()
    root=home/'Library/Application Support/AutoStation/automation-test'
    path=root/'config/platform.json'
    value=json.loads(path.read_text())
    value.update({'llm_endpoint':'https://private.example/llm','registry_pubkeys':['c'*64], 'ring':'dev'})
    path.write_text(json.dumps(value))
    entry.main()
    assert json.loads(path.read_text())==value


def test_safe_self_test_does_not_install_or_access_user_state(installed_entry,monkeypatch):
    entry,home,resources,app,calls=installed_entry
    monkeypatch.setattr(sys,'argv',['app','--self-test'])
    commands=[]
    monkeypatch.setattr(entry.subprocess,'run',lambda *a,**k:commands.append(a[0]))
    assert entry.main()==0
    assert calls==[]
    assert not (home/'Library').exists()
    assert commands[0][1:3]==['-e','require(process.argv[1])']


def test_install_only_omits_explicit_first_run(installed_entry,monkeypatch):
    entry,home,resources,app,calls=installed_entry
    monkeypatch.setattr(sys,'argv',['app','--install-only'])
    assert entry.main()==0
    assert [c[0] for c in calls]==['install']


def test_relocation_launch_failure_restores_previous_application(installed_entry,monkeypatch,tmp_path):
    import shutil
    entry,home,resources,destination,calls=installed_entry
    (destination/'previous-marker').write_text('previous working app')
    downloaded=tmp_path/'Downloads/automation-test.app'
    shutil.copytree(destination,downloaded)
    (downloaded/'previous-marker').unlink()
    monkeypatch.setattr(sys,'executable',str(downloaded/'Contents/MacOS/automation-test'))
    def ditto(args,**kwargs):
        assert args[0]=='/usr/bin/ditto'
        shutil.copytree(args[1],args[2])
    monkeypatch.setattr(entry.subprocess,'run',ditto)
    def broken_launch(*args,**kwargs):
        raise OSError('Launch failed')
    monkeypatch.setattr(entry.subprocess,'Popen',broken_launch)
    with pytest.raises(OSError,match='Launch failed'):
        entry.main()
    assert (destination/'previous-marker').read_text()=='previous working app'
    assert calls==[]


def test_pending_wrapper_uses_actual_swap_helper_then_restarts(installed_entry,monkeypatch):
    from wrapper_core import macos_bootstrap
    entry,home,resources,app,calls=installed_entry
    entry.main()
    root=home/'Library/Application Support/AutoStation/automation-test'
    pending=root/'wrapper-core.pending'
    (pending/'wrapper_core').mkdir(parents=True)
    (pending/'VERSION').write_text('0.8.1')
    (pending/'wrapper_core/__init__.py').write_text('# approved pending wrapper')
    import subprocess
    original_run=subprocess.run
    invoked=[]
    def real_swap_helper(command,**kwargs):
        assert command[1:]==['--module','wrapper_core','apply-pending']
        invoked.append(command)
        env={k:v for k,v in os.environ.items() if k in {'PATH','HOME','TMPDIR','TEMP','TMP','SystemRoot'}}
        env.update({'PYTHONPATH':str(WRAPPER),'AUTOMAGIX_HOME':str(root)})
        return original_run([entry._test_python,'-m','wrapper_core','apply-pending'],env=env,**kwargs)
    monkeypatch.setattr(macos_bootstrap.subprocess,'run',real_swap_helper)
    class Restart(Exception): pass
    restarted=[]
    def exec_restart(executable,argv):
        restarted.append((executable,argv))
        raise Restart()
    monkeypatch.setattr(macos_bootstrap.os,'execv',exec_restart)
    with pytest.raises(Restart):
        entry.main()
    assert invoked
    assert restarted==[(sys.executable,[sys.executable])]
    assert (root/'wrapper-core/VERSION').read_text()=='0.8.1'
    assert not pending.exists()
