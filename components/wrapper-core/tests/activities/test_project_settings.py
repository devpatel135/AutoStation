"""Actual runtime defaults/credential reference consumption, never a host vault test."""
import json
from pathlib import Path
import pytest
from wrapper_core.activities import project_settings as settings, credentials
from wrapper_core.retry import LogicError


def project(tmp_path):
    (tmp_path / 'automation.yaml').write_text('name: automation-config\nruntime: python\nentrypoint: main.py\n')
    data = {'schema_version': 1, 'parameters': {'limit': 5}, 'connections': {
        'api': {'kind': 'raw', 'secret_ref': 'local/automation-config/api'},
        'portal': {'kind': 'username-password', 'secret_ref': 'local/automation-config/portal'}}}
    (tmp_path / settings.FILENAME).write_text(json.dumps(data))
    return data


def test_runtime_parameters_default_and_run_override(tmp_path, monkeypatch):
    project(tmp_path)
    loaded = settings.load(tmp_path)
    assert loaded.param('limit') == 5 and loaded.param('absent', 'fallback') == 'fallback'
    monkeypatch.setenv('AUTOMATION_PARAM_LIMIT', '12')
    assert loaded.param('limit') == '12'


def test_runtime_credential_api_uses_canonical_refs_and_hides_repr(tmp_path, monkeypatch):
    project(tmp_path)
    seen = []
    def raw(ref):
        seen.append(ref)
        return 'synthetic-private-value'
    monkeypatch.setattr(credentials, 'get_raw', raw)
    monkeypatch.setattr(credentials, 'get_credential', lambda ref: credentials.Credential('synthetic-user', credentials.Secret('synthetic-pair-value')))
    loaded = settings.load(tmp_path)
    assert loaded.raw('api') == 'synthetic-private-value'
    assert seen == ['local/automation-config/api']
    assert 'synthetic-private-value' not in repr(loaded.raw('api'))
    assert loaded.credential('portal').username == 'synthetic-user'
    with pytest.raises(LogicError):
        loaded.credential('api')


def test_sdk_bridge_writes_only_captured_fd_not_python_logs(tmp_path, monkeypatch, capsys):
    project(tmp_path)
    monkeypatch.setattr(credentials, 'get_raw', lambda ref: 'synthetic-private-value')
    writes = []
    import os
    monkeypatch.setattr(os, 'write', lambda fd, content: writes.append((fd, content)) or len(content))
    assert settings.main(['credential', str(tmp_path), 'api']) == 0
    assert writes == [(1, b'{"value": "synthetic-private-value"}')]
    assert capsys.readouterr() == ('', '')
    def fail(ref):
        raise RuntimeError('synthetic-private-value backend message')
    monkeypatch.setattr(credentials, 'get_raw', fail)
    writes.clear()
    assert settings.main(['credential', str(tmp_path), 'api']) == 3
    assert writes == [] and capsys.readouterr() == ('', '')


def test_sdk_rejects_cross_project_refs_and_parameter_objects(tmp_path):
    data = project(tmp_path)
    data['connections']['api']['secret_ref'] = 'local/automation-other/api'
    (tmp_path / settings.FILENAME).write_text(json.dumps(data))
    with pytest.raises(LogicError):
        settings.load(tmp_path)
    data = project(tmp_path); data['parameters']['limit'] = {}
    (tmp_path / settings.FILENAME).write_text(json.dumps(data))
    with pytest.raises(LogicError):
        settings.load(tmp_path)
