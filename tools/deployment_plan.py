#!/usr/bin/env python3
"""Offline onboarding for the existing Pages/registry/provider deployment.

Writes local plans only. Never reads credentials, contacts providers, applies
settings, invokes setup_live, dispatches a workflow, or changes the registry.
"""
from __future__ import annotations
import argparse
import copy
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
for component in ('wrapper-core', 'automation-registry'):
    sys.path.insert(0, str(ROOT / 'components' / component))
from registry import ops, policy

FIELDS = {'schema_version','provider','repository','default_branch','provider_url','owners','channel',
 'pages_visibility','live_telemetry','logs_repository','logs_visibility','protected_branches',
 'protected_environments','require_codeowner_review','required_approvals','workflow_token_permissions',
 'secret_names','variable_names','operator_access','telemetry_publication'}


class PlanError(ValueError):
    pass


def template(provider, repository, owners=None):
    return {'schema_version':1,'provider':provider,'repository':repository,'default_branch':'main',
      'provider_url':'https://github.com' if provider == 'github' else 'https://gitlab.example.internal',
      'owners':owners or [],'channel':'internal','pages_visibility':'public','live_telemetry':False,'telemetry_publication':'aggregate',
      'logs_repository':'','logs_visibility':'private','protected_branches':['main','registry-artifacts','triggers'],
      'protected_environments':['production'],'require_codeowner_review':True,'required_approvals':1,
      'workflow_token_permissions':'read','secret_names':[],'variable_names':[],
      'operator_access':{'enforced':True,'roles':{}}}


def validate(config):
    rows=[]
    def add(field,status,message): rows.append({'field':field,'status':status,'message':message})
    if not isinstance(config,dict):
        return [{'field':'configuration','status':'invalid','message':'Expected a JSON object'}]
    # Avoid reflecting accidental credentials, including values in unknown fields.
    if re.search(r'gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{15,}|BEGIN .*PRIVATE KEY',json.dumps(config)):
        return [{'field':'configuration','status':'invalid','message':'Credential-shaped value detected; remove it and rotate it if it was exposed. This file accepts names only.'}]
    if set(config)-FIELDS: add('configuration','invalid','Unknown fields; secret values and provider-applied claims are not accepted')
    for name in sorted((FIELDS-{'telemetry_publication'})-set(config)): add(name,'missing','Required configuration field')
    if type(config.get('schema_version')) is not int or config.get('schema_version') != 1: add('schema_version','invalid','Only schema version 1 is supported')
    provider=config.get('provider')
    if provider not in ('github','gitlab'): add('provider','invalid','Choose github or gitlab')
    path_re=r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+' if provider=='github' else r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+'
    def project(value): return isinstance(value,str) and re.fullmatch(path_re,value) and all(p not in ('.','..') for p in value.split('/'))
    if not project(config.get('repository')): add('repository','invalid','Use a provider project path without URL, credentials or traversal')
    branch=config.get('default_branch')
    if not isinstance(branch,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}',branch) or '..' in branch:
        add('default_branch','invalid','Use a safe protected default branch name')
    url=config.get('provider_url')
    try:
        parsed=urlsplit(url) if isinstance(url,str) else None
        valid_url=parsed and parsed.scheme=='https' and parsed.hostname and not(parsed.username or parsed.password or parsed.query or parsed.fragment) and not any(ord(c)<33 for c in url)
    except ValueError: valid_url=False
    if not valid_url: add('provider_url','invalid','Use HTTPS without credentials, query or fragment')
    elif provider=='github' and url.rstrip('/')!='https://github.com': add('provider_url','invalid','Current GitHub link generator targets github.com; enterprise-host support needs explicit integration')
    elif provider=='gitlab' and parsed.hostname.endswith('.example.internal'): add('provider_url','missing','Replace the example GitLab host with the real organization instance')
    owners=config.get('owners')
    if not isinstance(owners,list) or not owners: add('owners','missing','Name an accountable provider owner/team instead of inheriting the original developer')
    elif not all(isinstance(v,str) and re.fullmatch(r'@[A-Za-z0-9][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_.-]+)*',v) and '..' not in v for v in owners): add('owners','invalid','Use provider @user or @group/team handles')
    if config.get('channel') not in ('internal','production'): add('channel','invalid','Choose internal or production')
    if config.get('pages_visibility') not in ('private','public'): add('pages_visibility','invalid','Choose public or private Pages')
    if type(config.get('live_telemetry')) is not bool: add('live_telemetry','invalid','Must be boolean')
    if config.get('logs_visibility')!='private': add('logs_visibility','invalid','Operational logs must be configured private')
    publication=config.get('telemetry_publication','none')
    if publication not in ('none','aggregate'): add('telemetry_publication','invalid','Public telemetry supports only none/aggregate; use the local companion for detail')
    if config.get('pages_visibility')=='public' and publication=='detailed':
        add('pages_visibility','invalid','Private log storage does not make detailed dashboards public-safe; use aggregate Pages and the current-user private companion')
    if config.get('live_telemetry') is True:
        logrepo=config.get('logs_repository')
        if not project(logrepo) or logrepo==config.get('repository'): add('logs_repository','missing','Live telemetry requires a distinct private logs project')
    elif not isinstance(config.get('logs_repository'),str): add('logs_repository','invalid','Use a project path or empty string')
    branches=config.get('protected_branches')
    if not isinstance(branches,list) or not all(isinstance(v,str) for v in branches): add('protected_branches','invalid','List branch names')
    elif not {str(branch),'registry-artifacts','triggers'}<=set(branches): add('protected_branches','missing','Protect default, registry-artifacts and triggers branches')
    envs=config.get('protected_environments')
    if not isinstance(envs,list) or not all(isinstance(v,str) for v in envs) or 'production' not in envs: add('protected_environments','missing','Protect production and restrict deployment to the default branch')
    if config.get('require_codeowner_review') is not True: add('require_codeowner_review','missing','Require code-owner review on registry/runtime/workflow changes')
    if type(config.get('required_approvals')) is not int or not 1<=config['required_approvals']<=10: add('required_approvals','invalid','Require 1–10 independent approvals')
    if config.get('workflow_token_permissions')!='read': add('workflow_token_permissions','invalid','Default token must be read; write permission belongs only to explicit release/ops jobs')
    for key in ('secret_names','variable_names'):
        values=config.get(key)
        if not isinstance(values,list) or not all(isinstance(v,str) and re.fullmatch(r'[A-Z][A-Z0-9_]{0,99}',v) for v in values): add(key,'invalid','List names only, never secret values')
    access=config.get('operator_access')
    for error in policy.validate({'operator_access':access},ops.ACTION_PARAMS):
        add('operator_access','missing' if access=={'enforced':True,'roles':{}} else 'invalid',error)
    if not isinstance(access,dict) or access.get('enforced') is not True: add('operator_access','missing','Enforce the reviewed action/target policy')
    elif isinstance(access.get('roles'),dict):
        for role in access['roles'].values():
            if isinstance(role,dict) and isinstance(role.get('members'),list) and any(isinstance(v,str) and not v.startswith(str(provider)+':') for v in role['members']): add('operator_access','invalid','Role member provider differs from this deployment')
    secrets=config.get('secret_names',[])
    if isinstance(secrets,list):
        required=[]
        if config.get('live_telemetry') is True: required+=['LOGS_READ_TOKEN'] if provider=='github' else ['LOGGING_SSH_KEY_FILE','REGISTRY_READ_TOKEN_FILE']
        if provider=='gitlab': required+=['OPS_BOT_TOKEN']
        if config.get('channel')=='production': required+=['REGISTRY_SIGNING_SEED']
        for name in required:
            if name not in secrets: add('secret_names','missing',name+' name is not planned; keep its value only in approved protected stores')
    if config.get('channel')=='production':
        if not isinstance(config.get('variable_names'),list) or 'AUTOSTATION_REGISTRY_PUBKEY' not in config['variable_names']: add('variable_names','missing','Plan AUTOSTATION_REGISTRY_PUBKEY and overlapping rotation')
        add('native_qualification','owner_action','Publisher signing and clean native acceptance are later production distribution gates; this plan cannot establish them')
    return rows


def report(config):
    issues=validate(config)
    valid=not any(r['status'] in ('missing','invalid') for r in issues)
    out={'schema_version':1,'local_configuration_valid':valid,'provider_verified':False,'remote_changes_performed':False,'deployment_ready':False,
      'issues':issues,'supported_release_operations':['promote','rollback','pause','resume'],
      'next_steps':['Review generated fragments in a local PR before applying any setting.',
        'Owner verifies real provider membership, Pages access, private logs, branch reviews and production environment.',
        'Use existing Fleet → Admin actions for exact release diffs and authenticated reviewed requests.',
        'Exercise allowed and denied/revoked provider users; source validation does not verify deployed settings.']}
    if valid:
        provider=config['provider']; base=config['provider_url'].rstrip('/')+'/'+config['repository']
        out['owner_actions']=[{'setting':key,'status':'provider_unverified','where':base+suffix,'check':text} for key,suffix,text in (
          ('membership','/settings/access' if provider=='github' else '/-/project_members','Verify accountable owners and scoped users.'),
          ('pages_visibility','/settings/pages' if provider=='github' else '/-/settings/pages','Test unauthenticated access and the installed runtime read path; private Pages availability depends on provider plan.'),
          ('branch_review','/settings/rules' if provider=='github' else '/-/settings/repository','Protect default/artifacts/triggers, require independent review, prohibit destructive bypass.'),
          ('environment','/settings/environments' if provider=='github' else '/-/settings/ci_cd','Protect production, default-branch deployments only; no secrets in this plan.'))]
        out['fragments']={'publication_policy':{'schema_version':1,'telemetry':config.get('telemetry_publication','none'),'retention_days':30},'CODEOWNERS':'* '+' '.join(config['owners'])+'\n',
          'manifest':{'operator_access':copy.deepcopy(config['operator_access'])},
          'portal':{'platform':provider,'default_branch':config['default_branch'],'ops_ref':config['default_branch'],
          **({'github_repo':config['repository'],'ops_workflow':'ops-action.yml','manifest_path':'components/automation-registry/manifest.yaml'} if provider=='github' else {'gitlab_url':config['provider_url'],'project_path':config['repository']})}}
        out['existing_owner_tool']='GitHub owners may deliberately run tools/setup_live.py after reviewing its remote effects; this planner never invokes it.'
    return out


def write_new(path,value):
    with Path(path).open('x',encoding='utf-8') as stream:
        json.dump(value,stream,indent=2); stream.write('\n')
    Path(path).chmod(0o600)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='command',required=True)
    create=sub.add_parser('init'); create.add_argument('--provider',choices=['github','gitlab'],default='github'); create.add_argument('--repository',required=True); create.add_argument('--owner',action='append',default=[]); create.add_argument('--out',type=Path,required=True); create.add_argument('--guided',action='store_true')
    check=sub.add_parser('check'); check.add_argument('--config',type=Path,required=True); check.add_argument('--report',type=Path)
    args=p.parse_args(argv)
    try:
        if args.command=='init':
            value=template(args.provider,args.repository,args.owner)
            if args.guided:
                owner=input('Provider owner/team handle (@user or @org/team; no token): ').strip()
                if owner: value['owners']=[owner]
                login=input('Initial provider operator username (no token): ').strip()
                if login: value['operator_access']['roles']={'operator':{'members':[args.provider+':'+login],'actions':['pause','resume','promote','rollback'],'targets':['automation-*']}}
                if args.provider=='gitlab': value['provider_url']=input('Organization GitLab HTTPS base URL: ').strip()
            initial_issues=validate(value)
            if any(row['status']=='invalid' for row in initial_issues):
                print(json.dumps({'issues':initial_issues,'remote_changes_performed':False})); return 1
            write_new(args.out,value); print(json.dumps({'configuration_written':str(args.out),'provider_verified':False,'remote_changes_performed':False})); return 0
        path=args.config
        if path.is_symlink() or not path.is_file() or path.stat().st_size>256000: raise PlanError('Config must be a regular JSON file <=256KB')
        result=report(json.loads(path.read_text(encoding='utf-8')))
        if args.report: write_new(args.report,result)
        print(json.dumps(result,indent=2)); return 0 if result['local_configuration_valid'] else 1
    except (PlanError,OSError,ValueError,TypeError,EOFError) as exc:
        # Never reflect parser text containing supplied config values.
        print(json.dumps({'error':'Configuration could not be processed: '+type(exc).__name__,'remote_changes_performed':False}),file=sys.stderr); return 2


if __name__=='__main__': raise SystemExit(main())
