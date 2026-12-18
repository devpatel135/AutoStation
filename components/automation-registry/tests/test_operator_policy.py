import copy
import pytest
from registry import policy, ops


def manifest():
    return {'operator_access': {'enforced': True, 'roles': {
        'builder': {'members': ['github:alice', 'gitlab:alice'], 'actions': ['pause'], 'targets': ['automation-finance-*']},
        'incident': {'members': ['github:operator'], 'actions': ['fleet-pause'], 'targets': ['fleet']}}}}


def test_provider_and_target_and_action_all_must_match():
    m = manifest()
    env = {'GITHUB_ACTIONS': 'true', 'GITHUB_ACTOR': 'Alice'}
    policy.authorize(m, env, 'pause', 'automation-finance-test', ops.ACTION_PARAMS)
    for action, target in [('resume', 'automation-finance-test'), ('pause', 'automation-hr-test'), ('fleet-pause', '')]:
        with pytest.raises(ops.OpError, match='not authorized'):
            policy.authorize(m, env, action, target, ops.ACTION_PARAMS)
    policy.authorize(m, {'GITHUB_ACTIONS': 'true', 'GITHUB_ACTOR': 'operator'}, 'fleet-pause', '', ops.ACTION_PARAMS)


def test_untrusted_actor_variables_cannot_impersonate_a_ci_job():
    with pytest.raises(ops.OpError, match='trusted'):
        policy.authorize(manifest(), {'GITHUB_ACTOR': 'alice'}, 'pause', 'automation-finance-x', ops.ACTION_PARAMS)
    with pytest.raises(ops.OpError, match='not authorized'):
        policy.authorize(manifest(), {'GITHUB_ACTIONS': 'true', 'GITHUB_ACTOR': 'mallory', 'GITLAB_USER_LOGIN': 'alice'},
                         'pause', 'automation-finance-x', ops.ACTION_PARAMS)


@pytest.mark.parametrize('patch', [{'enforced': 'yes'}, {'roles': {}}, {'roles': {'bad': {'members': ['alice'], 'actions':['pause'], 'targets':['*']}}}])
def test_malformed_access_policy_fails_closed(patch):
    m = manifest()
    m['operator_access'].update(patch)
    with pytest.raises(ops.OpError):
        policy.authorize(m, {'GITHUB_ACTIONS':'true','GITHUB_ACTOR':'alice'}, 'pause', 'automation-finance-x', ops.ACTION_PARAMS)


def test_legacy_manifest_without_policy_uses_existing_provider_governance():
    policy.authorize({}, {}, 'pause', 'automation-example', ops.ACTION_PARAMS)
