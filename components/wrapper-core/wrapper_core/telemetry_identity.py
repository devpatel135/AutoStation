"""Opt-in per-profile device telemetry signatures over existing Git/dir transports.

The reviewed registry enrolls public keys. A native-vault private seed is generated
only by explicit enrollment, never by an installer or an ordinary telemetry send.
Device authentication establishes origin/scope, not truth of claimed business effects.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,os,re,sys,uuid
from datetime import datetime,timedelta,timezone
from pathlib import Path
from . import ed25519,secrets
from .paths import Paths
from .util import hostname,iso,parse_iso,atomic_write_text
DOMAIN=b'AUTOSTATION-DEVICE-TELEMETRY-v1\n'
NAME=re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$')
DEVICE=re.compile(r'^[a-z0-9][a-z0-9-]{1,62}$')
HOST=re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
HEX64=re.compile(r'^[0-9a-f]{64}$')
ID=re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$')
INTERNAL={'_telemetry','_trust','_path','_authenticated','telemetry_trust'}
class IdentityError(ValueError):pass

def need(ok,message):
    if not ok:raise IdentityError(message)

def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')

def payload_document(record):
    result=copy.deepcopy({k:v for k,v in record.items() if k not in INTERNAL})
    for key in ('started_at','ended_at','ts','expected_finish_at'):
        if isinstance(result.get(key),str):result[key]=iso(parse_iso(result[key]))
    for event in result.get('events') or []:
        if isinstance(event,dict) and isinstance(event.get('ts'),str):event['ts']=iso(parse_iso(event['ts']))
    return result

def message(record,context):
    return DOMAIN+canonical({'context':context,'payload':payload_document(record)})

def device_path(paths):return paths.config/'telemetry-device.json'
def key_id(public):return hashlib.sha256(bytes.fromhex(public)).hexdigest()[:16]

def validate_enrollment(device_id,entry):
    need(isinstance(device_id,str) and DEVICE.fullmatch(device_id),'Invalid telemetry device identifier')
    need(isinstance(entry,dict) and set(entry)=={'public_key','status','host','automations','rings'},'Invalid reviewed device enrollment fields')
    need(isinstance(entry['public_key'],str) and HEX64.fullmatch(entry['public_key']),'Invalid device public key')
    need(entry['status'] in ('active','revoked'),'Invalid device enrollment status')
    need(isinstance(entry['host'],str) and HOST.fullmatch(entry['host']),'Invalid enrolled host')
    need(isinstance(entry['automations'],list) and 1<=len(entry['automations'])<=200 and all(isinstance(n,str) and NAME.fullmatch(n) for n in entry['automations']),'Invalid enrolled automation scope')
    need(isinstance(entry['rings'],list) and 1<=len(entry['rings'])<=3 and all(isinstance(r,str) and r in {'dev','pilot','broad'} for r in entry['rings']),'Invalid enrolled ring scope')
    return entry

def _device_target(paths,device):
    # The Mac credential adapter namespaces by the current runtime home. Refuse a
    # mismatched programmatic caller rather than writing a key to the wrong profile.
    if sys.platform=='darwin':need(paths.root.resolve()==Paths().root.resolve(),'Set AUTOMAGIX_HOME to the enrollment profile before using its native key')
    return 'AUTOMAGIX/telemetry/'+device


def enroll(paths,device_id,automations,rings):
    need(not secrets._allow_insecure(),'Device signing requires a native credential store, never insecure development secrets')
    need(sys.platform in ('win32','darwin'),'Device private keys require supported native credential storage')
    path=device_path(paths);need(not path.exists(),'Device identity exists; revoke it before explicit re-enrollment')
    seed=os.urandom(32);public=ed25519.keypair_from_seed(seed)[1].hex()
    entry=validate_enrollment(device_id,{'public_key':public,'status':'active','host':'sha256-'+hashlib.sha256(hostname().encode()).hexdigest(),'automations':automations,'rings':rings})
    target=_device_target(paths,device_id)
    need(secrets.credman_read(target) is None,'Native device key exists; refuse accidental replacement')
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        secrets.credman_write(target,seed.hex())
        atomic_write_text(path,json.dumps({'device_id':device_id,'public_key':public,'key_id':key_id(public)},sort_keys=True))
        if not secrets.restrict_to_owner(path):raise IdentityError('Cannot restrict device identity metadata')
    except BaseException:
        # Metadata has no seed. Keep it when native cleanup is denied so the key's
        # target remains discoverable for operator revocation and local cleanup.
        try:secrets.credman_delete(target)
        except Exception:pass
        raise
    return {'device_id':device_id,'enrollment':entry,'review_required':True,'private_key_exported':False}

def forget_local(paths,device_id):
    path=device_path(paths)
    need(path.is_file(),'No local device enrollment metadata')
    metadata=json.loads(path.read_text(encoding='utf-8'))
    need(isinstance(device_id,str) and DEVICE.fullmatch(device_id) and metadata.get('device_id')==device_id,'Device identity differs from local metadata')
    target=_device_target(paths,device_id)
    removed=secrets.credman_delete(target)
    need(removed or secrets.credman_read(target) is None,'Native device key deletion was not confirmed; metadata retained')
    path.unlink()
    return {'local_identity_removed':device_id,'registry_revocation_still_required':True}


def sign_record(record,paths,kind,name,artifact_id,ring):
    result={k:v for k,v in record.items() if k not in INTERNAL}
    path=device_path(paths)
    if not path.exists():return result  # legacy uploads stay explicitly advisory
    need(not secrets._allow_insecure(),'Configured device signing refuses insecure secret mode')
    metadata=json.loads(path.read_text(encoding='utf-8'))
    device=metadata['device_id'];public=metadata['public_key']
    need(isinstance(device,str) and DEVICE.fullmatch(device) and isinstance(public,str) and HEX64.fullmatch(public),'Invalid local device identity metadata')
    raw=secrets.credman_read(_device_target(paths,device))
    need(isinstance(raw,str) and HEX64.fullmatch(raw),'Native device signing key missing; re-enroll locally')
    seed=bytes.fromhex(raw)
    need(ed25519.keypair_from_seed(seed)[1].hex()==public,'Native device key differs from enrolled metadata')
    result.setdefault('ring',ring)
    context={'schema_version':1,'device_id':device,'key_id':key_id(public),'kind':kind,'name':name,'artifact_id':artifact_id,
             'ring':ring,'host':result.get('host'),'automation':result.get('automation'),'nonce':uuid.uuid4().hex,'issued_at':iso()}
    result['_telemetry']={'context':context,'signature':ed25519.sign(seed,message(result,context)).hex()}
    return result

def verify_record(record,manifest,kind=None,name=None,artifact_id=None,ring=None,now=None):
    need(isinstance(record,dict),'Telemetry record must be an object')
    envelope=record.get('_telemetry');need(isinstance(envelope,dict) and set(envelope)=={'context','signature'},'No valid device envelope')
    context=envelope['context'];need(isinstance(context,dict) and set(context)=={'schema_version','device_id','key_id','kind','name','artifact_id','ring','host','automation','nonce','issued_at'},'Invalid device envelope context')
    need(type(context['schema_version'])is int and context['schema_version']==1,'Unknown device envelope version')
    devices=(manifest.get('telemetry') or {}).get('devices') or {}
    need(isinstance(devices,dict) and isinstance(context['device_id'],str),'Missing reviewed device enrollment')
    entry=validate_enrollment(context['device_id'],devices.get(context['device_id']))
    need(entry['status']=='active','Device identity revoked')
    need(context['key_id']==key_id(entry['public_key']),'Device key is not the current enrolled key')
    need(isinstance(record.get('host'),str) and context['host']==record['host'],'Device host binding mismatch')
    binding='sha256-'+hashlib.sha256(record['host'].encode()).hexdigest() if entry['host'].startswith('sha256-') else record['host']
    need(binding==entry['host'],'Device host enrollment binding mismatch')
    need(context['ring']==record.get('ring') and context['ring'] in entry['rings'],'Device ring binding mismatch')
    need(context['automation']==record.get('automation'),'Device automation binding mismatch')
    need(record.get('automation') is None or record['automation'] in entry['automations'],'Device automation is outside enrollment scope')
    need(context['kind']==record.get('kind') and context['kind'] in ('run','heartbeat','lifecycle','evidence'),'Device kind binding mismatch')
    need(isinstance(context['name'],str) and NAME.fullmatch(context['name']) and isinstance(context['artifact_id'],str) and ID.fullmatch(context['artifact_id']),'Invalid artifact identity')
    if context['kind']=='run':need(context['name']==record.get('automation') and context['artifact_id']==record.get('run_id'),'Run identity binding mismatch')
    if context['kind']=='evidence':need(context['name']==record.get('automation') and context['artifact_id']==record.get('run_id'),'Evidence identity binding mismatch')
    if context['kind']=='heartbeat':need(context['name']==record.get('host'),'Heartbeat host identity mismatch')
    if context['kind']=='lifecycle':need(context['name']==(record.get('automation') or record.get('host')),'Lifecycle identity mismatch')
    for expected,actual in ((kind,context['kind']),(name,context['name']),(artifact_id,context['artifact_id']),(ring,context['ring'])):
        if expected is not None:need(expected==actual,'Transport path and signed identity differ')
    need(isinstance(context['nonce'],str) and re.fullmatch('[0-9a-f]{32}',context['nonce']),'Invalid telemetry nonce')
    need(isinstance(context['issued_at'],str),'Invalid signature timestamp')
    stamp=parse_iso(context['issued_at']);now=now or datetime.now(timezone.utc)
    need(now-timedelta(days=90)<=stamp<=now+timedelta(minutes=5),'Telemetry signature timestamp outside supported window')
    signature=envelope['signature'];need(isinstance(signature,str) and re.fullmatch('[0-9a-f]{128}',signature),'Invalid telemetry signature')
    need(ed25519.verify(bytes.fromhex(entry['public_key']),message(record,context),bytes.fromhex(signature)),'Device telemetry signature invalid')
    return {'status':'authenticated','device_id':context['device_id'],'key_id':context['key_id'],'nonce':context['nonce'],
            'artifact_id':context['artifact_id'],'host':context['host'],'issued_at':context['issued_at']}

def verify_run(record,manifest):
    try:return record.get('kind')=='run' and bool(verify_record(record,manifest,kind='run'))
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError,UnicodeError):return False


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home',type=Path)
    parser.add_argument('--device-id',required=True)
    parser.add_argument('--automation',action='append')
    parser.add_argument('--ring',action='append',choices=['dev','pilot','broad'])
    parser.add_argument('--forget-local',action='store_true',help='Delete only this local private key; reviewed registry revocation is still required')
    args=parser.parse_args(argv)
    if args.home is not None:os.environ['AUTOMAGIX_HOME']=str(args.home.expanduser().resolve())
    try:
        result=forget_local(Paths(args.home),args.device_id) if args.forget_local else enroll(Paths(args.home),args.device_id,args.automation,args.ring)
        print(json.dumps(result,indent=2));return 0
    except (ValueError,OSError,RuntimeError) as exc:
        print('Device enrollment refused: '+str(exc),file=sys.stderr);return 1

if __name__=='__main__':raise SystemExit(main())
