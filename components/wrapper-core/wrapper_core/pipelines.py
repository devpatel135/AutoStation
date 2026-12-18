"""Bounded contracts shared by named-chain operations, projections and endpoints."""
from __future__ import annotations
import math
import re
KEY = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,63}$')
DENIED = re.compile(r'(secret|token|password|passwd|credential|authorization|cookie|private|api_?key|url|uri|endpoint|host|address)', re.I)
TERMINAL = {'succeeded', 'failed', 'cancelled', 'rejected', 'condition_false', 'mapping_failed', 'stale'}
MISSING = object()


def scalar(value):
    return (value is None or type(value) in (str, bool, int, float)) and len(str(value)) <= 200 and not (
        isinstance(value, float) and not math.isfinite(value)) and not (
        isinstance(value, str) and (any(ord(c) < 32 or ord(c) == 127 for c in value) or re.search(r'(?:^[a-z][a-z0-9+.-]{1,20}:|[a-z][a-z0-9+.-]*://|^//|^www\.)', value, re.I)))


def path_ok(path):
    return isinstance(path, list) and 1 <= len(path) <= 5 and all(
        isinstance(key, str) and KEY.fullmatch(key) and not DENIED.search(key) for key in path)


def validate_options(definition, step, index):
    options = {}
    if (step.get('map_params') or 'when' in step or step.get('approval_required')) and definition.get('require_authenticated_runs') is not True:
        raise ValueError('Pipeline conditions, mappings and approval gates require require_authenticated_runs:true')
    if 'approval_required' in step:
        if type(step['approval_required']) is not bool or (index == 0 and step['approval_required']):
            raise ValueError('Approval gates apply only before a successor step')
        options['approval_required'] = step['approval_required']
    mapping = step.get('map_params', {})
    if not isinstance(mapping, dict) or len(mapping) > 20:
        raise ValueError('map_params needs at most 20 scalar result paths')
    if mapping and (index == 0 or definition.get('output_classification') != 'public'):
        raise ValueError('Output mapping requires a successor and reviewed output_classification:public')
    for key, path in mapping.items():
        if not isinstance(key, str) or not KEY.fullmatch(key) or DENIED.search(key) or not path_ok(path):
            raise ValueError('Mapping names/paths must be bounded and non-secret; URL destinations are prohibited')
        if key in (step.get('params') or {}):
            raise ValueError('Mapped inputs cannot overwrite reviewed static params')
    if len(mapping) + len(step.get('params') or {}) > 20:
        raise ValueError('Combined static and mapped params exceed 20 entries')
    if 'map_params' in step:
        options['map_params'] = mapping.copy()
    if 'when' in step:
        condition = step['when']
        if index == 0 or not isinstance(condition, dict) or set(condition) - {'path', 'op', 'value'}:
            raise ValueError('when applies to successor steps with path/op/value')
        op = condition.get('op')
        if op not in ('eq', 'ne', 'exists') or not path_ok(condition.get('path')):
            raise ValueError('when needs a bounded result path and eq/ne/exists operator')
        if (op == 'exists' and 'value' in condition) or (op != 'exists' and ('value' not in condition or not scalar(condition['value']))):
            raise ValueError('eq/ne needs a safe scalar value; exists takes no value')
        options['when'] = condition.copy()
    return options


def extract(result, path):
    value = result
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return MISSING
        value = value[key]
    return value if scalar(value) else MISSING


def prepare(step, result):
    condition = step.get('when')
    if condition:
        value = extract(result, condition['path'])
        equal = value is not MISSING and type(value) is type(condition.get('value')) and value == condition.get('value')
        matches = value is not MISSING if condition['op'] == 'exists' else equal if condition['op'] == 'eq' else value is not MISSING and not equal
        if not matches:
            return 'condition_false', None
    params = dict(step.get('params') or {})
    for key, path in step.get('map_params', {}).items():
        value = extract(result, path)
        if value is MISSING:
            return 'mapping_failed', None
        params[key] = value
    return 'ready', params


def decision_for(manifest, name, run_id, step, digest):
    decision = (manifest.get('pipeline_decisions') or {}).get(f'{run_id}:{step}')
    if not isinstance(decision, dict):
        return None
    if (decision.get('pipeline') != name or decision.get('pipeline_run') != run_id or
            decision.get('step') != step or decision.get('digest') != digest or
            not re.fullmatch(r'(github|gitlab):[A-Za-z0-9][A-Za-z0-9_.@-]{0,100}', str(decision.get('actor', '')))):
        return None
    return decision if decision.get('decision') in ('approve', 'reject') else None


SENSITIVE = re.compile(r'password|passwd|secret|authorization|cookie|(?:^|_)token(?:$|_)|api.?key',re.I)

def validate_control(manifest,document):
    for definition in (manifest.get('pipelines') or {}).values():
        if any(s.get('map_params') for s in definition.get('steps',[]) if isinstance(s,dict)) and definition.get('output_classification')!='public': raise ValueError('Public registry output mappings need reviewed public classification')
    def inspect(value,depth=0):
        if depth>20: raise ValueError('Public control state nesting exceeds limit')
        if isinstance(value,dict):
            for key,child in value.items():
                if SENSITIVE.search(str(key)) or key in {'stdout','stderr','evidence','user_hash','traceback','last_result','raw_result'}: raise ValueError('Private fields cannot be published in control state')
                inspect(child,depth+1)
        elif isinstance(value,list):
            for child in value: inspect(child,depth+1)
        elif isinstance(value,str) and (re.search(r'https?://[^/\s]*@|[?&](?:token|key|password|secret)=',value,re.I) or '-----BEGIN ' in value): raise ValueError('Credential-bearing control value')
    inspect(document)
