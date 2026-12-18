"""Real local authoring → release → runtime → inert recovery → existing Pages.

Runs in a subprocess with an isolated profile and no provider credentials. Uses the
existing demo Windows simulation; this is not native installer qualification.
"""
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[2]


def scenario(work):
    import base64,io,json,shutil,zipfile
    from unittest.mock import patch
    for path in ('tools','components/wrapper-core','components/automation-studio',
                 'components/automation-registry','components/automation-logging','components/automation-builder/scripts'):
        sys.path.insert(0,str(ROOT/path))
    from automation_studio import local_projects,project_settings
    from wrapper_core import miniyaml,selfheal
    from wrapper_core.paths import Paths
    from wrapper_core.util import write_json,read_json
    from registry import ops,checks
    from automation_logging import ingest
    import package as builder
    import build_site,state_backup
    from e2e_demo import Machine

    name,version='automation-authoring-flow','1.0.0'
    requires={'wrapper_core':'>=0.1.0,<1.0.0','execution_framework':'>=0.1.0,<1.0.0'}
    descriptor={'name':name,'version':version,'runtime':'python','entrypoint':'main.py','timeout_s':30,
                'args':[],'platforms':['windows','macos'],'requires':requires}
    source='''from pathlib import Path
import wrapper_core as wrapper
from wrapper_core.activities import project_settings
@wrapper.entrypoint
def main():
    settings=project_settings.load(Path(__file__).parent)
    wrapper.set_result(label=settings.param('label','missing-default'),
                       count=int(settings.param('count',0)),source_revision='imported')
if __name__=='__main__':
    raise SystemExit(main())
'''
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w') as archive:
        archive.writestr('automation.yaml',miniyaml.dumps(descriptor))
        archive.writestr('main.py',source)
        archive.writestr('data/example.txt','Innocuous supporting project asset.\n')
    imported=local_projects.import_zip(base64.b64encode(data.getvalue()).decode())
    edited=local_projects.edit(name,'main.py',source.replace("source_revision='imported'","source_revision='edited'"),imported['digest'])
    project=local_projects.project_dir(name)
    project_settings.persist(project,{'schema_version':1,'connections':{},'parameters':{'label':'saved-default','count':3}})
    assert edited['digest']!=imported['digest']
    exported=local_projects.export(name)
    assert exported==local_projects.export(name),'Source export must be deterministic'
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        assert local_projects.MARKER not in archive.namelist()
        assert 'autostation.settings.json' in archive.namelist()
        assert archive.read('data/example.txt').decode()=='Innocuous supporting project asset.\n'
    source_zip=work/'reviewed-source.zip';source_zip.write_bytes(exported)
    release_source=work/'release-source';selfheal.safe_extract(source_zip,release_source)
    packages=work/'packages'
    payload=builder.package('automation',name,release_source,version,packages)
    assert payload['sha256']==builder.package('automation',name,release_source,version,work/'repro')['sha256']
    registry=work/'registry';registry.mkdir();components={}
    framework=work/'framework-source'
    shutil.copytree(ROOT/'components/execution-framework',framework,ignore=shutil.ignore_patterns('node','node_modules','test','__pycache__','.git'))
    for component,src in (('wrapper-core',ROOT/'components/wrapper-core'),('execution-framework',framework)):
        current=(src/'VERSION').read_text().strip()
        artifact=builder.package('component',component,src,current,packages)
        target=registry/'artifacts'/artifact['url'];target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(packages/artifact['url'],target)
        components[component]={'rings':{r:current for r in ('dev','pilot','broad')},
          'versions':{current:{'url':'artifacts/'+artifact['url'],'sha256':artifact['sha256']}}}
    target=registry/'artifacts'/payload['url'];target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(packages/payload['url'],target)
    m={'schema_version':1,'fleet':{'paused':False,'paused_reason':''},'rings':['dev','pilot','broad'],
       'components':components,'automations':{},'compatibility':[requires]}
    ops.new_automation(m,name,owner='test-team@example.com',owner_team='Integration fixture',description='Authoring lifecycle fixture',timezone='UTC')
    ops.add_version(m,name,version,{'url':'artifacts/'+payload['url'],'sha256':payload['sha256'],'requires':requires})
    ops.promote(m,name,'pilot');ops.resume(m,name,'Run isolated integration fixture')
    entry=m['automations'][name]
    entry['schedule']['slots']=[{'id':'daily','type':'daily','time':'09:00','params':{}}]
    entry['schedule']['maintenance_windows']=[]
    mp=registry/'manifest.yaml';mp.write_text(miniyaml.dumps(m))
    validation=checks.validate_all(m);assert not validation.errors,validation.errors
    logs=work/'logs';machine=Machine('FIXTURE-VDI',work/'machines',registry,logs,'pilot')
    machine.env.update({'AUTOMAGIX_NO_REMEDIATION':'1','AUTOSTATION_LLM_KEY':'test-only-unused','AUTOMAGIX_REGISTRY_TOKEN':'test-only-unused'})
    before={k:os.environ.get(k) for k in machine.env}
    # Forbid an unrelated native-vault fallback; the fixture has no connection refs.
    with patch('wrapper_core.secrets.credman_read',side_effect=AssertionError('No host vault access in this fixture')):
        first=machine.run(name,'daily')
        assert first.exit_code==0 and first.record['status']=='success',first.record
        assert first.record['result']=={'label':'saved-default','count':3,'source_revision':'edited'}
        entry['schedule']['slots'][0]['params']={'label':'slot-override','count':7};mp.write_text(miniyaml.dumps(m))
        second=machine.run(name,'daily')
        assert second.exit_code==0 and second.record['status']=='success',second.record
        assert second.record['result']=={'label':'slot-override','count':7,'source_revision':'edited'}
    assert {k:os.environ.get(k) for k in machine.env}==before
    paths=Paths(machine.home);selfheal.consume_trigger(paths,'fixture-trigger-consumed')
    write_json(paths.platform_json,{'ring':'pilot','registry_url':'https://example.invalid/registry/','registry_pubkeys':[],'log_transport':'dir'})
    checkpoint=work/'control-checkpoint.zip'
    state_backup.export_checkpoint(machine.home,checkpoint,quiesced=True)
    restored=work/'restored-control';recovery=state_backup.restore_checkpoint(checkpoint,restored,quiesced=True)
    assert recovery['native_jobs_restored'] is False
    assert 'fixture-trigger-consumed' in read_json(restored/'state/consumed_triggers.json')
    assert read_json(restored/'state/installed.json')=={'components':{},'automations':{}}
    assert read_json(restored/'recovery/installed-inventory.json')['automations'][name]==version
    assert not (restored/'automations').exists()
    live=work/'live';result=ingest.ingest_dir(logs,live/'archive')
    assert not result['errors'] and result['archived']>=2,result
    site=work/'site';built=build_site.build(site,registry=registry,live_data=live,local_preview=True)
    fleet=json.loads((site/'views/fleet.json').read_text())[''];shell=(site/'index.html').read_text()
    assert all('data-tab="'+tab+'"' in shell for tab in ('home','install','fleet','docs'))
    assert name in fleet and 'studio-authoring' in fleet
    detail=(site/'jobs/runs-detail.json').read_text()
    assert 'saved-default' in detail and 'slot-override' in detail
    print(json.dumps({'status':'passed','release_sha256':payload['sha256'],
        'runtime_results':[first.record['result'],second.record['result']],'restored_native_jobs':False,'site_mode':built['mode']}))


def test_local_authoring_release_execution_recovery_and_pages_stay_connected(tmp_path):
    home=tmp_path/'home';home.mkdir()
    env={k:v for k,v in os.environ.items() if k in {'PATH','SystemRoot','SYSTEMROOT','WINDIR','TEMP','TMP','TMPDIR','LANG','LC_ALL','USERNAME','USER'}}
    env.update(HOME=str(home),USERPROFILE=str(home),PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    result=subprocess.run([sys.executable,str(Path(__file__).resolve()),str(tmp_path.resolve())],cwd=ROOT,
                          env=env,capture_output=True,text=True,timeout=120)
    assert result.returncode==0,result.stdout[-12000:]+result.stderr[-12000:]
    assert '"status": "passed"' in result.stdout


if __name__=='__main__':scenario(Path(sys.argv[1]))
