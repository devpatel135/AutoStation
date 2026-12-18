"""Current-user GitHub log access and local-only existing Pages/Studio preview."""
from __future__ import annotations
import argparse,contextlib,json,os,re,shutil,subprocess,sys,tempfile,threading,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'components/wrapper-core'),str(ROOT/'components/automation-logging')]
MAX_ZIP,MAX_EXPANDED,MAX_RECORD,MAX_FILES=50_000_000,128_000_000,1_048_576,10000
REPO=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\Z')
NAME=re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z')
class PrivateFleetError(ValueError): pass


def private_root():
    root=Path.home()/'.autostation/private-fleet'
    if any(p.is_symlink() for p in (root,root.parent)): raise PrivateFleetError('Private profile cannot use symlinks')
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    if os.name!='nt': root.chmod(0o700)
    else:
        from wrapper_core.secrets import restrict_to_owner
        if not restrict_to_owner(root): raise PrivateFleetError('Cannot restrict private profile to owner')
    return root


def download(repository,destination):
    if not REPO.fullmatch(repository): raise PrivateFleetError('Use owner/repository')
    executable=shutil.which('gh')
    if not executable: raise PrivateFleetError('Install approved GitHub CLI and sign in first')
    process=subprocess.Popen([executable,'api','repos/'+repository+'/zipball/ingest'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    timer=threading.Timer(120,process.kill);timer.daemon=True;timer.start()
    try:
        size=0
        with open(destination,'xb') as output:
            if os.name!='nt': os.chmod(destination,0o600)
            while True:
                block=process.stdout.read(65536)
                if not block: break
                size+=len(block)
                if size>MAX_ZIP: raise PrivateFleetError('Log snapshot exceeds 50MB; archive old input first')
                output.write(block)
        if process.wait(timeout=10)!=0: raise PrivateFleetError('Current account could not read private ingest branch')
    finally:
        timer.cancel()
        if process.poll() is None: process.kill();process.wait(timeout=10)
        if process.stdout: process.stdout.close()


def extract_snapshot(archive,destination):
    destination=Path(destination);destination.mkdir(mode=0o700)
    seen,total,count=set(),0,0
    with zipfile.ZipFile(archive) as source:
        entries=source.infolist()
        if len(entries)>MAX_FILES: raise PrivateFleetError('Too many snapshot entries')
        for member in entries:
            parts=member.filename.rstrip('/').split('/')
            if any(p in ('','.','..') for p in parts) or any(c in member.filename for c in ('\\',':','\0')) or (member.external_attr>>16)&0o170000==0o120000: raise PrivateFleetError('Unsafe snapshot path')
            relative=parts[1:]
            if member.is_dir() or len(relative)!=5 or relative[0]!='ingest' or not relative[-1].endswith('.json'): continue
            _,ring,kind,name,filename=relative
            if ring not in ('dev','pilot','broad') or kind not in ('run','heartbeat','lifecycle','evidence') or not NAME.fullmatch(name) or not NAME.fullmatch(filename[:-5]): raise PrivateFleetError('Invalid artifact path')
            key='/'.join(relative)
            if key.casefold() in seen or member.file_size>MAX_RECORD: raise PrivateFleetError('Duplicate/oversized artifact')
            seen.add(key.casefold());total+=member.file_size;count+=1
            if total>MAX_EXPANDED: raise PrivateFleetError('Snapshot expansion limit')
            data=source.read(member)
            if len(data)!=member.file_size: raise PrivateFleetError('Snapshot size mismatch')
            target=destination.joinpath(*relative);target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('xb') as output: output.write(data)
            if os.name!='nt': target.chmod(0o600)
    return count


def _sync(repository,manifest,fetch=download):
    if not isinstance(repository,str) or not REPO.fullmatch(repository): raise PrivateFleetError('Invalid logs repository')
    root=private_root()
    from wrapper_core import manifest as manifests
    reviewed=manifests.load(manifest)
    with tempfile.TemporaryDirectory(prefix='.sync-',dir=root) as temporary:
        stage=Path(temporary);snapshot=stage/'logs.zip';fetch(repository,snapshot)
        if snapshot.is_symlink() or not snapshot.is_file() or snapshot.stat().st_size>MAX_ZIP: raise PrivateFleetError('Invalid snapshot')
        extract_snapshot(snapshot,stage/'raw')
        from automation_logging import ingest
        result=ingest.ingest_dir(stage/'raw',stage/'archive',manifest=reviewed,replay_state=root/'receipts.sqlite')
        if result.get('errors'): raise PrivateFleetError('Private ingest failed; prior preview preserved')
        shutil.copy2(manifest,stage/'manifest.yaml')
        import build_site
        build_site.build(stage/'site',live_data=stage,manifest=Path(manifest),local_preview=True)
        (stage/'site/.autostation-local-preview').write_text('Private operational data. Never publish.\n')
        from wrapper_core.secrets import restrict_to_owner
        for item in (stage/'site').rglob('*'):
            if os.name=='nt':
                if not restrict_to_owner(item): raise PrivateFleetError('Private output ACL failed')
            else: item.chmod(0o700 if item.is_dir() else 0o600)
        current,previous=root/'site',root/'site.previous'
        if previous.exists():
            if previous.is_symlink() or not (previous/'.autostation-local-preview').is_file(): raise PrivateFleetError('Unknown prior preview')
            shutil.rmtree(previous)
        if current.exists():
            if current.is_symlink() or not (current/'.autostation-local-preview').is_file(): raise PrivateFleetError('Unknown current preview')
            os.replace(current,previous)
        try: os.replace(stage/'site',current)
        except BaseException:
            if previous.exists(): os.replace(previous,current)
            raise
    return {'private_site':str(root/'site'),'archived':result.get('archived',0),'published':False,
            'authentication':'Existing GitHub CLI account; no shared installer token requested'}


@contextlib.contextmanager
def profile_lock(root):
    path=Path(root)/'refresh.lock'
    if path.is_symlink(): raise PrivateFleetError('Private refresh lock is unsafe')
    descriptor=os.open(path,os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
    with os.fdopen(descriptor,'r+b') as stream:
        if os.fstat(stream.fileno()).st_size==0: stream.write(b'0');stream.flush()
        stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise PrivateFleetError('Another private refresh is active') from None
        try: yield
        finally:
            stream.seek(0)
            if os.name=='nt': msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def sync(repository,manifest,fetch=download):
    if not isinstance(repository,str) or not REPO.fullmatch(repository): raise PrivateFleetError('Invalid logs repository')
    with profile_lock(private_root()): return _sync(repository,manifest,fetch)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    update=sub.add_parser('sync');update.add_argument('--logs-repository',required=True);update.add_argument('--manifest',type=Path,default=ROOT/'components/automation-registry/manifest.yaml')
    serve=sub.add_parser('serve');serve.add_argument('--port',type=int,default=8765)
    args=parser.parse_args(argv)
    try:
        if args.command=='sync': print(json.dumps(sync(args.logs_repository,args.manifest),indent=2));return 0
        if not 1024<=args.port<=65535: raise PrivateFleetError('Invalid local port')
        site=private_root()/'site'
        if site.is_symlink() or not (site/'.autostation-local-preview').is_file(): raise PrivateFleetError('Sync a private preview first')
        from wrapper_core.runner import scrub_env
        env=scrub_env(os.environ);env.update(AUTOSTATION_SITE_DIR=str(site),AUTOSTATION_STUDIO_DB=str(private_root()/'studio.db'),PYTHONPATH=os.pathsep.join([str(ROOT/'components/wrapper-core'),str(ROOT/'components/automation-studio')]))
        return subprocess.call([sys.executable,'-m','uvicorn','automation_studio.server:app','--host','127.0.0.1','--port',str(args.port)],env=env)
    except (ValueError,OSError,zipfile.BadZipFile,subprocess.SubprocessError):
        print('Private preview failed safely; check provider access, input limits and local profile. No data published.',file=sys.stderr);return 1


if __name__=='__main__': raise SystemExit(main())
