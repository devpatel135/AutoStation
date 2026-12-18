"""Project connection references only; native credential values never enter source/export."""
from __future__ import annotations
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from fastapi import HTTPException
from . import local_projects as p

FILENAME = 'autostation.settings.json'
ALIAS = re.compile(r'[a-z][a-z0-9-]{0,39}\Z')
SENSITIVE = re.compile(r'password|passwd|secret|token|authorization|credential|api.?key|cookie|private.?key', re.I)


def reference(name, alias):
    return 'local/' + name + '/' + alias


def validate_config(data, name=None):
    p.reject(isinstance(data, dict) and set(data) == {'schema_version', 'connections', 'parameters'} and
             type(data['schema_version']) is int and data['schema_version'] == 1, 'Invalid project settings schema')
    profiles, params = data['connections'], data['parameters']
    p.reject(isinstance(profiles, dict) and len(profiles) <= 20, 'Use at most 20 connection references')
    for alias, item in profiles.items():
        p.reject(isinstance(alias, str) and ALIAS.fullmatch(alias) and isinstance(item, dict) and
                 set(item) == {'kind', 'secret_ref'}, 'Connection profiles contain kind and secret_ref only')
        p.reject(isinstance(item['kind'], str) and item['kind'] in ('raw', 'username-password'), 'Unknown credential kind')
        ref = item['secret_ref']
        p.reject(isinstance(ref, str) and re.fullmatch(r'local/automation-[a-z0-9]+(?:-[a-z0-9]+)*/[a-z][a-z0-9-]{0,39}', ref), 'Invalid native credential reference')
        p.reject(name is None or ref == reference(name, alias), 'Credential reference belongs to a different project')
    p.reject(isinstance(params, dict) and len(params) <= 30, 'Use at most 30 non-secret parameters')
    for key, value in params.items():
        p.reject(isinstance(key, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', key) and key.lower() not in ('constructor', 'prototype', '__proto__') and not SENSITIVE.search(key), 'Credential-like parameters belong in connection profiles')
        p.reject((value is None or type(value) in (str, int, float, bool)) and
                 (not isinstance(value, float) or math.isfinite(value)) and len(str(value)) <= 2000, 'Parameters must be bounded finite scalars')
        p.reject(not isinstance(value, str) or (not p.SECRET.search(value) and not re.search(
            r'https?://[^/\s]*@|[?&](?:token|key|password|secret)=', value, re.I)), 'Credential-bearing values belong in the native vault')
    return data


def load(directory):
    path = directory / FILENAME
    if not path.exists():
        return {'schema_version': 1, 'connections': {}, 'parameters': {}}
    p.reject(not path.is_symlink() and path.stat().st_size <= p.MAX_FILE, 'Unsafe settings file', 400)
    try:
        data = json.loads(path.read_bytes().decode())
    except (ValueError, UnicodeError, RecursionError):
        raise HTTPException(status_code=422, detail='Settings must be valid JSON') from None
    return validate_config(data, directory.name)


def persist(directory, data):
    validate_config(data, directory.name)
    text = json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + '\n'
    p.validate({**p.read_files(directory), FILENAME: text}, directory.name)
    fd, filename = tempfile.mkstemp(dir=directory, prefix='.settings-')
    path = Path(filename)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(text.encode()); handle.flush(); os.fsync(handle.fileno())
        os.replace(path, directory / FILENAME)
    finally:
        path.unlink(missing_ok=True)


def vault():
    p.reject(sys.platform in ('darwin', 'win32'), 'Native storage requires macOS or Windows', 503)
    from wrapper_core import secrets
    return secrets


def native(operation, ref, value=None):
    try:
        store = vault()
        target = 'AUTOMAGIX/cred/' + ref
        if operation == 'read':
            return store.credman_read(target)
        if operation == 'write':
            store.credman_write(target, value)
            p.reject(store.credman_read(target) == value, 'Native vault did not confirm storage', 503)
        else:
            store.credman_delete(target)
            p.reject(store.credman_read(target) is None, 'Native vault did not confirm deletion', 503)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail='Native vault operation failed; reference retained for retry') from None


def view(directory, readiness=True):
    config = load(directory)
    profiles = []
    for alias, item in sorted(config['connections'].items()):
        status = 'unchecked'
        if readiness:
            try:
                status = 'configured' if native('read', item['secret_ref']) is not None else 'needs_setup'
            except HTTPException:
                status = 'vault_unavailable'
        profiles.append({'alias': alias, **item, 'status': status})
    from wrapper_core.paths import Paths
    return {'name': directory.name, 'digest': p.digest(p.read_files(directory)),
            'connections': profiles, 'parameters': config['parameters'],
            'runtime_profile': str(Paths().root),
            'scope_notice': 'Native credentials belong to this runtime profile and OS account. Source setup does not enroll an installed automation profile.'}


def current(name, digest):
    directory = p.project_dir(name)
    p.reject(isinstance(digest, str) and p.digest(p.read_files(directory)) == digest, 'Project changed; reload settings before saving', 409)
    return directory


def routes(app):
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse

    @app.exception_handler(RequestValidationError)
    async def redacted_request_validation(request, exc):
        # FastAPI's default validation response includes submitted input; connection
        # payloads must never echo credentials even when the JSON shape is invalid.
        return JSONResponse({'detail': 'Invalid authoring request fields'}, status_code=422)

    @app.get('/api/local-projects/{name}/settings')
    def settings(name: str):
        with p.locked():
            return view(p.project_dir(name))

    @app.put('/api/local-projects/{name}/parameters')
    def parameters(name: str, body: dict):
        p.reject(set(body) == {'digest', 'parameters'}, 'Save parameters with digest and parameters only')
        with p.locked():
            directory = current(name, body['digest'])
            data = load(directory); data['parameters'] = body['parameters']
            persist(directory, data)
            return view(directory, False)

    @app.put('/api/local-projects/{name}/connections/{alias}')
    def connection(name: str, alias: str, body: dict):
        p.reject(ALIAS.fullmatch(alias) is not None, 'Invalid connection alias', 400)
        p.reject(set(body) <= {'digest', 'kind', 'value', 'username', 'password'} and {'digest', 'kind'} <= set(body), 'Unsupported connection fields')
        try:
            for field in ('value', 'username', 'password'):
                if isinstance(body.get(field), str):
                    body[field].encode('utf-8')
        except UnicodeError:
            raise HTTPException(status_code=422, detail='Credentials must be valid Unicode text') from None
        kind = body['kind']
        p.reject(isinstance(kind, str) and kind in ('raw', 'username-password'), 'Unknown credential kind')
        if kind == 'raw':
            p.reject('username' not in body and 'password' not in body and isinstance(body.get('value'), str) and 0 < len(body['value']) <= 1200, 'Provide a bounded raw credential')
            value = body['value']
        else:
            p.reject('value' not in body and isinstance(body.get('username'), str) and 0 < len(body['username']) <= 200 and isinstance(body.get('password'), str) and 0 < len(body['password']) <= 1000, 'Provide bounded username and password')
            value = json.dumps({'username': body['username'], 'password': body['password']})
        try:
            encoded_size = len(value.encode('utf-16-le'))
        except UnicodeError:
            raise HTTPException(status_code=422, detail='Credential must be valid Unicode text') from None
        p.reject(encoded_size <= 2500, 'Credential exceeds supported native vault size')
        with p.locked():
            directory = current(name, body['digest']); data = load(directory)
            old = data['connections'].get(alias)
            p.reject(old is None or old['kind'] == kind, 'Delete and recreate a profile before changing kind', 409)
            ref = reference(name, alias)
            data['connections'][alias] = {'kind': kind, 'secret_ref': ref}
            # A failed native write leaves a visible setup reference, never a hidden orphan.
            persist(directory, data)
            native('write', ref, value)
            return view(directory)

    @app.post('/api/local-projects/{name}/connections/{alias}/enrollment')
    def enrollment(name: str, alias: str, body: dict):
        p.reject(set(body) == {'digest'}, 'Enrollment instructions require current digest')
        with p.locked():
            directory = current(name, body['digest']); data = load(directory)
            item = data['connections'].get(alias)
            p.reject(item is not None, 'Connection not found', 404)
            import shlex
            target = 'AUTOMAGIX/cred/' + item['secret_ref']
            app = '/Applications/' + name + '.app/Contents/MacOS/' + name
            windows = "$env:AUTOMAGIX_HOME = Join-Path $env:LOCALAPPDATA 'AUTOMAGIX'\n" + "& (Join-Path $env:AUTOMAGIX_HOME 'python\\python.exe') -m wrapper_core secrets credman-set '" + target + "'"
            return {'reference': item['secret_ref'], 'kind': item['kind'],
                    'macos_bash': shlex.quote(app) + ' --module wrapper_core secrets credman-set ' + shlex.quote(target),
                    'windows_powershell': windows,
                    'notice': 'Commands only; no credential read or enrollment performed. Run against the actual installed runtime as its installing user (adjust Mac app path if installed elsewhere). The CLI prompts secretly; username/password format expects a JSON username/password object. No secret belongs in command arguments.'}

    @app.delete('/api/local-projects/{name}/connections/{alias}')
    def remove(name: str, alias: str, body: dict):
        p.reject(set(body) == {'digest'}, 'Deletion requires current digest')
        with p.locked():
            directory = current(name, body['digest']); data = load(directory)
            item = data['connections'].get(alias)
            p.reject(item is not None, 'Connection not found', 404)
            native('delete', item['secret_ref'])
            del data['connections'][alias]
            persist(directory, data)
            return view(directory, False)
