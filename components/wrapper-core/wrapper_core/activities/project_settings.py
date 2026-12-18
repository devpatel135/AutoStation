"""Consume reference-only project defaults with the existing wrapper/credential APIs.

Use load(Path(__file__).parent).param('limit', 10), .raw('api') or .credential('portal').
No credential value is cached in settings or written back to project source.
"""
from __future__ import annotations
import json
import math
import re
from pathlib import Path
from . import credentials
from ..retry import LogicError

FILENAME = 'autostation.settings.json'


class Settings:
    def __init__(self, name, parameters, connections):
        self.name, self.parameters, self.connections = name, dict(parameters), dict(connections)

    def param(self, name, default=None):
        from .. import param
        return param(name, self.parameters.get(name, default))

    def reference(self, alias, kind=None):
        entry = self.connections.get(alias)
        if not entry or (kind and entry['kind'] != kind):
            raise LogicError('Project connection is missing or has a different credential kind')
        return entry['secret_ref']

    def raw(self, alias):
        return credentials.Secret(credentials.get_raw(self.reference(alias, 'raw')))

    def credential(self, alias):
        return credentials.get_credential(self.reference(alias, 'username-password'))


def load(directory):
    directory = Path(directory).resolve()
    from .. import miniyaml
    try:
        descriptor = miniyaml.load(directory / 'automation.yaml')
        name = descriptor['name']
        path = directory / FILENAME
        if not path.exists():
            return Settings(name, {}, {})
        if path.is_symlink() or path.stat().st_size > 250000:
            raise ValueError('Unsafe project settings file')
        data = json.loads(path.read_bytes().decode('utf-8'))
        if not isinstance(data, dict) or set(data) != {'schema_version', 'parameters', 'connections'} or type(data['schema_version']) is not int or data['schema_version'] != 1:
            raise ValueError('Invalid project settings format')
        parameters, connections = data['parameters'], data['connections']
        if not isinstance(parameters, dict) or len(parameters) > 30 or not isinstance(connections, dict) or len(connections) > 20:
            raise ValueError('Invalid settings bounds')
        for key, value in parameters.items():
            if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', key) or key.lower() in ('constructor', 'prototype', '__proto__') or re.search(r'password|passwd|secret|token|credential|authorization|api.?key|cookie', key, re.I):
                raise ValueError('Credential-like parameter key')
            if not (value is None or type(value) in (str, int, float, bool)) or (isinstance(value, float) and not math.isfinite(value)) or len(str(value)) > 2000:
                raise ValueError('Invalid parameter default')
        for alias, profile in connections.items():
            if not re.fullmatch(r'[a-z][a-z0-9-]{0,39}', alias) or not isinstance(profile, dict) or set(profile) != {'kind', 'secret_ref'}:
                raise ValueError('Invalid connection reference')
            if profile['kind'] not in ('raw', 'username-password') or profile['secret_ref'] != 'local/' + name + '/' + alias:
                raise ValueError('Connection reference is outside this project')
        return Settings(name, parameters, connections)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise LogicError('Project settings could not be loaded safely; repair its reference/default metadata') from None


def main(argv):
    """Narrow SDK subprocess bridge. Write only to the captured OS pipe, never app logs."""
    import os
    if len(argv) != 3 or argv[0] != 'credential':
        return 2
    try:
        settings = load(argv[1])
        profile = settings.connections.get(argv[2])
        if not profile:
            return 3
        if profile['kind'] == 'raw':
            result = {'value': str(settings.raw(argv[2]))}
        else:
            credential = settings.credential(argv[2])
            result = {'username': credential.username, 'password': str(credential.password)}
        encoded = json.dumps(result, ensure_ascii=True).encode('utf-8')
        if len(encoded) > 16000:
            return 3
        # macOS windowed app may replace sys.stdout with installer.log. A dedicated
        # child process always has fd1 captured by Node; bypass Python stdout entirely.
        os.write(1, encoded)
        return 0
    except Exception:
        return 3  # no traceback/backend exception/value printed or logged
