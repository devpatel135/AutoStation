"""Reviewed public device enrollments; private signing material never enters registry."""
from __future__ import annotations
import copy
import re

DEVICE = re.compile(r'[a-z0-9][a-z0-9-]{1,62}\Z')
KEY = re.compile(r'[0-9a-f]{64}\Z')
HOST = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z')
FIELDS = {'public_key', 'status', 'host', 'automations', 'rings'}
ENROLL_FIELDS = FIELDS - {'status'}
SCHEMA = {'type':'object','required':['devices'],'additionalProperties':False,'properties':{
    'devices':{'type':'object','maxProperties':2000,'additionalProperties':{'type':'object',
      'required':sorted(FIELDS),'additionalProperties':False,'properties':{
      'public_key':{'type':'string','pattern':'^[0-9a-f]{64}$'},'status':{'enum':['active','revoked']},
      'host':{'type':'string','minLength':1,'maxLength':128},
      'automations':{'type':'array','minItems':1,'maxItems':200,'items':{'type':'string'}},
      'rings':{'type':'array','minItems':1,'maxItems':3,'items':{'enum':['dev','pilot','broad']}}}}}}}


def validate(manifest):
    section = manifest.get('telemetry')
    if section is None:
        return []
    if not isinstance(section, dict) or set(section) != {'devices'} or not isinstance(section['devices'], dict) or len(section['devices']) > 2000:
        return ['telemetry must contain a devices mapping of at most 2000 entries']
    errors, keys = [], set()
    for identifier, entry in section['devices'].items():
        prefix = 'telemetry device ' + str(identifier)[:64] + ': '
        if not isinstance(identifier, str) or not DEVICE.fullmatch(identifier) or not isinstance(entry, dict) or set(entry) != FIELDS:
            errors.append(prefix+'invalid identity/fields'); continue
        key = entry['public_key']
        if not isinstance(key, str) or not KEY.fullmatch(key) or key in keys:
            errors.append(prefix+'public key must be unique lowercase Ed25519 hex')
        if isinstance(key, str): keys.add(key)
        if not isinstance(entry['status'], str) or entry['status'] not in ('active','revoked'):
            errors.append(prefix+'invalid enrollment status')
        if not isinstance(entry['host'], str) or not HOST.fullmatch(entry['host']):
            errors.append(prefix+'invalid exact host scope')
        for field, allowed, limit in [('automations', set(manifest.get('automations') or {}), 200),
                                      ('rings', {'dev','pilot','broad'}, 3)]:
            values = entry[field]
            if not isinstance(values, list) or not 1 <= len(values) <= limit or not all(isinstance(v,str) and v in allowed for v in values) or len(set(v for v in values if isinstance(v,str))) != len(values):
                errors.append(prefix+'invalid explicit '+field+' scope')
    return errors


def apply(manifest, action, identifier, reason, params):
    from .ops import OpError, OpResult, clean_reason
    reason = clean_reason(reason, required=True)
    if (manifest.get('operator_access') or {}).get('enforced') is not True:
        raise OpError('Device enrollment changes require an enforced operator_access policy and a reviewed provider request')
    if not isinstance(identifier, str) or not DEVICE.fullmatch(identifier):
        raise OpError('Invalid device ID')
    work = copy.deepcopy(manifest)
    devices = work.setdefault('telemetry', {}).setdefault('devices', {})
    if action == 'device-enroll':
        if not isinstance(params, dict) or set(params) != ENROLL_FIELDS:
            raise OpError('Enrollment requires public_key, host, automations and rings only')
        if identifier in devices:
            raise OpError('Device IDs are immutable; rotate using a new key/ID, then revoke the old enrollment')
        if not isinstance(params.get('host'),str) or not re.fullmatch(r'sha256-[0-9a-f]{64}',params['host']):
            raise OpError('New public enrollment requires the hashed host binding from telemetry-enroll')
        devices[identifier] = {**copy.deepcopy(params), 'status':'active'}
    elif action == 'device-revoke':
        if params or identifier not in devices:
            raise OpError('Revocation needs an existing device ID and no parameters')
        devices[identifier]['status'] = 'revoked'
    else:
        raise OpError('Unknown device enrollment operation')
    errors = validate(work)
    if errors:
        raise OpError('; '.join(errors))
    manifest.clear(); manifest.update(work)
    return OpResult(action, identifier, ['Reviewed public telemetry identity '+action,
                    'No private key was uploaded or target device changed'],
                    'registry: '+action+' '+identifier, reason)
