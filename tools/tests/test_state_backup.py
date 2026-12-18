"""Recovery checkpoints preserve control state without exporting native credentials."""
import importlib.util,json,os,sqlite3,sys,zipfile
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[2]
SPEC=importlib.util.spec_from_file_location('state_backup',ROOT/'tools/state_backup.py')
backup=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(backup)
SYNTHETIC_SCHEME='https://'

@pytest.fixture
def populated(tmp_path):
    root=tmp_path/'endpoint'
    for folder in ('config','state','secrets','browser-profile','runs'):(root/folder).mkdir(parents=True)
    (root/'config/platform.json').write_text(json.dumps({'ring':'pilot','registry_url':(SYNTHETIC_SCHEME+'user'+':'+'URLPASSWORD'+'@example.com/registry?token=URLTOKEN'),'registry_pubkeys':['a'*64],'logging_token':'CONFIGTOKEN','llm_model':'model'}))
    (root/'state/installed.json').write_text(json.dumps({'components':{'wrapper-core':'0.8.0'},'automations':{'automation-example':'1.2.3'}}))
    (root/'state/consumed_triggers.json').write_text('["t-done"]')
    (root/'state/manifest.seq.json').write_text('{"key-a": 7}')
    (root/'state/manifest.signed_at').write_text('2026-12-18T10:00:00Z')
    (root/'secrets/logging_token.dpapi').write_bytes(b'RAW-DPAPI-CREDENTIAL')
    (root/'browser-profile/Cookies').write_text('RAW-BROWSER-COOKIES')
    (root/'runs/raw.log').write_text('BUSINESS-LOG-NOT-EXPORTED')
    db=tmp_path/'studio.db'
    with sqlite3.connect(db) as connection:
        connection.execute('CREATE TABLE sessions(id TEXT PRIMARY KEY,data TEXT NOT NULL)')
        connection.execute('CREATE TABLE unrelated_secrets(secret TEXT)')
        connection.execute('INSERT INTO unrelated_secrets VALUES(?)',('UNRELATED-SECRET',))
        value={'goal':'Invoice process','steps':{'goal_refinement':{'purpose':'Process invoices','password':'DESIGNPASSWORD'}},'clarifications':['token=DESIGNTOKEN'],'context':'RAW-CONTEXT-SECRET','sources':['registry']}
        connection.execute('INSERT INTO sessions VALUES(?,?)',('session-1',json.dumps(value)))
    return root,db


def export(populated,tmp_path,**kwargs):
    root,db=populated
    path=tmp_path/'checkpoint.zip'
    backup.export_checkpoint(root,path,db,include_studio_business_data=True,quiesced=True,**kwargs)
    return path


def test_populated_roundtrip_preserves_design_and_replay_state_without_credentials(populated,tmp_path):
    archive=export(populated,tmp_path)
    with zipfile.ZipFile(archive) as z:
        contents=b'\n'.join(z.read(n) for n in z.namelist())
    for forbidden in (b'RAW-DPAPI',b'RAW-BROWSER',b'CONFIGTOKEN',b'URLPASSWORD',b'URLTOKEN',b'UNRELATED-SECRET',b'RAW-CONTEXT',b'DESIGNPASSWORD',b'DESIGNTOKEN',b'BUSINESS-LOG'):
        assert forbidden not in contents
    destination=tmp_path/'recovered'
    result=backup.restore_checkpoint(archive,destination,quiesced=True)
    assert result['re_enrollment_required'] and not result['native_jobs_restored']
    assert json.loads((destination/'state/manifest.seq.json').read_text())=={'key-a':7}
    assert json.loads((destination/'state/consumed_triggers.json').read_text())==['t-done']
    assert json.loads((destination/'recovery/installed-inventory.json').read_text())['automations']=={'automation-example':'1.2.3'}
    assert json.loads((destination/'state/installed.json').read_text())=={'components':{},'automations':{}}
    with sqlite3.connect(destination/'studio.db') as db:
        saved=json.loads(db.execute('SELECT data FROM sessions WHERE id=?',('session-1',)).fetchone()[0])
    assert saved['goal']=='Invoice process' and saved['steps']['goal_refinement']['purpose']=='Process invoices'
    assert saved['context']=='' and saved['steps']['goal_refinement']['password']=='[REDACTED]'
    if os.name!='nt':assert archive.stat().st_mode&0o077==0


def test_studio_online_snapshot_supports_open_committed_wal_database(populated,tmp_path):
    _,path=populated
    with sqlite3.connect(path) as live:
        live.execute('PRAGMA journal_mode=WAL')
        live.execute('INSERT INTO sessions VALUES(?,?)',('session-2',json.dumps({'goal':'Committed WAL session','steps':{},'clarifications':[]})))
        live.commit()
        assert len(backup.studio_state(path))==2


def test_business_consent_and_quiescence_required(populated,tmp_path):
    root,db=populated
    with pytest.raises(backup.BackupError,match='quiesced'):backup.export_checkpoint(root,tmp_path/'no.zip')
    with pytest.raises(backup.BackupError,match='business'):backup.export_checkpoint(root,tmp_path/'no.zip',db,quiesced=True)
    (root/'state/locks').mkdir();(root/'state/locks/automation.lock').write_text('123 1')
    with pytest.raises(backup.BackupError,match='Run lock'):backup.export_checkpoint(root,tmp_path/'no.zip',quiesced=True)
    assert not (tmp_path/'no.zip').exists()


def test_existing_destinations_and_studio_databases_are_not_overwritten(populated,tmp_path):
    archive=export(populated,tmp_path)
    with pytest.raises(backup.BackupError,match='already exists'):backup.export_checkpoint(populated[0],archive,quiesced=True)
    target=tmp_path/'existing';target.mkdir();(target/'studio.db').write_text('in-use database')
    with pytest.raises(backup.BackupError,match='destination exists'):backup.restore_checkpoint(archive,target,quiesced=True)
    with pytest.raises(backup.BackupError,match='Studio database'):backup.restore_checkpoint(archive,target,replace=True,quiesced=True)
    assert (target/'studio.db').read_text()=='in-use database'


def test_replacement_preserves_higher_replay_floor_and_consumption(populated,tmp_path):
    root,_=populated
    archive=tmp_path/'state.zip';backup.export_checkpoint(root,archive,quiesced=True)
    target=tmp_path/'target';(target/'state').mkdir(parents=True)
    (target/'state/manifest.seq.json').write_text('{"key-a":99,"new-key":4}')
    (target/'state/manifest.signed_at').write_text('2027-01-01T00:00:00Z')
    (target/'state/consumed_triggers.json').write_text('["t-new"]')
    result=backup.restore_checkpoint(archive,target,replace=True,quiesced=True)
    assert json.loads((target/'state/manifest.seq.json').read_text())=={'key-a':99,'new-key':4}
    assert (target/'state/manifest.signed_at').read_text()=='2027-01-01T00:00:00Z'
    assert json.loads((target/'state/consumed_triggers.json').read_text())==['t-done','t-new']
    assert Path(result['previous_profile']).is_dir()


def test_atomic_replace_failure_rolls_back_existing_target(populated,tmp_path,monkeypatch):
    archive=tmp_path/'state.zip';backup.export_checkpoint(populated[0],archive,quiesced=True)
    target=tmp_path/'target';target.mkdir();(target/'sentinel').write_text('original profile')
    original=backup.os.replace
    def fail(source,destination):
        if Path(source).name.startswith('target.restore-') and Path(destination)==target:raise OSError('induced promote failure')
        return original(source,destination)
    monkeypatch.setattr(backup.os,'replace',fail)
    with pytest.raises(OSError,match='induced'):backup.restore_checkpoint(archive,target,replace=True,quiesced=True)
    assert (target/'sentinel').read_text()=='original profile'
    assert not list(tmp_path.glob('target.restore-*'))


@pytest.mark.parametrize('member',['../escape','/absolute','C:/drive','secrets/key.pem'])
def test_unsafe_archive_members_refused_before_target_creation(tmp_path,member):
    path=tmp_path/'bad.zip'
    with zipfile.ZipFile(path,'w') as z:z.writestr(member,b'unsafe')
    with pytest.raises(backup.BackupError):backup.restore_checkpoint(path,tmp_path/'target',quiesced=True)
    assert not (tmp_path/'target').exists()


def test_corrupt_payload_digest_and_symlinks_fail_closed(populated,tmp_path):
    archive=export(populated,tmp_path)
    changed=tmp_path/'changed.zip'
    with zipfile.ZipFile(archive) as source,zipfile.ZipFile(changed,'w') as out:
        for name in source.namelist():out.writestr(name,b'{}' if name=='endpoint.json' else source.read(name))
    with pytest.raises(backup.BackupError,match='digest'):backup.restore_checkpoint(changed,tmp_path/'target',quiesced=True)
    if os.name!='nt':
        link=tmp_path/'link';link.symlink_to(populated[0],target_is_directory=True)
        with pytest.raises(backup.BackupError,match='Symlink'):backup.export_checkpoint(link,tmp_path/'link.zip',quiesced=True)


def test_native_reference_names_preserved_without_marker_values(populated,tmp_path):
    archive=export(populated,tmp_path)
    destination=tmp_path/'recovered'
    backup.restore_checkpoint(archive,destination,quiesced=True)
    refs=json.loads((destination/'recovery/credential-references.json').read_text())
    assert refs==[{'name':'logging_token.dpapi','value_exported':False,'re_enrollment_required':True}]


def test_timestamp_merge_uses_instants_not_lexical_offsets(populated,tmp_path):
    root,_=populated
    (root/'state/manifest.signed_at').write_text('2026-12-18T23:00:00+10:00')
    archive=tmp_path/'state.zip';backup.export_checkpoint(root,archive,quiesced=True)
    target=tmp_path/'target';(target/'state').mkdir(parents=True)
    (target/'state/manifest.signed_at').write_text('2026-12-18T14:00:00Z')
    backup.restore_checkpoint(archive,target,replace=True,quiesced=True)
    assert (target/'state/manifest.signed_at').read_text()=='2026-12-18T14:00:00Z'


def test_raced_restore_target_is_not_overwritten(populated,tmp_path,monkeypatch):
    archive=tmp_path/'state.zip';backup.export_checkpoint(populated[0],archive,quiesced=True)
    target=tmp_path/'target'
    mkdir=backup.os.mkdir
    def race(path,*args,**kwargs):
        if Path(path)==target and not target.exists():
            mkdir(path)
            (target/'other-process').write_text('must survive')
        return mkdir(path,*args,**kwargs)
    monkeypatch.setattr(backup.os,'mkdir',race)
    with pytest.raises(FileExistsError):backup.restore_checkpoint(archive,target,quiesced=True)
    assert (target/'other-process').read_text()=='must survive'


def test_populated_queue_and_approval_restore_are_quarantined(populated,tmp_path,monkeypatch):
    from wrapper_core.activities import queue,approvals
    from wrapper_core.paths import Paths
    root,_=populated
    monkeypatch.setenv('AUTOMAGIX_HOME',str(root))
    folder=root/'data/queues';folder.mkdir(parents=True)
    work=queue.open('invoices',path=folder/'invoices.db')
    work.add('INV-001',{'amount':125,'password':'QUEUE-CREDENTIAL'})
    claimed=work.next('old-worker')
    assert claimed.status=='in_progress'
    work.add('INV-002',{'amount':250})
    task=approvals.create('Approve invoice','Review the business record',{'invoice':'INV-001'},automation='automation-example',notify=False,paths=Paths(root))
    path=tmp_path/'business.zip'
    backup.export_checkpoint(root,path,quiesced=True,include_business_state=True)
    destination=tmp_path/'recovered-business'
    backup.restore_checkpoint(path,destination,quiesced=True)
    assert not (destination/'data/queues').exists()
    assert not (destination/'state/approvals').exists()
    quarantine=destination/'recovery/business'
    restored=queue.open('invoices',path=quarantine/'queues/invoices.db')
    rows=restored.items()
    by_reference={row.reference:row for row in rows}
    assert by_reference['INV-001'].status=='needs_review'
    assert by_reference['INV-001'].payload['amount']==125
    assert by_reference['INV-001'].payload['password']=='[REDACTED]'
    assert by_reference['INV-002'].status=='new'
    # Restart opens the quarantined DB without turning an uncertain claim into work.
    reopened=queue.open('invoices',path=quarantine/'queues/invoices.db')
    assert reopened.next('new-worker').reference=='INV-002'
    assert reopened.next('new-worker') is None
    record=json.loads((quarantine/'approvals'/(task.id+'.json')).read_text())
    assert record['title']=='Approve invoice' and record['status']=='pending'
    reconciliation=json.loads((quarantine/'RECONCILIATION.json').read_text())
    assert reconciliation['quarantined'] and reconciliation['approval_decisions_not_activated']
    assert reconciliation['uncertain_claims'][0]['id']==claimed.id


def test_business_state_is_opt_in_and_rejects_unrelated_databases(populated,tmp_path):
    root,_=populated
    queues=root/'data/queues';queues.mkdir(parents=True)
    with sqlite3.connect(queues/'private.db') as db:db.execute('CREATE TABLE private_credentials(secret TEXT)')
    plain=tmp_path/'without-business.zip';backup.export_checkpoint(root,plain,quiesced=True)
    assert 'business.json' not in backup.read_checkpoint(plain)
    with pytest.raises(backup.BackupError,match='Unrecognized queue'):
        backup.export_checkpoint(root,tmp_path/'unsafe.zip',quiesced=True,include_business_state=True)
    assert not (tmp_path/'unsafe.zip').exists()


def test_approval_lock_refuses_business_snapshot(populated,tmp_path):
    root,_=populated
    directory=root/'state/approvals';directory.mkdir()
    (directory/'task.lock').write_text('active approval update')
    with pytest.raises(backup.BackupError,match='approval'):
        backup.export_checkpoint(root,tmp_path/'locked.zip',quiesced=True,include_business_state=True)


def test_unresolved_cancellation_cannot_be_dropped_by_checkpoint(populated, tmp_path):
    root = populated[0] if isinstance(populated, tuple) else populated
    holds = root / 'state/cancellation-holds'
    holds.mkdir()
    (holds / 'automation-example.json').write_text('{}')
    with pytest.raises(backup.BackupError, match='cancellation hold'):
        backup.export_checkpoint(root, tmp_path / 'blocked.zip', quiesced=True)
