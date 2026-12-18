"""Per-user GitHub log enrollment; downloaded installers contain no upload credential."""
from __future__ import annotations
import argparse,getpass,hashlib,json,os,re,subprocess,sys,uuid
from pathlib import Path
from . import secrets
from .paths import Paths,platform_config
from .util import atomic_write_text

class EnrollmentError(ValueError):pass

def need(ok,message):
    if not ok:raise EnrollmentError(message)

def repository(value):
    need(isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}',value),'Expected a GitHub owner/repository identifier, not a URL')
    need(value.split('/')[1] not in ('.','..') and not value.endswith('.git'),'Invalid GitHub repository identifier')
    return value

def _prefix(paths):
    if sys.platform=='darwin':need(paths.root.resolve()==Paths().root.resolve(),'Set AUTOMAGIX_HOME to the native credential profile')
    return 'AUTOMAGIX/logging/'+hashlib.sha256(str(paths.root.resolve()).encode()).hexdigest()[:24]+'/'

def _target(paths,config):
    target=config.get('logging_auth_target')
    need(isinstance(target,str) and target.startswith(_prefix(paths)) and re.fullmatch(r'[0-9a-f]{32}',target.rsplit('/',1)[-1]),'Invalid local logging credential reference')
    return target

def _validate_token(value):
    need(isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.-]{8,512}',value),'GitHub credential is missing or malformed; no secret was printed')
    return value

def gh_token():
    # Explicit opt-in to the current OS user's gh login, never browser extraction or
    # inherited CI/application token overrides. The token is captured only in memory.
    env={k:v for k,v in os.environ.items() if k in {'PATH','HOME','USERPROFILE','APPDATA','LOCALAPPDATA','SystemRoot','SYSTEMROOT','WINDIR','TMP','TEMP','TMPDIR','GH_CONFIG_DIR'}}
    try:result=subprocess.run(['gh','auth','token','--hostname','github.com'],capture_output=True,text=True,timeout=20,env=env)
    except (OSError,subprocess.SubprocessError) as exc:raise EnrollmentError('GitHub CLI login unavailable; run gh auth login yourself') from exc
    need(result.returncode==0,'GitHub CLI login unavailable; run gh auth login yourself')
    return _validate_token(result.stdout.strip())

def enrolled_token(paths,config):
    mode=config.get('logging_auth')
    if mode=='disabled':return None
    repository(config.get('log_remote'))
    need(config.get('logging_auth_repo')==config.get('log_remote'),'Enrolled credential repository changed; enroll again explicitly')
    need(config.get('log_transport')=='github-api','Enrolled GitHub credential cannot be used by another transport')
    if mode=='github-cli':return gh_token()
    need(mode=='native','Unknown configured logging authentication backend; legacy fallback refused')
    need(not secrets._allow_insecure(),'Native logging authentication refuses insecure development secrets')
    value=secrets.credman_read(_target(paths,config))
    need(value is not None,'Native logging credential unavailable; enroll this user/profile again')
    return _validate_token(value)

def _config(paths):
    if not paths.platform_json.exists():return {}
    need(not paths.platform_json.is_symlink(),'Logging config must not be a symlink')
    value=json.loads(paths.platform_json.read_text(encoding='utf-8'))
    need(isinstance(value,dict),'Invalid endpoint configuration')
    return value

def _cleanup(paths,target):
    try:
        removed=secrets.credman_delete(target)
        need(removed or secrets.credman_read(target) is None,'Native credential deletion was not confirmed')
    except Exception as exc:
        # Preserve only the local reference for a retry; never preserve credential values.
        paths.secrets.mkdir(parents=True,exist_ok=True)
        reference=paths.secrets/('logging-enrollment-'+uuid.uuid4().hex+'.json')
        atomic_write_text(reference,json.dumps({'target':target,'cleanup_required':True}))
        secrets.restrict_to_owner(reference)
        raise EnrollmentError('Native logging credential cleanup failed; local reference retained') from exc

def cleanup_pending(paths):
    references=list(paths.secrets.glob('logging-enrollment-*.json'))
    need(len(references)<=100,'Too many pending credential references; inspect local profile')
    for reference in references:
        need(not reference.is_symlink() and reference.stat().st_size<=4096,'Invalid cleanup reference')
        record=json.loads(reference.read_text(encoding='utf-8'))
        target=_target(paths,{'logging_auth_target':record.get('target')})
        try:
            removed=secrets.credman_delete(target)
            need(removed or secrets.credman_read(target) is None,'Native credential deletion was not confirmed')
        except Exception as exc:raise EnrollmentError('Pending native cleanup failed; reference retained') from exc
        reference.unlink()
    return {'cleanup_completed':len(references)}

def enroll(paths,repo,backend='native',token=None,from_gh=False):
    repo=repository(repo);old=_config(paths)
    need(backend in ('native','github-cli'),'Unsupported logging backend')
    old_target=_target(paths,old) if old.get('logging_auth')=='native' else None
    target=None;value=None
    if backend=='native':
        need(sys.platform in ('win32','darwin') and not secrets._allow_insecure(),'Native logging enrollment requires a supported OS credential store')
        value=gh_token() if from_gh else _validate_token(token)
        target=_prefix(paths)+uuid.uuid4().hex
    else:
        need(token is None and not from_gh,'GitHub CLI backend never accepts a supplied token')
        gh_token()  # verify availability without persisting its value
    config={**old,'log_transport':'github-api','log_remote':repo,'logging_auth':backend,'logging_auth_repo':repo}
    config.pop('logging_auth_target',None)
    if target:config['logging_auth_target']=target
    try:
        if target:secrets.credman_write(target,value)
        atomic_write_text(paths.platform_json,json.dumps(config,indent=2,sort_keys=True)+'\n')
    except BaseException:
        if target:_cleanup(paths,target)
        raise
    if old_target and old_target!=target:_cleanup(paths,old_target)
    return {'enrolled':True,'backend':backend,'repository':repo,'secret_exported':False,'credential_is_per_user':True}

def forget(paths):
    old=_config(paths)
    need(old.get('logging_auth') in ('native','github-cli'),'No supported local logging enrollment exists')
    # Persist fail-closed/no-remote config first; a failed native deletion retains a
    # cleanup reference. Never fall back to an old DPAPI/env credential after forgetting.
    config={**old,'logging_auth':'disabled','log_transport':'dir','log_remote':str(paths.root/'local-logs')}
    config.pop('logging_auth_target',None)
    atomic_write_text(paths.platform_json,json.dumps(config,indent=2,sort_keys=True)+'\n')
    if old['logging_auth']=='native':_cleanup(paths,_target(paths,old))
    return {'forgotten':True,'logs':'local','remote_token_revocation_required':True}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home',type=Path);parser.add_argument('--repo')
    parser.add_argument('--backend',choices=['native','github-cli'],default='native')
    parser.add_argument('--from-gh',action='store_true',help='Capture current user gh credential into the native vault')
    parser.add_argument('--forget',action='store_true')
    parser.add_argument('--cleanup-pending',action='store_true')
    args=parser.parse_args(argv)
    if args.home is not None:os.environ['AUTOMAGIX_HOME']=str(args.home.expanduser().resolve())
    paths=Paths(args.home)
    try:
        if args.cleanup_pending:result=cleanup_pending(paths)
        elif args.forget:result=forget(paths)
        else:
            token=None
            if args.backend=='native' and not args.from_gh:
                need(sys.stdin.isatty(),'Use an interactive terminal for the hidden token prompt, or explicitly choose --from-gh/--backend github-cli')
                token=getpass.getpass('Personal GitHub logging credential (never included in installer): ')
            result=enroll(paths,args.repo,args.backend,token,args.from_gh)
        print(json.dumps(result,indent=2));return 0
    except EnrollmentError as exc:
        print('Logging enrollment refused: '+str(exc),file=sys.stderr);return 1
    except (ValueError,OSError,RuntimeError):
        print('Logging enrollment failed; check local configuration and native credential store. No credential was printed.',file=sys.stderr);return 1

if __name__=='__main__':raise SystemExit(main())
