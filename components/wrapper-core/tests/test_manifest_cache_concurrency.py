"""OS lock regression tests: real processes, isolated state, no network or jobs."""
import json,os,subprocess,sys,time
from pathlib import Path
import pytest
from wrapper_core import ed25519,selfheal,trust
from wrapper_core.paths import Paths
SEED=bytes(range(32));PUB=ed25519.keypair_from_seed(SEED)[1].hex()
SCRIPT=r'''
import json,sys,time
from pathlib import Path
from wrapper_core import selfheal
from wrapper_core.paths import Paths
root=Path(sys.argv[1]);n=int(sys.argv[2]);key=sys.argv[3];paths=Paths(root/'home').ensure()
raw=(root/('raw'+str(n))).read_bytes();sig=(root/('sig'+str(n))).read_bytes()
selfheal.fetch_bytes=lambda url,*a,**k:sig if url.endswith('.sig') else raw
verify=selfheal.trust.verify_manifest_doc
def verified(*a,**k):
 result=verify(*a,**k)
 if n==2:(root/'higher-verified').write_text('ready')
 return result
selfheal.trust.verify_manifest_doc=verified
check=selfheal._check_seq
def delayed(paths,verified):
 check(paths,verified)
 if n==1:
  (root/'checked').write_text('ready');deadline=time.monotonic()+10
  while not (root/'release').exists():
   if time.monotonic()>deadline:raise RuntimeError('test timeout')
   time.sleep(.005)
selfheal._check_seq=delayed
write=selfheal.atomic_write_text
def marked(path,text):
 write(path,text)
 if n==2 and path==paths.manifest_cache:(root/'committed').write_text('done')
selfheal.atomic_write_text=marked
try:
 manifest,offline=selfheal.fetch_manifest(paths,'https://registry.example/',None,cfg={'registry_pubkeys':[key]})
 result={'revision':manifest['revision'],'offline':offline}
except Exception as exc:result={'error':str(exc)}
(root/('result'+str(n))).write_text(json.dumps(result))
'''

def env():
 result={k:v for k,v in os.environ.items() if k in {'PATH','HOME','TMPDIR','TMP','TEMP','SystemRoot','SYSTEMROOT','WINDIR','USERPROFILE','LOCALAPPDATA'}}
 result['PYTHONPATH']=str(Path(__file__).resolve().parents[1]);return result

def wait(path):
 deadline=time.monotonic()+10
 while not path.exists():
  if time.monotonic()>deadline:raise AssertionError('process synchronization timed out')
  time.sleep(.005)

def test_concurrent_writers_keep_highest_coherent_cache_and_floor(tmp_path):
 for n in (1,2):
  raw=('schema_version: 1\nrevision: '+str(n)+'\nautomations: {}\n').encode()
  sig=trust.make_sig_doc(raw,SEED,f'2026-01-0{n}T00:00:00Z',seq=n)
  (tmp_path/('raw'+str(n))).write_bytes(raw);(tmp_path/('sig'+str(n))).write_text(json.dumps(sig))
 low=subprocess.Popen([sys.executable,'-c',SCRIPT,str(tmp_path),'1',PUB],env=env())
 high=None
 try:
  wait(tmp_path/'checked')
  high=subprocess.Popen([sys.executable,'-c',SCRIPT,str(tmp_path),'2',PUB],env=env())
  wait(tmp_path/'higher-verified')
  deadline=time.monotonic()+.08
  while time.monotonic()<deadline and not (tmp_path/'committed').exists():time.sleep(.005)
  (tmp_path/'release').write_text('go')
  low.wait(timeout=15);high.wait(timeout=15)
  assert json.loads((tmp_path/'result2').read_text())=={'revision':2,'offline':False}
  paths=Paths(tmp_path/'home');raw=paths.manifest_cache.read_bytes()
  verified=trust.verify_manifest_doc(raw,paths.manifest_sig_cache.read_bytes(),[PUB])
  assert verified.seq==2 and 'revision: 2' in raw.decode()
  assert json.loads(paths.manifest_seq.read_text())[verified.key_id]==2
  assert paths.manifest_signed_at.read_text().strip()=='2026-01-02T00:00:00Z'
 finally:
  (tmp_path/'release').write_text('go')
  for process in (low,high):
   if process is not None and process.poll() is None:process.kill();process.wait()

def test_busy_os_lock_is_bounded_and_fails_closed(tmp_path,monkeypatch):
 script=r'''
import sys,time
from pathlib import Path
from wrapper_core import selfheal
from wrapper_core.paths import Paths
root=Path(sys.argv[1])
with selfheal._manifest_cache_lock(Paths(root/'home').ensure()):
 (root/'locked').write_text('ready')
 while not (root/'release').exists():time.sleep(.005)
'''
 process=subprocess.Popen([sys.executable,'-c',script,str(tmp_path)],env=env())
 try:
  wait(tmp_path/'locked');monkeypatch.setattr(selfheal,'MANIFEST_LOCK_TIMEOUT',.04)
  start=time.monotonic()
  with pytest.raises(selfheal.HealError,match='busy'):selfheal._read_cached_manifest(Paths(tmp_path/'home'),[PUB])
  assert time.monotonic()-start<1
 finally:
  (tmp_path/'release').write_text('go');process.wait(timeout=10)

def test_interrupted_commit_cannot_fallback_below_persisted_floor(paths):
 raw=b'schema_version: 1\nautomations: {}\n';sig=trust.make_sig_doc(raw,SEED,'2026-01-01T00:00:00Z',seq=1)
 paths.manifest_cache.write_bytes(raw);paths.manifest_sig_cache.write_text(json.dumps(sig))
 key=trust.verify_manifest_doc(raw,sig,[PUB]).key_id;paths.manifest_seq.write_text(json.dumps({key:2}))
 with pytest.raises(selfheal.HealError,match='rollback refused'):selfheal._read_cached_manifest(paths,[PUB])


def test_network_fetch_does_not_hold_manifest_lock(paths,monkeypatch):
 raw=b'schema_version: 1\nautomations: {}\n'
 sig=json.dumps(trust.make_sig_doc(raw,SEED,'2026-01-01T00:00:00Z',seq=1)).encode()
 def fetch(url,*a,**k):
  with selfheal._manifest_cache_lock(paths):pass
  return sig if url.endswith('.sig') else raw
 monkeypatch.setattr(selfheal,'fetch_bytes',fetch)
 assert selfheal.fetch_manifest(paths,'https://registry.example/',None,cfg={'registry_pubkeys':[PUB]})[1] is False
