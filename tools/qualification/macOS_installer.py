#!/usr/bin/env python3
"""Opt-in portable installer exercise on a disposable, standard-user Mac.

Default is preflight only. This script does not certify the host as a clean machine;
--disposable-environment and snapshot IDs are operator attestations recorded as such.
It never sets the product-level qualified/verified flags. Use the qualification ledger
for the complete acceptance exercise. Only reviewed health-check candidates are allowed.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile
import time
from datetime import datetime, timezone

PORTABLE = re.compile(r'^automation-health-check(?:-[a-z0-9]+)?$')


def sha256(path):
    h=hashlib.sha256()
    with open(path,'rb') as source:
        for chunk in iter(lambda:source.read(1024*1024),b''):
            h.update(chunk)
    return h.hexdigest()


def label(root,name):
    return 'com.autostation.'+hashlib.sha256((str(root.resolve())+'/'+name).encode()).hexdigest()[:24]


class Exercise:
    def __init__(self,args,run=subprocess.run,home=None):
        self.args,self.run,self.home=args,run,Path.home() if home is None else Path(home)
        self.report={'schema_version':1,'candidate_id':args.candidate_id,'automation':args.automation,
          'version':args.version,'platform':'macos','architecture': 'arm64' if platform.machine().lower() in ('arm64','aarch64') else 'x64',
          'artifact':{'path':str(args.artifact.resolve()),'sha256':sha256(args.artifact)},
          'environment':{'os':platform.platform(),'uid':os.getuid(),'disposable_asserted':args.disposable_environment,
                         'environment_id':args.environment_id,'clean_snapshot_id':args.clean_snapshot_id,
                         'clean_host_verified':False},'checks':[],'qualified':False,
          'started_at':datetime.now(timezone.utc).isoformat()}
        self.installed=[]
        self.failures=[]

    def check(self,name,passed,details,**extra):
        self.report['checks'].append({'name':name,'status':'pass' if passed else 'fail','details':details,**extra})
        if not passed: raise RuntimeError(name+': '+details)

    def command(self,name,args,ok=(0,),sensitive=False):
        out=self.run([str(v) for v in args],capture_output=True,text=True,timeout=self.args.timeout)
        # Command output is bounded operational evidence, not payload stdout or credentials.
        detail=(out.stdout+'\n'+out.stderr)[-12000:] if not sensitive else 'Output intentionally omitted'
        self.check(name,out.returncode in ok,detail or 'Command completed without output',command=[str(v) for v in args],returncode=out.returncode)
        return out

    def signature(self,name,args):
        try:
            out=self.run([str(v) for v in args],capture_output=True,text=True,timeout=self.args.timeout)
        except OSError as exc:
            self.report['checks'].append({'name':name,'status':'blocked' if self.args.allow_unsigned else 'fail',
                'details':str(exc),'native_verdict':'tool-unavailable','command':[str(v) for v in args],'returncode':None})
            if not self.args.allow_unsigned: raise
            return
        detail=(out.stdout+'\n'+out.stderr)[-12000:]
        passed=out.returncode==0
        self.report['checks'].append({'name':name,'status':'pass' if passed else 'blocked' if self.args.allow_unsigned else 'fail',
          'details':detail or 'Native signature verdict returned without output','native_verdict':'accepted' if passed else 'rejected',
          'command':[str(v) for v in args],'returncode':out.returncode})
        if not passed and not self.args.allow_unsigned: raise RuntimeError('Native signature verification rejected the candidate')

    def root(self,name):
        return self.home/'Library/Application Support/AutoStation'/name

    def binary(self,name):
        return self.home/'Applications/AutoStation'/(name+'.app')/'Contents/MacOS'/name

    def preflight(self,names):
        self.check('macos-host',platform.system()=='Darwin','Requires native macOS; emulated commands are not qualification')
        self.check('standard-user',os.getuid()!=0,'Exercise must not run as root')
        for name in names:
            self.check('portable-candidate-'+name,bool(PORTABLE.fullmatch(name)),'Only the reviewed portable health-check family is permitted')
            self.check('clean-product-state-'+name,not self.root(name).exists() and not self.binary(name).parent.parent.parent.exists(),
                       'No pre-existing app/runtime may be modified by qualification')
            self.command('clean-launchd-'+name,['/bin/launchctl','print','gui/'+str(os.getuid())+'/'+label(self.root(name),name)],ok=(3,113))
        self.report['environment']['clean_preflight']='AutoStation candidate paths and jobs absent; OS cleanliness remains operator-attested'

    def wait(self,predicate,description):
        end=time.monotonic()+self.args.timeout
        while time.monotonic()<end:
            if predicate(): return
            time.sleep(.5)
        raise RuntimeError('Timed out: '+description)

    def install(self,artifact,name,phase):
        self.report.setdefault('exercised_artifacts',[]).append({'phase':phase,'automation':name,'path':str(artifact.resolve()),'sha256':sha256(artifact)})
        # Actual mount/install only occurs after both mutation opt-ins and preflight.
        with tempfile.TemporaryDirectory(prefix='autostation-qualification-mount-') as directory:
            mounted=False
            try:
                self.command(phase+'-mount',['/usr/bin/hdiutil','attach','-nobrowse','-readonly','-mountpoint',directory,artifact])
                mounted=True
                app=Path(directory)/(name+'.app')
                binary=app/'Contents/MacOS'/name
                self.check(phase+'-app-identity',app.is_dir() and binary.is_file(),'Disk image contains the expected per-automation application')
                self.signature(phase+'-codesign',['/usr/bin/codesign','--verify','--deep','--strict',app])
                self.signature(phase+'-gatekeeper',['/usr/sbin/spctl','--assess','--type','execute','--verbose=2',app])
                self.signature(phase+'-stapled-ticket',['/usr/bin/xcrun','stapler','validate',app])
                self.command(phase+'-self-test',[binary,'--self-test'])
                self.installed.append(name)
                self.command(phase+'-install',[binary,'--install-only'])
                self.wait(lambda:self.binary(name).is_file() and (self.root(name)/'config/platform.json').is_file(),name+' stable installation')
                self.command(phase+'-schedule',['/bin/launchctl','print','gui/'+str(os.getuid())+'/'+label(self.root(name),name)])
            finally:
                if mounted:
                    self.command(phase+'-detach',['/usr/bin/hdiutil','detach',directory])

    def portable_run(self,name,phase):
        root=self.root(name)
        # Deliberately local transport; no live business portal or logging repository.
        config=root/'config/platform.json'
        settings=json.loads(config.read_text())
        settings['log_transport']='dir';settings['log_remote']=str(root/'qualification-logs')
        config.write_text(json.dumps(settings))
        os.chmod(config,0o600)
        registry=root/'qualification-registry'
        registry.mkdir(exist_ok=True)
        version=(root/'automations'/name/'VERSION').read_text().strip()
        ring=settings.get('ring','dev')
        if ring not in {'dev','pilot','broad'}: raise RuntimeError('Unexpected installed ring')
        (registry/'manifest.yaml').write_text('schema_version: 1\nautomations:\n  '+name+':\n    status: active\n    rings: {dev: "'+version+'", pilot: "'+version+'", broad: "'+version+'"}\n    versions: {}\n    schedule:\n      timezone: UTC\n      slots:\n        - {id: daily, type: daily, time: "09:00", params: {}}\n')
        settings['registry_url']=str(registry)
        config.write_text(json.dumps(settings))
        before={str(p) for p in (root/'qualification-logs').rglob('*.json')}
        self.command(phase+'-run',[self.binary(name),'--module','wrapper_core','run',name,'--slot','daily'])
        records=[]
        for p in (root/'qualification-logs').rglob('*.json'):
            try:
                if str(p) in before: continue
                value=json.loads(p.read_text())
                if isinstance(value,dict) and value.get('kind')=='run' and value.get('automation')==name:
                    records.append(value)
            except (OSError,ValueError): pass
        self.check(phase+'-portable-result',any(r.get('status')=='success' and (r.get('result') or {}).get('healthy') is True for r in records),
                   'Installed runtime produced a successful portable healthy=True run record')

    def credential_test(self,name):
        script=self.root(name)/'qualification-vault-test.py'
        script.write_text("import secrets,uuid\nfrom wrapper_core import secrets as v\nt='qualification/'+uuid.uuid4().hex\nx=secrets.token_urlsafe(32)\ntry:\n v.credman_write(t,x)\n assert v.credman_read(t)==x\nfinally:\n v.credman_delete(t)\n")
        os.chmod(script,0o600)
        try:
            self.command('native-vault-roundtrip',[self.binary(name),'--payload',script],sensitive=True)
        finally:
            script.unlink(missing_ok=True)

    def cleanup(self):
        for name in reversed(list(dict.fromkeys(self.installed))):
            try:
                binary=self.binary(name)
                if binary.is_file():
                    self.command('uninstall-'+name,[binary,'--uninstall'])
                self.check('uninstall-payload-'+name,not (self.root(name)/'automations'/name).exists(),'Only the candidate payload was removed; logs may remain for evidence')
                self.command('uninstall-schedule-'+name,['/bin/launchctl','print','gui/'+str(os.getuid())+'/'+label(self.root(name),name)],ok=(3,113))
                others=[n for n in self.installed if n!=name and n not in getattr(self,'removed',[])]
                for other in others:
                    self.check('uninstall-isolation-'+other,self.binary(other).is_file() and (self.root(other)/'automations'/other).is_dir(),
                               'Uninstall preserved the independently installed candidate')
                self.removed=getattr(self,'removed',[])+[name]
            except Exception as exc:
                self.report['checks'].append({'name':'cleanup-'+name,'status':'fail','details':str(exc)})

    def exercise(self):
        names=[self.args.automation]+([self.args.second_automation] if self.args.second_artifact else [])
        self.preflight(names)
        if not self.args.allow_install:
            self.report['checks'].append({'name':'native-installation','status':'blocked','details':'Preflight only; installation was not authorized'})
            return
        if not (self.args.disposable_environment and self.args.environment_id and self.args.clean_snapshot_id):
            raise RuntimeError('Mutation requires --disposable-environment, --environment-id and --clean-snapshot-id')
        try:
            self.install(self.args.artifact,self.args.automation,'initial')
            self.portable_run(self.args.automation,'initial')
            if self.args.test_native_credentials:
                self.credential_test(self.args.automation)
            if self.args.upgrade_artifact:
                self.check('distinct-upgrade',sha256(self.args.upgrade_artifact)!=self.report['artifact']['sha256'],'Upgrade exercise requires a distinct candidate digest')
                self.install(self.args.upgrade_artifact,self.args.automation,'upgrade')
                self.portable_run(self.args.automation,'upgrade')
            else:
                self.report['checks'].append({'name':'upgrade','status':'blocked','details':'No distinct upgrade candidate supplied'})
            if self.args.second_artifact:
                self.install(self.args.second_artifact,self.args.second_automation,'second-app')
                self.portable_run(self.args.second_automation,'second-app')
            else:
                self.report['checks'].append({'name':'two-app-isolation','status':'blocked','details':'No second portable candidate supplied'})
        finally:
            self.cleanup()


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--artifact',required=True,type=Path)
    p.add_argument('--automation',default='automation-health-check')
    p.add_argument('--version',required=True)
    p.add_argument('--candidate-id')
    p.add_argument('--report',required=True,type=Path)
    p.add_argument('--allow-install',action='store_true')
    p.add_argument('--allow-unsigned',action='store_true',help='Internal exercise only; actual signature rejection remains blocked evidence, never qualified')
    p.add_argument('--disposable-environment',action='store_true')
    p.add_argument('--environment-id')
    p.add_argument('--clean-snapshot-id')
    p.add_argument('--test-native-credentials',action='store_true',help='Separate opt-in temporary native-vault roundtrip, cleanup finally')
    p.add_argument('--upgrade-artifact',type=Path)
    p.add_argument('--second-artifact',type=Path)
    p.add_argument('--second-automation',default='automation-health-check-isolation')
    p.add_argument('--timeout',type=int,default=180)
    return p


def main(argv=None):
    args=parser().parse_args(argv)
    report=None
    try:
        report=Exercise(args)
        report.exercise()
    except Exception as exc:
        if report is None: raise
        report.report['checks'].append({'name':'exercise-error','status':'fail','details':str(exc)})
    finally:
        if report is not None:
            report.report['completed_at']=datetime.now(timezone.utc).isoformat()
            args.report.parent.mkdir(parents=True,exist_ok=True)
            args.report.write_text(json.dumps(report.report,indent=2)+'\n')
    return 1 if any(c['status']=='fail' for c in report.report['checks']) else 0


if __name__=='__main__':
    raise SystemExit(main())
