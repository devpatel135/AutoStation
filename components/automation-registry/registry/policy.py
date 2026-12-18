"""Optional Git-native operator authorization, evaluated in CI before mutations.

Identities come from the trusted provider job context. This adds action/target scoping
to repository permissions; it does not replace private Pages, protected branches,
CODEOWNERS or provider authentication. Missing policy preserves legacy behavior.
"""
from __future__ import annotations
import fnmatch
import re
from .ops import OpError


def validate(manifest, actions):
    policy = manifest.get('operator_access')
    if policy is None:
        return []
    errors = []
    if not isinstance(policy, dict) or set(policy) - {'enforced', 'roles'} or type(policy.get('enforced')) is not bool:
        return ['operator_access must contain enforced:boolean and roles:object']
    roles = policy.get('roles')
    if not isinstance(roles, dict) or not 1 <= len(roles) <= 50:
        return ['operator_access.roles must contain 1–50 named roles']
    for name, role in roles.items():
        if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,49}', name) or not isinstance(role, dict):
            errors.append('operator_access role names and values are invalid')
            continue
        if set(role) - {'members', 'actions', 'targets'}:
            errors.append(f'operator_access.{name}: unknown fields')
        members, permitted, targets = role.get('members'), role.get('actions'), role.get('targets')
        if not isinstance(members, list) or not members or len(members) > 200 or not all(
            isinstance(v, str) and re.fullmatch(r'(github|gitlab):[A-Za-z0-9][A-Za-z0-9_.@-]{0,100}', v) for v in members):
            errors.append(f'operator_access.{name}: members need provider-qualified usernames')
        if not isinstance(permitted, list) or not permitted or not all(isinstance(v, str) and v in set(actions) | {'pipeline-use'} for v in permitted):
            errors.append(f'operator_access.{name}: unknown or empty actions')
        if not isinstance(targets, list) or not targets or len(targets) > 100 or not all(
            isinstance(v, str) and re.fullmatch(r'[A-Za-z0-9_*?.-]{1,128}', v) for v in targets):
            errors.append(f'operator_access.{name}: targets need safe name patterns (fleet uses fleet)')
    return errors


def authorize(manifest, env, action, target, actions):
    errors = validate(manifest, actions)
    if errors:
        raise OpError('; '.join(errors))
    policy = manifest.get('operator_access')
    if policy is None or not policy['enforced']:
        return
    # GitHub takes precedence only in an actual Actions job. Never accept identity in PARAMS.
    if env.get('GITHUB_ACTIONS') == 'true':
        provider, actor = 'github', env.get('GITHUB_ACTOR', '')
    elif env.get('GITLAB_CI') == 'true':
        provider, actor = 'gitlab', env.get('GITLAB_USER_LOGIN', '')
    else:
        raise OpError('Enforced operator access requires a trusted GitHub/GitLab CI job identity')
    principal = provider + ':' + actor
    for role in policy['roles'].values():
        principals = role['members']
        matched = principal.lower() in [p.lower() for p in principals] if provider == 'github' else principal in principals
        if matched and action in role['actions'] and any(fnmatch.fnmatchcase(target or 'fleet', p) for p in role['targets']):
            return
    raise OpError(f'Operator {principal} is not authorized for {action} on {target or "fleet"}')
