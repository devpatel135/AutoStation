"""Offline deployment intent cannot be confused with verified provider state."""
import copy
import json
import socket
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import deployment_plan as plan


def configured(provider='github'):
    value=plan.template(provider,'example-team/AutoStation',['@example-team/approvers'])
    if provider=='gitlab':
        value['provider_url']='https://gitlab.company.invalid'
        value['secret_names']=['OPS_BOT_TOKEN']
    value['operator_access']['roles']={'operator':{'members':[provider+':operator'],'actions':['pause','resume','promote','rollback'],'targets':['automation-*']}}
    return value


def test_valid_internal_plan_needs_no_publisher_signing_and_never_verifies_provider(monkeypatch):
    monkeypatch.setattr(socket,'socket',lambda *a,**k: pytest.fail('Local planning must not contact provider'))
    result=plan.report(configured())
    assert result['local_configuration_valid'] is True
    assert result['provider_verified'] is False and result['remote_changes_performed'] is False
    assert set(result['supported_release_operations'])=={'promote','rollback','pause','resume'}
    assert all(row['status']=='provider_unverified' for row in result['owner_actions'])
    assert 'setup_live.py' in result['existing_owner_tool']


def test_template_lists_missing_accountability_and_policy_instead_of_guessing_user():
    result=plan.report(plan.template('github','new-team/AutoStation'))
    assert not result['local_configuration_valid']
    fields={r['field'] for r in result['issues']}
    assert {'owners','operator_access'}<=fields
    assert 'fragments' not in result


def test_private_logs_dont_make_public_dashboard_private():
    value=configured(); value.update(live_telemetry=True,telemetry_publication='detailed',pages_visibility='public',logs_repository='example-team/private-logs',secret_names=['LOGGING_TOKEN','LOGS_READ_TOKEN'])
    result=plan.report(value)
    assert not result['local_configuration_valid']
    assert any(r['field']=='pages_visibility' and r['status']=='invalid' for r in result['issues'])


def test_provider_scope_and_existing_policy_validation_are_reused():
    value=configured(); value['operator_access']['roles']['operator']['members']=['gitlab:operator']
    assert any('provider differs' in r['message'] for r in plan.validate(value))
    value=configured(); value['operator_access']['roles']['operator']['actions']=['invented-unrestricted-apply']
    assert any('unknown or empty actions' in r['message'] for r in plan.validate(value))


@pytest.mark.parametrize('patch',[
    {'repository':'../unsafe'}, {'provider_url':'https' + '://' + 'user' + ':' + 'fixture-value' + '@github.com'},
    {'owners':['@team\n* @attacker']},{'workflow_token_permissions':'write'},
    {'required_approvals':0},{'protected_branches':['main']},
    {'protected_environments':[]},{'logs_visibility':'public'},
    {'operator_access':{'enforced':False,'roles':{}}},
    {'provider_verified':True}, {'secret_names':{'LOGGING_TOKEN':'do-not-store-values'}},
])
def test_invalid_or_unsafe_configuration_never_generates_fragments(patch):
    value=configured(); value.update(patch); result=plan.report(value)
    assert not result['local_configuration_valid'] and 'fragments' not in result


def test_credentials_are_not_reflected_in_report():
    fake='ghp_'+'X'*30
    value=configured(); value['GITHUB_TOKEN']=fake
    report=plan.report(value)
    assert fake not in json.dumps(report) and not report['local_configuration_valid']


def test_gitlab_plan_has_existing_portal_fields_and_masked_variable_names_only():
    value=configured('gitlab'); before=copy.deepcopy(value)
    result=plan.report(value)
    assert result['local_configuration_valid']
    assert result['fragments']['portal']['platform']=='gitlab'
    assert result['fragments']['portal']['project_path']=='example-team/AutoStation'
    assert value==before


def test_cli_writes_only_new_local_files(tmp_path,capsys):
    path=tmp_path/'deployment.json'
    assert plan.main(['init','--repository','example-team/AutoStation','--out',str(path)])==0
    assert plan.main(['check','--config',str(path)])==1
    assert not json.loads(capsys.readouterr().out.splitlines()[0])['remote_changes_performed']
    original=path.read_bytes()
    assert plan.main(['init','--repository','other/repo','--out',str(path)])==2
    assert path.read_bytes()==original
    path.write_text(json.dumps(configured()))
    result=tmp_path/'report.json'
    assert plan.main(['check','--config',str(path),'--report',str(result)])==0
    assert json.loads(result.read_text())['provider_verified'] is False


def test_production_gate_is_separate_from_unsigned_internal_source_readiness():
    value=configured(); value['channel']='production'
    result=plan.report(value)
    assert any(r['field']=='native_qualification' and r['status']=='owner_action' for r in result['issues'])
    assert any('REGISTRY_SIGNING_SEED' in r['message'] for r in result['issues'])
    assert plan.report(configured())['local_configuration_valid']


def test_existing_admin_exposes_real_reviewed_release_operations():
    from wrapper_core import miniyaml
    from registry.portal.admin import build_actions
    from registry import ops
    manifest=miniyaml.load(plan.ROOT/'components/automation-registry/manifest.yaml')
    name=next(n for n,e in manifest['automations'].items() if len(e.get('versions',{}))>1)
    manifest=copy.deepcopy(manifest)
    manifest['automations'][name]['status']='active'
    from wrapper_core.versions import parse
    versions=sorted(manifest['automations'][name]['versions'],key=parse)
    manifest['automations'][name]['rings']={'dev':versions[-1],'pilot':versions[0],'broad':versions[0]}
    actions=build_actions(manifest)['automations'][name]
    types={a['ci']['ACTION'] for a in actions}
    assert {'pause','promote','rollback'}<=types
    manifest['automations'][name]['status']='paused'
    assert 'resume' in {a['ci']['ACTION'] for a in build_actions(manifest)['automations'][name]}


def test_guided_cancellation_and_accidental_credentials_do_not_leave_config(tmp_path,monkeypatch,capsys):
    path=tmp_path/'deployment.json'
    def interrupted(prompt): raise EOFError()
    monkeypatch.setattr('builtins.input',interrupted)
    assert plan.main(['init','--repository','example-team/AutoStation','--guided','--out',str(path)])==2
    assert not path.exists()
    fake='ghp_'+'X'*30
    assert plan.main(['init','--repository',fake,'--out',str(path)])==1
    assert not path.exists()
    captured=capsys.readouterr()
    assert fake not in captured.out+captured.err


def test_malformed_schema_and_nested_types_remain_structured():
    value=configured(); value['schema_version']=True
    assert any(r['field']=='schema_version' and r['status']=='invalid' for r in plan.validate(value))
    value=configured(); value['protected_branches']=[['not-a-name']]
    assert not plan.report(value)['local_configuration_valid']
