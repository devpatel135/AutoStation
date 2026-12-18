#!/usr/bin/env python3
"""Inert, bounded endpoint-control and Studio recovery. See docs/BACKUP_RESTORE.md."""
from __future__ import annotations
import argparse,hashlib,json,os,platform,re,shutil,sqlite3,sys,tempfile,time,uuid,zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote,urlsplit,urlunsplit
from datetime import datetime
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'components/wrapper-core'))
LIMIT=8_000_000
ID=re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,199}$')
SECRET=re.compile(r'password|passwd|secret|token|credential|authorization|cookie|api.?key',re.I)
STATES={'consumed_triggers.json','manifest.seq.json','manifest.signed_at'}
class BackupError(ValueError):pass

def need(ok,message):
    if not ok:raise BackupError(message)

def encode(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def decode(raw):
    def invalid(value):raise BackupError('Non-finite JSON is unsupported')
    return json.loads(raw,parse_constant=invalid)

def safe(path):
    path=Path(path).absolute()
    need(not any(p.is_symlink() for p in (path,*path.parents)),'Symlinks are not supported')
    return path

def read(path,limit=LIMIT):
    path=safe(path);need(path.is_file() and path.stat().st_size<=limit,'Missing or oversized input')
    data=path.read_bytes();need(len(data)<=limit,'Input exceeded limit');return data

def private(path):
    if os.name=='nt':
        from wrapper_core.secrets import restrict_to_owner
        need(restrict_to_owner(path),'Cannot restrict recovery data to owner')
    else:path.chmod(0o700 if path.is_dir() else 0o600)

def quiescent(root):
    root=safe(root);need(root.is_dir(),'Endpoint is missing')
    holds = root/'state/cancellation-holds'
    if holds.exists():
        safe(holds)
        need(not any(holds.iterdir()), 'Unresolved cancellation hold: reconcile worker/external effects before recovery')
    if (root/'state/locks').exists():
        safe(root/'state/locks')
        for path in (root/'state/locks').rglob('*'):
            safe(path);need(not path.is_file(),'Run lock exists; stop workers and resolve stale locks explicitly')
    return root

def redact(value,depth=0):
    need(depth<=20,'Business data nesting exceeds limit')
    if isinstance(value,dict):
        need(len(value)<=2000,'Business object exceeds limit')
        return {str(k):'[REDACTED]' if SECRET.search(str(k)) else redact(v,depth+1) for k,v in value.items()}
    if isinstance(value,list):
        need(len(value)<=5000,'Business list exceeds limit');return [redact(v,depth+1) for v in value]
    if isinstance(value,str):
        need(len(value.encode())<=1_000_000,'Business text exceeds limit')
        value=re.sub(r'-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----','[REDACTED]',value,flags=re.S)
        value=re.sub(r'(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*','Bearer [REDACTED]',value)
        return re.sub(r'(?i)(password|secret|token|api[_-]?key)\s*[:=]\s*[^\s,;]+',r'\1=[REDACTED]',value)
    need(value is None or type(value) in (int,float,bool),'Unsupported business value');return value

def inventory(data):
    need(isinstance(data,dict) and set(data)<= {'components','automations'},'Invalid installed inventory')
    for key in ('components','automations'):
        entries=data.get(key,{})
        need(isinstance(entries,dict) and len(entries)<=1000,'Invalid installed inventory')
        need(all(isinstance(k,str) and ID.fullmatch(k) and isinstance(v,str) and len(v)<=100 for k,v in entries.items()),'Invalid installed names/versions')
    return data

def state_valid(state):
    need(isinstance(state,dict) and set(state)<=STATES,'Unsupported state fields')
    for key,value in state.items():
        if key=='consumed_triggers.json':need(isinstance(value,list) and len(value)<=10000 and all(isinstance(v,str) and ID.fullmatch(v) for v in value),'Invalid consumed trigger IDs')
        elif key=='manifest.seq.json':need(isinstance(value,dict) and len(value)<=1000 and all(isinstance(k,str) and ID.fullmatch(k) and type(v)is int and v>=0 for k,v in value.items()),'Invalid replay high-water marks')
        else:
            need(isinstance(value,str) and len(value)<=100,'Invalid signature timestamp')
            timestamp(value)
    return state

def timestamp(value):
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        need(result.tzinfo is not None,'Signature timestamp must include a timezone')
        return result
    except ValueError:
        raise BackupError('Invalid signature timestamp') from None


def timestamp(value):
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        need(result.tzinfo is not None,'Signature timestamp must include a timezone')
        return result
    except ValueError:raise BackupError('Invalid signature timestamp') from None


def config_valid(config):
    need(isinstance(config,dict),'Invalid configuration')
    output={}
    for key in ('ring','registry_url','registry_pubkeys','llm_endpoint','llm_model','log_transport'):
        if key not in config:continue
        value=config[key]
        if key=='registry_pubkeys':need(isinstance(value,list) and len(value)<=20 and all(isinstance(v,str) and re.fullmatch('[a-fA-F0-9]{64}',v) for v in value),'Invalid public keys')
        else:
            need(isinstance(value,str) and len(value)<=2000,'Invalid connection metadata')
            if key in ('registry_url','llm_endpoint'):
                p=urlsplit(value);value=urlunsplit((p.scheme,p.hostname or '',p.path,'','')) if p.scheme in ('https','http') else ''
        output[key]=value
    need(output.get('ring','dev') in ('dev','pilot','broad'),'Invalid deployment ring')
    return output

def endpoint_state(root):
    root=quiescent(root)
    config=config_valid(decode(read(root/'config/platform.json'))) if (root/'config/platform.json').exists() else {}
    versions=inventory(decode(read(root/'state/installed.json'))) if (root/'state/installed.json').exists() else {'components':{},'automations':{}}
    state={}
    for key in STATES:
        if (root/'state'/key).exists():
            raw=read(root/'state'/key);state[key]=raw.decode().strip() if key=='manifest.signed_at' else decode(raw)
    references=[]
    if (root/'secrets').exists():
        safe(root/'secrets')
        for item in (root/'secrets').iterdir():
            safe(item)
            if item.is_file() and re.fullmatch(r'[A-Za-z0-9_.-]{1,150}',item.name):references.append({'name':item.name,'value_exported':False,'re_enrollment_required':True})
    quiescent(root)
    return {'config':config,'installed_inventory':versions,'state':state_valid(state),'credential_references':references}

def studio_state(path):
    path=safe(path);need(path.is_file() and path.stat().st_size<=128_000_000,'Missing/oversized Studio database')
    with tempfile.TemporaryDirectory(prefix='autostation-studio-snapshot-') as folder:
        private(Path(folder));target=Path(folder)/'snapshot.db';deadline=time.monotonic()+30
        def progress(*args):need(time.monotonic()<deadline,'Studio consistent snapshot timed out')
        source=sqlite3.connect('file:'+quote(path.as_posix())+'?mode=ro',uri=True,timeout=5)
        try:
            with sqlite3.connect(target) as db:source.backup(db,pages=64,progress=progress,sleep=.05)
        finally:source.close()
        private(target)
        with sqlite3.connect(target) as db:
            need(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok','Studio integrity check failed')
            rows=db.execute('SELECT id,data FROM sessions LIMIT 1001').fetchall()
        need(len(rows)<=1000,'Studio supports at most 1000 sessions')
        result=[]
        for identity,raw in rows:
            need(isinstance(identity,str) and ID.fullmatch(identity) and isinstance(raw,str) and len(raw.encode())<=2_000_000,'Invalid Studio session')
            data=decode(raw);need(isinstance(data,dict),'Invalid Studio data')
            result.append({'id':identity,'data':redact({k:data.get(k,d) for k,d in (('goal',''),('steps',{}),('clarifications',[]))})})
        return result

def business_state(root):
    from wrapper_core.activities import queue,approvals
    root=quiescent(root);result={'queues':{},'approvals':[]}
    folder=root/'data/queues'
    if folder.exists():
        safe(folder);paths=list(folder.glob('*.db'));need(len(paths)<=50,'Too many local queues')
        for path in paths:
            safe(path);need(ID.fullmatch(path.stem),'Invalid queue name')
            need(path.stat().st_size<=128_000_000,'Queue database too large')
            source=sqlite3.connect('file:'+quote(path.absolute().as_posix())+'?mode=ro',uri=True,timeout=5)
            try:
                with tempfile.TemporaryDirectory(prefix='autostation-queue-snapshot-') as temporary:
                    private(Path(temporary));snapshot=Path(temporary)/'queue.db';deadline=time.monotonic()+30
                    def progress(*args):need(time.monotonic()<deadline,'Queue snapshot timed out')
                    with sqlite3.connect(snapshot) as target:source.backup(target,pages=64,progress=progress,sleep=.05)
                    private(snapshot)
                    with sqlite3.connect(snapshot) as db:
                        db.row_factory=sqlite3.Row
                        objects=db.execute("SELECT type,name FROM sqlite_master WHERE type IN ('table','view','trigger')").fetchall()
                        need(all(r['type']=='table' and r['name'] in {'items','sqlite_sequence'} for r in objects),'Unrecognized queue database objects')
                        actual=[(r[1],r[2],r[3],r[5]) for r in db.execute('PRAGMA table_info(items)')]
                        with sqlite3.connect(':memory:') as reference:
                            reference.executescript(queue._SCHEMA)
                            expected=[(r[1],r[2],r[3],r[5]) for r in reference.execute('PRAGMA table_info(items)')]
                        need(actual==expected,'Unsupported queue schema')
                        rows=[dict(r) for r in db.execute('SELECT * FROM items LIMIT 10001')]
                        need(len(rows)<=10000,'Queue row limit exceeded')
                        for row in rows:
                            for field in ('payload','output'):
                                if row[field] is not None:row[field]=json.dumps(redact(decode(row[field])),allow_nan=False)
                        result['queues'][path.stem]=rows
            finally:source.close()
    folder=root/'state/approvals'
    if folder.exists():
        safe(folder);need(not list(folder.glob('*.lock')),'An approval is being changed; stop approval tools first')
        paths=list(folder.glob('*.json'));need(len(paths)<=1000,'Approval count limit exceeded')
        for path in paths:
            data=decode(read(path,1_000_000));need(isinstance(data,dict) and isinstance(data.get('id'),str) and ID.fullmatch(data['id']),'Invalid approval identity')
            need(isinstance(data.get('fields',{}),dict) and isinstance(data.get('audit',[]),list) and isinstance(data.get('endorsements',[]),list),'Invalid approval structure')
            task=approvals._from_json(data,data['id'])
            result['approvals'].append(redact(task.__dict__))
    if folder.exists():need(not list(folder.glob('*.lock')),'An approval changed during snapshot; retry quiesced')
    quiescent(root)
    return result


def restore_business(data,stage):
    from wrapper_core.activities import queue,approvals
    need(isinstance(data,dict) and set(data)=={'queues','approvals'},'Invalid business checkpoint')
    queues=data['queues'];tasks=data['approvals']
    need(isinstance(queues,dict) and len(queues)<=50 and isinstance(tasks,list) and len(tasks)<=1000,'Business recovery limit exceeded')
    folder=stage/'recovery/business';folder.mkdir(parents=True)
    reconciliation=[]
    for name,rows in queues.items():
        need(isinstance(name,str) and ID.fullmatch(name) and '/' not in name and ':' not in name and name not in {'.','..'},'Invalid restored queue name')
        need(isinstance(rows,list) and len(rows)<=10000,'Invalid queue row list')
        target=folder/'queues'/(name+'.db');target.parent.mkdir(exist_ok=True)
        with sqlite3.connect(target) as db:
            db.executescript(queue._SCHEMA)
            for row in rows:
                need(isinstance(row,dict) and set(row)==set(queue._COLUMNS),'Unsupported queue columns')
                need(type(row['id']) is int and row['id']>0 and row['status'] in queue.STATUSES,'Invalid queue identity/status')
                need(all(v is None or type(v) in (str,int,float) for v in row.values()),'Invalid queue field type')
                for field in ('payload','output'):
                    if row[field] is not None:row[field]=json.dumps(redact(decode(row[field])),allow_nan=False)
                if row['status']=='in_progress':
                    reconciliation.append({'queue':name,'id':row['id'],'original_status':'in_progress','action':'manual external-effect reconciliation required'})
                    row['status']='needs_review';row['reason']='Recovered uncertain claim; reconcile external effects before any retry'
                db.execute('INSERT INTO items('+','.join(queue._COLUMNS)+') VALUES('+','.join('?' for _ in queue._COLUMNS)+')',[row[k] for k in queue._COLUMNS])
    (folder/'approvals').mkdir()
    for task in tasks:
        need(isinstance(task,dict) and isinstance(task.get('id'),str) and ID.fullmatch(task['id']) and '/' not in task['id'] and ':' not in task['id'] and task['id'] not in {'.','..'},'Invalid restored approval identifier')
        need(isinstance(task.get('fields',{}),dict) and isinstance(task.get('audit',[]),list) and isinstance(task.get('endorsements',[]),list),'Invalid restored approval structure')
        task=approvals._from_json(task,task['id']).__dict__
        (folder/'approvals'/(task['id']+'.json')).write_bytes(encode(redact(task)))
    (folder/'RECONCILIATION.json').write_bytes(encode({'quarantined':True,'not_loaded_by_runtime':True,'uncertain_claims':reconciliation,'approval_decisions_not_activated':True}))


def export_checkpoint(endpoint,destination,studio_db=None,include_studio_business_data=False,quiesced=False,include_business_state=False):
    need(quiesced,'Stop endpoint workers/schedules and acknowledge --quiesced')
    destination=safe(destination);need(not destination.exists(),'Destination already exists')
    need(not studio_db or include_studio_business_data,'Studio business text requires explicit --include-studio-business-data')
    payload={'endpoint.json':encode(endpoint_state(endpoint))}
    if studio_db:payload['studio.json']=encode(studio_state(studio_db))
    if include_business_state:payload['business.json']=encode(business_state(endpoint))
    need(all(len(v)<=LIMIT for v in payload.values()) and sum(map(len,payload.values()))<=4*LIMIT,'Checkpoint exceeds supported size')
    manifest={'schema_version':1,'kind':'autostation-state-checkpoint','source_os':platform.system(),
      'files':{k:{'sha256':hashlib.sha256(v).hexdigest(),'size':len(v)} for k,v in payload.items()},
      'excluded':['vault-values','DPAPI-blobs','cookies','browser-profiles','run-logs','evidence','payload-code','unselected-business-records','raw-Studio-context'],
      'requires_re_enrollment':True}
    destination.parent.mkdir(parents=True,exist_ok=True)
    stage=destination.with_name(destination.name+'.'+uuid.uuid4().hex+'.new')
    try:
        with open(stage,'xb') as raw:
            private(stage)
            with zipfile.ZipFile(raw,'w',compression=zipfile.ZIP_DEFLATED) as archive:
                for name,data in {**payload,'manifest.json':encode(manifest)}.items():archive.writestr(name,data)
            raw.flush();os.fsync(raw.fileno())
        os.link(stage,destination)  # refuses an existing destination atomically
    finally:stage.unlink(missing_ok=True)
    return manifest


def read_checkpoint(path):
    read(path,4*LIMIT)
    with zipfile.ZipFile(path) as archive:
        entries=archive.infolist();names=[i.filename for i in entries]
        need(len(entries)<=4 and len(set(names))==len(names) and set(names)<= {'manifest.json','endpoint.json','studio.json','business.json'},'Unsafe/duplicate archive members')
        need('manifest.json' in names and 'endpoint.json' in names,'Checkpoint incomplete')
        need(all(i.file_size<=LIMIT and not i.is_dir() and ((i.external_attr>>16)&0o170000)!=0o120000 for i in entries),'Unsafe archive member type/size')
        raw={};total=0
        for item in entries:
            with archive.open(item) as stream:data=stream.read(LIMIT+1)
            total+=len(data);need(len(data)<=LIMIT and total<=4*LIMIT,'Archive expansion exceeds limit');raw[item.filename]=data
    manifest=decode(raw.pop('manifest.json'))
    need(isinstance(manifest,dict) and manifest.get('schema_version')==1 and manifest.get('kind')=='autostation-state-checkpoint','Unsupported checkpoint format')
    need(isinstance(manifest.get('files'),dict) and set(manifest['files'])==set(raw),'Archive inventory mismatch')
    for name,data in raw.items():need(manifest['files'][name]=={'sha256':hashlib.sha256(data).hexdigest(),'size':len(data)},'Checkpoint digest mismatch')
    return {name:decode(data) for name,data in raw.items()}


def restore_checkpoint(archive,destination,replace=False,quiesced=False):
    need(quiesced,'Acknowledge an offline target and stopped workers with --quiesced')
    destination=safe(destination)
    need(not destination.exists() or replace,'Restore destination exists; new target or explicit --replace required')
    old={}
    if destination.exists():
        quiescent(destination)
        # Readers can survive renames on POSIX even with no WAL: never replace a Studio DB.
        need(not any(destination.rglob('*.db*')),'Existing Studio database cannot be replaced; restore to a new offline target')
        old=endpoint_state(destination)
    content=read_checkpoint(archive);endpoint=content['endpoint.json']
    need(isinstance(endpoint,dict),'Invalid endpoint checkpoint')
    versions=inventory(endpoint.get('installed_inventory'))
    state=state_valid(endpoint.get('state',{}));config=config_valid(endpoint.get('config',{}))
    if old:
        old_config=old['config'];previous_state=old['state']
        need(not old_config.get('registry_pubkeys') or old_config['registry_pubkeys']==config.get('registry_pubkeys'),'Pinned trust differs; restore new profile and rotate trust explicitly')
        need(not old_config.get('registry_url') or old_config['registry_url']==config.get('registry_url'),'Registry authority differs; restore to a new offline profile')
        state['consumed_triggers.json']=sorted(set(state.get('consumed_triggers.json',[]))|set(previous_state.get('consumed_triggers.json',[])))
        keys=set(state.get('manifest.seq.json',{}))|set(previous_state.get('manifest.seq.json',{}))
        state['manifest.seq.json']={k:max(state.get('manifest.seq.json',{}).get(k,0),previous_state.get('manifest.seq.json',{}).get(k,0)) for k in keys}
        if 'manifest.signed_at' in state or 'manifest.signed_at' in previous_state:state['manifest.signed_at']=max((v for v in (state.get('manifest.signed_at'),previous_state.get('manifest.signed_at')) if v),key=timestamp)
        state_valid(state)
    destination.parent.mkdir(parents=True,exist_ok=True)
    stage=Path(tempfile.mkdtemp(prefix=destination.name+'.restore-',dir=destination.parent));private(stage)
    previous=None
    try:
        for name in ('config','state','recovery'):(stage/name).mkdir()
        (stage/'config/platform.json').write_bytes(encode(config))
        for name,value in state.items():(stage/'state'/name).write_bytes(value.encode() if name=='manifest.signed_at' else encode(value))
        (stage/'state/installed.json').write_bytes(encode({'components':{},'automations':{}}))
        (stage/'recovery/installed-inventory.json').write_bytes(encode(versions))
        references=endpoint.get('credential_references',[])
        need(isinstance(references,list) and len(references)<=1000,'Invalid credential reference inventory')
        need(all(isinstance(r,dict) and isinstance(r.get('name'),str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,150}',r['name']) and r.get('value_exported') is False for r in references),'Invalid credential references')
        (stage/'recovery/credential-references.json').write_bytes(encode([{'name':r['name'],'value_exported':False,'re_enrollment_required':True} for r in references]))
        (stage/'recovery/re-enrollment.json').write_bytes(encode({'required':True,'native_jobs_restored':False,'packages_restored':False,'credential_values_exported':False}))
        if 'business.json' in content:restore_business(content['business.json'],stage)
        if 'studio.json' in content:
            sessions=content['studio.json'];need(isinstance(sessions,list) and len(sessions)<=1000,'Invalid Studio sessions')
            with sqlite3.connect(stage/'studio.db') as db:
                db.execute('CREATE TABLE sessions(id TEXT PRIMARY KEY,data TEXT NOT NULL)')
                for row in sessions:
                    need(isinstance(row,dict) and isinstance(row.get('id'),str) and ID.fullmatch(row['id']) and isinstance(row.get('data'),dict),'Invalid Studio session record')
                    data=redact(row['data'])
                    need(isinstance(data.get('goal'),str) and isinstance(data.get('steps'),dict) and isinstance(data.get('clarifications'),list),'Invalid Studio session structure')
                    data={k:data[k] for k in ('goal','steps','clarifications')}
                    data.update(context='',sources=['restored-checkpoint-context-requires-refresh'])
                    db.execute('INSERT INTO sessions VALUES(?,?)',(row['id'],encode(data).decode()))
        for path in stage.rglob('*'):private(path)
        if destination.exists():
            quiescent(destination)
            previous=destination.with_name(destination.name+'.previous-'+uuid.uuid4().hex)
            os.replace(destination,previous)
        reserved=False
        try:
            os.mkdir(destination,0o700)  # exclusive reservation: a raced target is never overwritten
            reserved=True
            os.replace(stage,destination)
        except BaseException:
            if reserved:destination.rmdir()  # only our still-empty reservation is removed
            if previous is not None:os.replace(previous,destination)
            raise
        return {'restored':str(destination),'previous_profile':str(previous) if previous else None,'re_enrollment_required':True,'native_jobs_restored':False}
    finally:
        if stage.exists():shutil.rmtree(stage)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    backup=sub.add_parser('backup');backup.add_argument('--endpoint',required=True,type=Path);backup.add_argument('--out',required=True,type=Path)
    backup.add_argument('--studio-db',type=Path);backup.add_argument('--include-studio-business-data',action='store_true');backup.add_argument('--quiesced',action='store_true');backup.add_argument('--include-business-state',action='store_true',help='Explicit consent for built-in queue/approval business records; restored only in quarantine')
    restore=sub.add_parser('restore');restore.add_argument('archive',type=Path);restore.add_argument('--to',required=True,type=Path);restore.add_argument('--replace',action='store_true');restore.add_argument('--quiesced',action='store_true')
    args=parser.parse_args(argv)
    try:
        result=export_checkpoint(args.endpoint,args.out,args.studio_db,args.include_studio_business_data,args.quiesced,args.include_business_state) if args.command=='backup' else restore_checkpoint(args.archive,args.to,args.replace,args.quiesced)
        print(json.dumps(result,indent=2));return 0
    except (BackupError,OSError,ValueError,RuntimeError,NotImplementedError,sqlite3.Error,zipfile.BadZipFile) as exc:
        print('Recovery operation refused: '+str(exc),file=sys.stderr);return 1

if __name__=='__main__':raise SystemExit(main())
